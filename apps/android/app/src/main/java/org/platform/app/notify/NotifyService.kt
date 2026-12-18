package org.platform.app.notify

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.Request
import org.platform.app.MainActivity
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.find.SseReader
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.coroutineContext

/**
 * Meldingen *Meteen* (0.9.0): een dienst met een stille melding die de live stroom van het platform
 * openhoudt (SSE, /api/v1/events). Bij de gebeurtenis "notification" haalt de app de lijst op en
 * toont ze de nieuwe melding binnen een paar seconden. Valt de verbinding weg, dan opnieuw: meteen
 * bij een ander netwerk, anders na 5 s, 10 s, ... tot 5 minuten. De stroom stopt als het
 * access-token verloopt; dan opnieuw met een vers token.
 */
class NotifyService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private var loop: Job? = null

    @Volatile
    private var stream: Job? = null
    private var network: Network? = null
    private var callback: ConnectivityManager.NetworkCallback? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!foreground()) {
            stopSelf()
            return START_NOT_STICKY
        }
        val app = application as PlatformApp
        if (!app.session.loggedIn || !Notifs.enabled(app) || !Notifs.direct(app)) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }
        watchNetwork()
        if (loop?.isActive == true) wake.trySend(Unit) else loop = scope.launch { run(app) }
        return START_STICKY
    }

    override fun onDestroy() {
        callback?.let { runCatching { getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(it) } }
        callback = null
        scope.cancel()
        super.onDestroy()
    }

    private suspend fun run(app: PlatformApp) {
        var backoff = MIN_BACKOFF
        while (app.session.loggedIn && Notifs.enabled(app) && Notifs.direct(app)) {
            val started = SystemClock.elapsedRealtime()
            val job = scope.async {
                try {
                    connect(app)
                    true
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    false
                }
            }
            stream = job
            val ok = try {
                job.await()
            } catch (e: CancellationException) {
                // Alleen de verbinding gestopt (ander netwerk): meteen opnieuw
                coroutineContext.ensureActive()
                true
            } finally {
                stream = null
            }
            // Een verbinding die een tijd open was, was in orde: opnieuw van onderaan beginnen
            if (SystemClock.elapsedRealtime() - started > 60_000) backoff = MIN_BACKOFF
            val wait = if (ok) 1_000L else backoff
            if (!ok) backoff = (backoff * 2).coerceAtMost(MAX_BACKOFF)
            withTimeoutOrNull(wait) { wake.receive() }
        }
        withContext(Dispatchers.Main) { stopSelf() }
    }

    /** Eén verbinding: leest tot de server ze sluit, het netwerk wegvalt of de dienst stopt. */
    private suspend fun connect(app: PlatformApp) {
        val token = app.api.freshToken() ?: throw IOException("logged out")
        // Wat er tussen twee verbindingen binnenkwam
        Notifs.checkSoon(app)
        val client = app.api.http.newBuilder().readTimeout(60, TimeUnit.SECONDS).build()
        val req = Request.Builder()
            .url(app.api.url("/api/v1/events"))
            .header("Authorization", "Bearer $token")
            .header("Accept", "text/event-stream")
            .build()
        val call = client.newCall(req)
        coroutineScope {
            val reading = launch(Dispatchers.IO) {
                call.execute().use { res ->
                    if (!res.isSuccessful) throw IOException("HTTP ${res.code}")
                    val source = res.body?.source() ?: throw IOException("empty")
                    val reader = SseReader()
                    while (true) {
                        val line = source.readUtf8Line() ?: break
                        val event = reader.line(line) ?: continue
                        if (event.type == "notification") Notifs.checkSoon(app)
                    }
                }
            }
            try {
                reading.join()
            } finally {
                call.cancel()
            }
        }
    }

    /** Een ander netwerk (wifi ↔ mobiel): de oude verbinding is dood, meteen opnieuw verbinden. */
    private fun watchNetwork() {
        if (callback != null) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(n: Network) {
                val old = network
                network = n
                if (old != null && old != n) stream?.cancel()
                wake.trySend(Unit)
            }
        }
        if (runCatching { cm.registerDefaultNetworkCallback(cb) }.isSuccess) callback = cb
    }

    private fun foreground(): Boolean {
        val manager = getSystemService(NotificationManager::class.java)
        if (manager != null && manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, getString(R.string.notify_service_channel), NotificationManager.IMPORTANCE_MIN),
            )
        }
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java)
                .setAction("org.platform.app.OPEN")
                .putExtra("route", "notificaties")
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val n = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_notify)
            .setContentTitle(getString(R.string.notify_service_title))
            .setContentText(getString(R.string.notify_service_text))
            .setContentIntent(open)
            .setOngoing(true)
            .setSilent(true)
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .build()
        return runCatching {
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            } else {
                startForeground(ID, n)
            }
        }.isSuccess
    }

    companion object {
        private const val CHANNEL = "notify_service"
        private const val ID = 0x4E5E
        private const val MIN_BACKOFF = 5_000L
        private const val MAX_BACKOFF = 300_000L

        /** Starten (of wekken als ze al loopt). Mag mislukken vanuit de achtergrond (Android 12+). */
        fun start(context: Context) {
            runCatching { ContextCompat.startForegroundService(context, Intent(context, NotifyService::class.java)) }
        }

        fun stop(context: Context) {
            runCatching { context.stopService(Intent(context, NotifyService::class.java)) }
        }
    }
}
