package org.platform.app.telefoon

import android.app.DownloadManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.net.Uri
import android.os.Environment
import android.os.SystemClock
import android.service.notification.StatusBarNotification
import android.view.KeyEvent
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.media3.common.Player
import androidx.media3.session.MediaController
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import org.platform.app.BuildConfig
import org.platform.app.MainActivity
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.AlbumDetail
import org.platform.app.find.DeviceState
import org.platform.app.find.Ringer
import org.platform.app.music.Music
import org.platform.app.ui.safeFileName
import kotlin.coroutines.resume

/**
 * Telefoon koppelen (0.10.0, plugin telefoon): deze telefoon en het platform samen, zoals KDE
 * Connect. Koppelen geeft een eigen sleutel; TelefoonService houdt daarmee een verbinding open
 * waarover de opdrachten van de web-app komen. De meldingen (PhoneListener) en de stand gaan naar
 * het platform, en de muziek van deze app is een speler voor de afstandsbediening.
 */
object Telefoon {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val version = MutableStateFlow(0L)

    /** Verandert na koppelen, ontkoppelen, een fout of een nieuwe stand: het scherm leest opnieuw. */
    val updates: StateFlow<Long> get() = version

    fun changed() = version.update { it + 1 }

    private fun app(context: Context) = context.applicationContext as PlatformApp

    fun isOn(context: Context): Boolean = TelefoonPrefs(context).enabled && app(context).session.phoneToken != null

    /** Koppelen met de login van de app (ApiException 404: de plugin staat uit). */
    suspend fun enable(app: PlatformApp) {
        val reg = TelefoonApi.register(
            app,
            PhoneRegisterIn(
                install_id = app.session.deviceId,
                name = DeviceState.name(app).take(200),
                model = DeviceState.model().take(200),
                os = DeviceState.os().take(100),
                app_version = BuildConfig.VERSION_NAME,
            ),
        )
        app.session.phoneToken = reg.token
        app.session.phoneDevice = reg.device.id
        val prefs = TelefoonPrefs(app)
        prefs.enabled = true
        prefs.folder = reg.folder
        prefs.lastError = null
        resume(app)
        changed()
    }

    /** Ontkoppelen in de app (ook bij uitloggen): het platform vergeet de sleutel. */
    suspend fun disable(app: PlatformApp, tellServer: Boolean = true) {
        if (tellServer && app.session.phoneToken != null) {
            try {
                TelefoonApi.off(app)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // Geen netwerk of al weg: de sleutel verdwijnt toch van deze telefoon
            }
        }
        stopLocal(app)
        TelefoonPrefs(app).lastError = null
        changed()
    }

    /** Het platform kent deze telefoon niet meer (verwijderd op de pagina, of de plugin is uit). */
    fun lost(context: Context) {
        val app = app(context)
        stopLocal(app)
        TelefoonPrefs(app).lastError = app.getString(R.string.phone_removed)
        changed()
    }

    private fun stopLocal(app: PlatformApp) {
        TelefoonPrefs(app).enabled = false
        app.session.phoneToken = null
        app.session.phoneDevice = null
        TelefoonService.stop(app)
    }

    /** De dienst volgens de instellingen (bij de start van de app, na een herstart, na koppelen). */
    fun resume(context: Context) {
        if (isOn(context)) TelefoonService.start(context) else TelefoonService.stop(context)
    }

    // --- Naar het platform ---

    /** De stand en alle meldingen opnieuw (na het verbinden, of als het platform "sync" vraagt). */
    suspend fun syncAll(app: PlatformApp) {
        sendState(app, force = true)
        if (PhoneListener.hasAccess(app)) {
            TelefoonApi.notes(app, PhoneNotes(all = true, posted = PhoneListener.current(app).takeLast(100)))
        }
        sendPlayer(app, force = true)
    }

    private var lastState: PhoneState? = null

    /** Batterij, netwerk, toegang tot meldingen en wat er speelt; alleen als er iets veranderde. */
    suspend fun sendState(app: PlatformApp, force: Boolean = false) {
        val (battery, charging) = DeviceState.battery(app)
        val access = PhoneListener.hasAccess(app)
        val state = PhoneState(
            battery = battery,
            charging = charging,
            network = DeviceState.network(app),
            notifications = access,
            app_version = BuildConfig.VERSION_NAME,
            media = if (access) PhoneListener.media(app) else null,
            media_known = true,
        )
        if (!force && state == lastState) return
        TelefoonApi.state(app, state)
        lastState = state
    }

    private var lastPlayer: PhonePlayer? = null
    private var lastPlayerAt = 0L

    /**
     * De muziek van deze app als speler voor de afstandsbediening: melden als er iets veranderde,
     * en om de 25 s (anders valt hij uit de lijst). Niets in de wachtrij: geen speler.
     */
    suspend fun sendPlayer(app: PlatformApp, force: Boolean = false) {
        val p = playerState(app)
        val now = SystemClock.elapsedRealtime()
        val same = p?.copy(position = null) == lastPlayer?.copy(position = null)
        if (!force && same && (p == null || now - lastPlayerAt < 25_000)) return
        if (p == null && lastPlayer == null && !force) return
        TelefoonApi.player(app, p)
        lastPlayer = p
        lastPlayerAt = now
    }

    private suspend fun controller(app: PlatformApp): MediaController? = withContext(Dispatchers.Main) {
        val f = Music.controller(app)
        suspendCancellableCoroutine { cont ->
            f.addListener({ cont.resume(runCatching { f.get() }.getOrNull()) }, ContextCompat.getMainExecutor(app))
        }
    }

    private suspend fun playerState(app: PlatformApp): PhonePlayer? {
        val c = controller(app) ?: return null
        return withContext(Dispatchers.Main) {
            if (c.mediaItemCount == 0) return@withContext null
            val meta = c.mediaMetadata
            val am = app.getSystemService(AudioManager::class.java)
            val volume = am?.let {
                val max = it.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
                it.getStreamVolume(AudioManager.STREAM_MUSIC).toDouble() / max
            }
            val can = mutableListOf("open", "seek", "toggle", "volume")
            if (c.hasNextMediaItem()) can += "next"
            can += "previous"
            PhonePlayer(
                name = app.getString(R.string.phone_player_name, DeviceState.name(app)).take(120),
                page = app.getString(R.string.music),
                status = if (c.isPlaying) "playing" else "paused",
                title = meta.title?.toString().orEmpty().take(300),
                subtitle = listOfNotNull(meta.artist?.toString(), meta.albumTitle?.toString())
                    .filter { it.isNotBlank() }.joinToString(" · ").take(300),
                position = (c.currentPosition / 1000.0).coerceAtLeast(0.0),
                duration = c.duration.takeIf { it > 0 }?.let { it / 1000.0 },
                volume = volume?.let { Math.round(it * 100) / 100.0 },
                can = can.sorted(),
            )
        }
    }

    // --- Meldingen (van PhoneListener) ---

    fun listenerReady(context: Context) {
        if (!isOn(context)) return
        val app = app(context)
        scope.launch { runCatching { syncAll(app) }.onFailure { failed(app, it) } }
    }

    fun posted(context: Context, sbn: StatusBarNotification) {
        if (!isOn(context)) return
        val app = app(context)
        val note = PhoneListener.note(app, sbn) ?: return
        scope.launch { runCatching { TelefoonApi.notes(app, PhoneNotes(posted = listOf(note))) }.onFailure { failed(app, it) } }
    }

    fun removed(context: Context, key: String) {
        if (!isOn(context)) return
        val app = app(context)
        scope.launch { runCatching { TelefoonApi.notes(app, PhoneNotes(removed = listOf(key.take(300)))) }.onFailure { failed(app, it) } }
    }

    private suspend fun failed(app: PlatformApp, e: Throwable) {
        if (e is PhoneGone) withContext(Dispatchers.Main) { lost(app) }
    }

    // --- Opdrachten van het platform ---

    suspend fun handle(app: PlatformApp, c: PhoneCommand) {
        when (c.kind) {
            "ring" -> withContext(Dispatchers.Main) { Ringer.start(app, c.text) }
            "stop" -> withContext(Dispatchers.Main) { Ringer.stop(app, "remote") }
            "media" -> media(app, c.action)
            "volume" -> volume(app, c.action)
            "clipboard" -> withContext(Dispatchers.Main) {
                app.getSystemService(ClipboardManager::class.java)
                    ?.setPrimaryClip(ClipData.newPlainText(app.getString(R.string.phone_clip_label), c.text))
                showNote(app, app.getString(R.string.phone_clip_title), c.text.take(200), null)
            }
            "url" -> openUrl(app, c.text)
            "dismiss" -> PhoneListener.dismiss(c.key)
            "reply" -> PhoneListener.reply(app, c.key, c.text)
            "action" -> c.index?.let { PhoneListener.action(c.key, it) }
            "file" -> download(app, c)
            "sync" -> syncAll(app)
            "player" -> player(app, c)
        }
    }

    private suspend fun media(app: PlatformApp, action: String) = withContext(Dispatchers.Main) {
        val c = PhoneListener.mediaController(app)
        if (c != null) {
            val t = c.transportControls
            val playing = c.playbackState?.state == android.media.session.PlaybackState.STATE_PLAYING
            when (action) {
                "play" -> t.play()
                "pause" -> t.pause()
                "play_pause" -> if (playing) t.pause() else t.play()
                "next" -> t.skipToNext()
                "previous" -> t.skipToPrevious()
                "stop" -> t.stop()
            }
        } else {
            // Zonder toegang tot de meldingen: een mediatoets zoals die van een koptelefoon
            val code = when (action) {
                "play" -> KeyEvent.KEYCODE_MEDIA_PLAY
                "pause" -> KeyEvent.KEYCODE_MEDIA_PAUSE
                "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
                "previous" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
                "stop" -> KeyEvent.KEYCODE_MEDIA_STOP
                else -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
            }
            app.getSystemService(AudioManager::class.java)?.let { am ->
                am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
                am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
            }
        }
    }

    private fun volume(app: PlatformApp, action: String) {
        val am = app.getSystemService(AudioManager::class.java) ?: return
        val direction = when (action) {
            "up" -> AudioManager.ADJUST_RAISE
            "down" -> AudioManager.ADJUST_LOWER
            else -> AudioManager.ADJUST_TOGGLE_MUTE
        }
        runCatching { am.adjustStreamVolume(AudioManager.STREAM_MUSIC, direction, AudioManager.FLAG_SHOW_UI) }
    }

    /**
     * Een link openen. Android laat een app vanuit de achtergrond geen scherm openen: daarom een
     * melding, tik erop en de link opent.
     */
    private fun openUrl(app: PlatformApp, url: String) {
        if (!url.startsWith("http://") && !url.startsWith("https://")) return
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        showNote(app, app.getString(R.string.phone_url_title), url, intent)
    }

    /** Een bestand van het platform naar Downloads (met de kortlevende link van de opdracht). */
    private fun download(app: PlatformApp, c: PhoneCommand) {
        if (!c.url.startsWith("/api/v1/download/")) return
        val name = safeFileName(c.name.ifBlank { "bestand" })
        val request = DownloadManager.Request(Uri.parse(app.api.url(c.url)))
            .setTitle(name)
            .setDescription(app.getString(R.string.phone_file_from))
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
        runCatching { app.getSystemService(DownloadManager::class.java)?.enqueue(request) }
    }

    /** Een opdracht van de afstandsbediening voor de muziek van deze app. */
    private suspend fun player(app: PlatformApp, c: PhoneCommand) {
        if (c.action == "open") {
            val item = c.item ?: return
            if (item.kind == "album") {
                val d = app.api.get("/api/v1/media/albums/${item.id}", AlbumDetail.serializer())
                withContext(Dispatchers.Main) { Music.play(app, app, d.tracks, 0, d.album) }
            } else if (item.kind == "video") {
                // Een video opent alleen met een tik (zelfde reden als een link)
                val intent = Intent(app, MainActivity::class.java)
                    .setAction("org.platform.app.OPEN")
                    .putExtra("route", "play/${item.id}")
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                showNote(app, app.getString(R.string.phone_video_title), item.title.ifBlank { app.getString(R.string.phone_video_text) }, intent)
            }
            return
        }
        val mc = controller(app) ?: return
        withContext(Dispatchers.Main) {
            when (c.action) {
                "play" -> mc.play()
                "pause" -> mc.pause()
                "toggle" -> if (mc.isPlaying) mc.pause() else mc.play()
                "stop" -> mc.stop()
                "next" -> if (mc.hasNextMediaItem()) mc.seekToNextMediaItem()
                "previous" -> mc.seekToPrevious()
                "seek" -> c.value?.let { mc.seekTo((it * 1000).toLong().coerceAtLeast(0)) }
                "seekby" -> c.value?.let { mc.seekTo((mc.currentPosition + (it * 1000).toLong()).coerceAtLeast(0)) }
                "volume" -> c.value?.let { v ->
                    app.getSystemService(AudioManager::class.java)?.let { am ->
                        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
                        am.setStreamVolume(AudioManager.STREAM_MUSIC, (v.coerceIn(0.0, 1.0) * max).toInt(), 0)
                    }
                }
            }
            if (mc.playbackState == Player.STATE_IDLE && c.action in setOf("play", "toggle")) mc.prepare()
        }
        sendPlayer(app, force = true)
    }

    /** Een melding van deze app (een link, het klembord, een video om te openen). */
    private fun showNote(app: PlatformApp, title: String, text: String, open: Intent?) {
        val nm = app.getSystemService(NotificationManager::class.java) ?: return
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, app.getString(R.string.phone_channel), NotificationManager.IMPORTANCE_HIGH),
            )
        }
        val b = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
        if (open != null) {
            b.setContentIntent(
                PendingIntent.getActivity(app, open.hashCode(), open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT),
            )
        }
        runCatching { nm.notify(NOTE_BASE + (SystemClock.elapsedRealtime() % 1000).toInt(), b.build()) }
    }

    private const val CHANNEL = "phone.link"
    private const val NOTE_BASE = 5000
}
