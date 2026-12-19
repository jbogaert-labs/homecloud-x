package org.platform.app.telefoon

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
import kotlinx.coroutines.delay
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.platform.app.MainActivity
import org.platform.app.PlatformApp
import org.platform.app.R
import kotlin.coroutines.coroutineContext

/**
 * Telefoon koppelen (0.10.0): een dienst met een stille melding die een verbinding met het platform
 * openhoudt (SSE, /api/v1/telefoon/device/stream), zoals Toestel zoeken (find/FindService.kt). Een
 * opdracht van de web-app komt zo meteen binnen. Zolang de verbinding open is, gaan de stand van
 * de telefoon en de muziek van de app om de 10 s mee als er iets veranderde. Valt de verbinding
 * weg, dan opnieuw: meteen als er weer netwerk is, anders na 5 s, 10 s, ... tot 5 minuten.
 */
class TelefoonService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private var loop: Job? = null

    @Volatile
    private var stream: Job? = null
    private var network: Network? = null
    private var callback: ConnectivityManager.NetworkCallback? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Elke startForegroundService moet binnen 5 s een startForeground hebben
        if (!foreground()) {
            stopSelf()
            return START_NOT_STICKY
        }
        val app = application as PlatformApp
        if (!Telefoon.isOn(app)) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }
        watchNetwork()
        if (loop?.isActive == true) {
            wake.trySend(Unit)
        } else {
            loop = scope.launch { run(app) }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        callback?.let { runCatching { getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(it) } }
        callback = null
        scope.cancel()
        super.onDestroy()
    }

    private enum class End { GONE, AGAIN, ERROR }

    private suspend fun run(app: PlatformApp) {
        var backoff = MIN_BACKOFF
        while (true) {
            val token = app.session.phoneToken ?: break
            val started = SystemClock.elapsedRealtime()
            val job = scope.async { connect(app, token) }
            stream = job
            val end = try {
                job.await()
            } catch (e: CancellationException) {
                // Alleen de verbinding gestopt (ander netwerk): meteen opnieuw
                coroutineContext.ensureActive()
                End.AGAIN
            } finally {
                stream = null
            }
            TelefoonPrefs(app).connected = false
            Telefoon.changed()
            if (end == End.GONE) {
                withContext(Dispatchers.Main) { Telefoon.lost(app) }
                break
            }
            // Een verbinding die een tijd open was, was in orde: opnieuw van onderaan beginnen
            if (SystemClock.elapsedRealtime() - started > 60_000) backoff = MIN_BACKOFF
            val wait = if (end == End.AGAIN) 1_000L else backoff
            if (end == End.ERROR) backoff = (backoff * 2).coerceAtMost(MAX_BACKOFF)
            withTimeoutOrNull(wait) { wake.receive() }
        }
        withContext(Dispatchers.Main) { stopSelf() }
    }

    private suspend fun connect(app: PlatformApp, token: String): End {
        var off = false
        var ticker: Job? = null
        try {
            TelefoonApi.stream(app, token) { event ->
                when (event.type) {
                    "opdracht" -> {
                        if (ticker == null) {
                            TelefoonPrefs(app).connected = true
                            Telefoon.changed()
                            ticker = scope.launch { tick(app) }
                        }
                        scope.launch { command(app, event.data) }
                    }
                    "uit" -> off = true
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: PhoneGone) {
            off = true
        } catch (e: Exception) {
            return End.ERROR
        } finally {
            ticker?.cancel()
        }
        // "uit" met een oude sleutel: opnieuw gekoppeld, dus verbinden met de nieuwe
        return if (off && app.session.phoneToken == token) End.GONE else End.AGAIN
    }

    /** Zolang de verbinding open is: de stand en de muziek van de app, als er iets veranderde. */
    private suspend fun tick(app: PlatformApp) {
        while (true) {
            delay(TICK_MS)
            try {
                Telefoon.sendState(app)
                Telefoon.sendPlayer(app)
            } catch (e: CancellationException) {
                throw e
            } catch (e: PhoneGone) {
                return
            } catch (e: Exception) {
                // De volgende ronde opnieuw
            }
        }
    }

    private suspend fun command(app: PlatformApp, data: String) {
        val c = runCatching { TelefoonApi.json.decodeFromString(PhoneCommand.serializer(), data) }.getOrNull() ?: return
        try {
            Telefoon.handle(app, c)
        } catch (e: CancellationException) {
            throw e
        } catch (e: PhoneGone) {
            withContext(Dispatchers.Main) { Telefoon.lost(app) }
        } catch (e: Exception) {
            // Een opdracht die niet lukte (geen netwerk, geen toegang): de web-app probeert opnieuw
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
                NotificationChannel(CHANNEL, getString(R.string.phone_channel_service), NotificationManager.IMPORTANCE_LOW),
            )
        }
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val n = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle(getString(R.string.phone_service_title))
            .setContentText(getString(R.string.phone_service_text))
            .setContentIntent(open)
            .setOngoing(true)
            .setSilent(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
        return try {
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(NOTE, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            } else {
                startForeground(NOTE, n)
            }
            true
        } catch (e: Exception) {
            // Android liet het niet toe (vanuit de achtergrond): bij de volgende start van de app opnieuw
            false
        }
    }

    companion object {
        private const val CHANNEL = "phone.service"
        private const val NOTE = 43
        private const val TICK_MS = 10_000L
        private const val MIN_BACKOFF = 5_000L
        private const val MAX_BACKOFF = 5 * 60_000L

        /** Starten (of wekken als ze al loopt). Mag mislukken vanuit de achtergrond (Android 12+). */
        fun start(context: Context) {
            runCatching { ContextCompat.startForegroundService(context, Intent(context, TelefoonService::class.java)) }
        }

        fun stop(context: Context) {
            runCatching { context.stopService(Intent(context, TelefoonService::class.java)) }
        }
    }
}
