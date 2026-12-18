package org.platform.app.notify

import androidx.core.app.NotificationCompat
import android.app.NotificationChannel
import android.app.NotificationChannelGroup
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import org.platform.app.MainActivity
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.ApiException
import java.util.concurrent.TimeUnit

// Meldingen op het toestel (0.9.0): het belletje van het platform (app/notify.py, GET
// /api/v1/notifications) als echte Android-meldingen, zonder de ntfy-app. Wie je iets deelde, een
// bericht of oproep in Gesprekken, een herinnering, een download die klaar is, een nieuwe
// aanmelding op je account ... De tekst maakt het platform in de taal van de app (notify_text);
// de app kiest het Android-kanaal per soort, zodat je per soort geluid en "Niet storen" instelt.
//
// Hoe snel: om de 15 minuten (WorkManager), meteen als de app opent, en met *Meteen* (NotifyService)
// binnen een paar seconden via de live stroom /api/v1/events (gebeurtenis "notification").
// Gelezen op een ander toestel of in de web-app: de melding verdwijnt hier bij de volgende ronde.

@Serializable
data class NItem(
    val id: String,
    val at: String = "",
    val kind: String = "",
    val params: JsonObject = JsonObject(emptyMap()),
    val link: String? = null,
    val read: Boolean = false,
    val text: String = "",
    val priority: Int = 3,
    val push: Boolean = true,
)

@Serializable
data class NList(val items: List<NItem> = emptyList(), val unread: Int = 0)

@Serializable
data class NRead(val ids: List<String> = emptyList(), val all: Boolean = false)

/** De soorten meldingen als Android-kanalen (een eigen geluid en belang per kanaal). */
enum class NChannel(val id: String, val label: Int, val importance: Int) {
    CHAT("notify_chat", R.string.notify_ch_chat, NotificationManager.IMPORTANCE_HIGH),
    CALL("notify_call", R.string.notify_ch_call, NotificationManager.IMPORTANCE_HIGH),
    SOCIAL("notify_social", R.string.notify_ch_social, NotificationManager.IMPORTANCE_DEFAULT),
    REMINDER("notify_reminder", R.string.notify_ch_reminder, NotificationManager.IMPORTANCE_HIGH),
    MEDIA("notify_media", R.string.notify_ch_media, NotificationManager.IMPORTANCE_DEFAULT),
    SECURITY("notify_security", R.string.notify_ch_security, NotificationManager.IMPORTANCE_HIGH),
    SYSTEM("notify_system", R.string.notify_ch_system, NotificationManager.IMPORTANCE_LOW),
}

object Notifs {
    const val PATH = "/api/v1/notifications"
    private const val PREFS = "platform.notify"
    private const val SHOWN = "shown"
    private const val STARTED = "started"
    private const val ENABLED = "enabled"
    private const val DIRECT = "direct"
    private const val GROUP = "notify"
    private const val ACTION_READ = "org.platform.app.notify.READ"
    private const val EXTRA_ID = "id"

    private val lock = Mutex()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** Het aantal ongelezen meldingen (het belletje in de app), na elke ronde bijgewerkt. */
    private val _unread = MutableStateFlow(0)
    val unread: StateFlow<Int> = _unread

    /** De laatste lijst (het scherm Meldingen leest hem zonder opnieuw te vragen). */
    private val _items = MutableStateFlow<List<NItem>>(emptyList())
    val items: StateFlow<List<NItem>> = _items

    // --- puur (getest in PureTest) -----------------------------------------------------------

    /** Het Android-kanaal voor deze soort melding (de soorten van app/notify.py). */
    fun channelOf(kind: String, params: JsonObject = JsonObject(emptyMap())): NChannel = when (kind) {
        "chat" -> NChannel.CHAT
        "call" -> if (params["missed"]?.jsonPrimitive?.contentOrNull == "true") NChannel.CHAT else NChannel.CALL
        "share", "comment", "mention", "todo" -> NChannel.SOCIAL
        "reminder", "thuis", "weer" -> NChannel.REMINDER
        "request", "task", "download", "book", "website", "scrape" -> NChannel.MEDIA
        "new_device", "virus" -> NChannel.SECURITY
        else -> NChannel.SYSTEM
    }

    /** Welke meldingen nu op het toestel horen: ongelezen, mag buiten het belletje, prioriteit 2+. */
    fun toShow(items: List<NItem>, shown: Set<String>): List<NItem> =
        items.filter { !it.read && it.push && it.priority >= 2 && it.id !in shown }

    /** Wat er op het toestel staat maar intussen gelezen of weg is (ergens anders gelezen). */
    fun toCancel(items: List<NItem>, shown: Set<String>): Set<String> {
        val unreadIds = items.filter { !it.read }.map { it.id }.toSet()
        val known = items.map { it.id }.toSet()
        // Een melding buiten de 50 nieuwste laten we staan: ze kan nog ongelezen zijn
        return shown.filter { it in known && it !in unreadIds }.toSet()
    }

    /**
     * Een link van het platform als pagina van de app, of null (dan het scherm Meldingen). De
     * pagina's die de app zelf heeft: een map, een bibliotheek, Gesprekken.
     */
    fun routeOf(link: String?): String? {
        if (link == null || !link.startsWith("/") || link.startsWith("//")) return null
        val path = link.substringBefore('?').substringBefore('#')
        val uuid = Regex("^[0-9a-fA-F-]{36}$")
        val parts = path.trim('/').split('/')
        return when {
            parts.firstOrNull() == "gesprekken" -> "chat"
            parts.size == 2 && parts[0] == "map" && uuid.matches(parts[1]) -> "files/${parts[1]}"
            parts.size == 3 && parts[0] == "media" && parts[1] == "bibliotheek" && uuid.matches(parts[2]) -> "media/library/${parts[2]}"
            parts.size == 2 && parts[0] == "kijken" && uuid.matches(parts[1]) -> "play/${parts[1]}"
            path == "/media" || path.startsWith("/media/") -> "media"
            else -> null
        }
    }

    fun noteId(id: String): Int = 0x4E000000 or (id.hashCode() and 0x00FFFFFF)

    // --- instellingen -------------------------------------------------------------------------

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** Meldingen op dit toestel (standaard aan). */
    fun enabled(context: Context): Boolean = prefs(context).getBoolean(ENABLED, true)

    /** Meteen (een verbinding openhouden met een stille melding); standaard uit. */
    fun direct(context: Context): Boolean = prefs(context).getBoolean(DIRECT, false)

    fun setEnabled(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean(ENABLED, on).apply()
        if (!on) {
            NotifyService.stop(context)
            cancelAll(context)
        }
        NotifyWorker.schedule(context)
        if (on && direct(context)) NotifyService.start(context)
    }

    fun setDirect(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean(DIRECT, on).apply()
        if (on && enabled(context)) NotifyService.start(context) else NotifyService.stop(context)
    }

    /** Bij de start van de app (of het toestel): de ronde inplannen en Meteen hervatten. */
    fun resume(context: Context) {
        NotifyWorker.schedule(context)
        if (enabled(context) && direct(context)) NotifyService.start(context)
    }

    // --- ophalen en tonen ---------------------------------------------------------------------

    /**
     * Eén ronde: de lijst ophalen, nieuwe meldingen tonen en wat elders gelezen is weghalen. De
     * eerste keer na het aanzetten (of inloggen) alleen onthouden: geen stortvloed van oude.
     */
    suspend fun check(app: PlatformApp) = lock.withLock {
        if (!app.session.loggedIn) return@withLock
        val list = try {
            app.api.get(PATH, NList.serializer())
        } catch (e: ApiException) {
            if (e.status == 401 || e.status == 403) return@withLock
            throw e
        }
        _items.value = list.items
        _unread.value = list.unread
        if (!enabled(app)) return@withLock
        val prefs = prefs(app)
        val shown = prefs.getStringSet(SHOWN, emptySet()).orEmpty()
        val first = !prefs.getBoolean(STARTED, false)
        val fresh = toShow(list.items, shown)
        if (!first) fresh.reversed().forEach { show(app, it) }
        val gone = toCancel(list.items, shown)
        gone.forEach { cancel(app, it) }
        // Onthouden wat getoond is; wat niet meer in de lijst staat, mag weg
        val known = list.items.map { it.id }.toSet()
        val next = (shown.filter { it in known } + fresh.map { it.id }).toSet() - gone
        prefs.edit().putStringSet(SHOWN, next).putBoolean(STARTED, true).apply()
    }

    /** Op de achtergrond een ronde (na een live gebeurtenis of een tik op Gelezen). */
    fun checkSoon(app: PlatformApp) {
        scope.launch { runCatching { check(app) } }
    }

    suspend fun markRead(app: PlatformApp, ids: List<String>) {
        if (ids.isEmpty()) return
        app.api.send<NRead, Unit>("POST", "$PATH/read", NRead.serializer(), NRead(ids = ids), null)
        ids.forEach { cancel(app, it) }
        _items.value = _items.value.map { if (it.id in ids) it.copy(read = true) else it }
        _unread.value = _items.value.count { !it.read }
    }

    suspend fun markAll(app: PlatformApp) {
        app.api.send<NRead, Unit>("POST", "$PATH/read", NRead.serializer(), NRead(all = true), null)
        cancelAll(app)
        _items.value = _items.value.map { it.copy(read = true) }
        _unread.value = 0
    }

    suspend fun delete(app: PlatformApp, id: String) {
        app.api.call("DELETE", "$PATH/$id").close()
        cancel(app, id)
        _items.value = _items.value.filter { it.id != id }
        _unread.value = _items.value.count { !it.read }
    }

    fun cancel(context: Context, id: String) {
        context.getSystemService(NotificationManager::class.java)?.cancel(noteId(id))
    }

    private fun cancelAll(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        val ours = NChannel.entries.map { it.id }.toSet()
        nm.activeNotifications.filter { it.notification.channelId in ours }.forEach { nm.cancel(it.id) }
        prefs(context).edit().remove(SHOWN).apply()
    }

    /** Bij uitloggen: alles van dit account weg; na het inloggen begint het opnieuw stil. */
    fun reset(context: Context) {
        NotifyService.stop(context)
        cancelAll(context)
        prefs(context).edit().remove(STARTED).remove(SHOWN).apply()
        _items.value = emptyList()
        _unread.value = 0
    }

    /** Een intent die de app opent op de pagina van deze melding en ze als gelezen markeert. */
    fun openIntent(context: Context, item: NItem): Intent =
        Intent(context, MainActivity::class.java)
            .setAction("org.platform.app.OPEN")
            .putExtra("route", routeOf(item.link) ?: "notificaties")
            .putExtra("notification", item.id)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)

    private fun show(context: Context, item: NItem) {
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        channels(context, nm)
        val channel = channelOf(item.kind, item.params)
        val code = noteId(item.id)
        val open = PendingIntent.getActivity(
            context,
            code,
            openIntent(context, item),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val read = PendingIntent.getBroadcast(
            context,
            code,
            Intent(context, NotifyReadReceiver::class.java).setAction(ACTION_READ).putExtra(EXTRA_ID, item.id),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val text = item.text.ifBlank { context.getString(R.string.notify_fallback) }
        val b = NotificationCompat.Builder(context, channel.id)
            .setSmallIcon(R.drawable.ic_notify)
            .setContentTitle(context.getString(channel.label))
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .setContentIntent(open)
            .setGroup(GROUP + "." + channel.id)
            .addAction(NotificationCompat.Action.Builder(0, context.getString(R.string.notify_mark_read), read).build())
            .setCategory(
                when (channel) {
                    NChannel.CHAT -> NotificationCompat.CATEGORY_MESSAGE
                    NChannel.CALL -> NotificationCompat.CATEGORY_CALL
                    NChannel.REMINDER -> NotificationCompat.CATEGORY_REMINDER
                    NChannel.SOCIAL -> NotificationCompat.CATEGORY_SOCIAL
                    NChannel.SECURITY -> NotificationCompat.CATEGORY_ERROR
                    else -> NotificationCompat.CATEGORY_STATUS
                },
            )
        runCatching { java.time.OffsetDateTime.parse(item.at).toInstant().toEpochMilli() }.getOrNull()?.let {
            b.setWhen(it).setShowWhen(true)
        }
        // Prioriteit 2 (info) en 3 binnen een luid kanaal: stil, zoals op het platform
        if (item.priority <= 2) b.setOnlyAlertOnce(true).setSilent(true)
        runCatching { nm.notify(code, b.build()) }
    }

    fun channels(context: Context, nm: NotificationManager) {
        if (nm.getNotificationChannel(NChannel.CALL.id) != null) return
        nm.createNotificationChannelGroup(NotificationChannelGroup(GROUP, context.getString(R.string.notify_group)))
        for (c in NChannel.entries) {
            val channel = NotificationChannel(c.id, context.getString(c.label), c.importance).apply {
                group = GROUP
                if (c == NChannel.CALL) {
                    // Een oproep klinkt als een beltoon
                    enableVibration(true)
                    setSound(
                        RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE),
                        AudioAttributes.Builder()
                            .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                            .build(),
                    )
                }
                if (c == NChannel.SYSTEM) setSound(null, null)
            }
            nm.createNotificationChannel(channel)
        }
    }

    internal const val READ_ACTION = ACTION_READ
    internal const val READ_EXTRA = EXTRA_ID
}

/** "Gelezen" in een melding: op het platform als gelezen markeren (ook in de web-app weg). */
class NotifyReadReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Notifs.READ_ACTION) return
        val id = intent.getStringExtra(Notifs.READ_EXTRA) ?: return
        Notifs.cancel(context, id)
        val app = context.applicationContext as PlatformApp
        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                Notifs.markRead(app, listOf(id))
            } catch (e: Exception) {
                // Geen verbinding: bij de volgende ronde staat ze er opnieuw als ze ongelezen bleef
            } finally {
                pending.finish()
            }
        }
    }
}

/** Om de 15 minuten (het minimum van WorkManager), en meteen bij de start van de app. */
class NotifyWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as PlatformApp
        return try {
            Notifs.check(app)
            Result.success()
        } catch (e: CancellationException) {
            throw e
        } catch (e: java.io.IOException) {
            Result.retry()
        } catch (e: Exception) {
            Result.success()
        }
    }

    companion object {
        private const val PERIODIC = "notify.periodic"
        private const val NOW = "notify.now"
        private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        fun schedule(context: Context) {
            val wm = WorkManager.getInstance(context)
            val req = PeriodicWorkRequestBuilder<NotifyWorker>(15, TimeUnit.MINUTES).setConstraints(online).build()
            wm.enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.KEEP, req)
            val now = OneTimeWorkRequestBuilder<NotifyWorker>().setConstraints(online).build()
            wm.enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE, now)
        }
    }
}
