package org.platform.app.music

import android.content.Context
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import org.platform.app.PlatformApp
import org.platform.app.api.ApiException
import org.platform.app.api.ListenIn
import org.platform.app.api.ListenOut
import java.time.Instant

/**
 * Luisterbeurten (18-12): wat de server telt voor de statistieken, de slimme afspeellijsten en
 * eventueel ListenBrainz (api/app/media/listens.py). Een nummer van minstens 30 s telt als je de
 * helft hoorde, of 4 minuten, wat het eerst komt.
 *
 * MusicService telt de tijd dat ExoPlayer echt speelde (de klok, niet de positie: vooruitspoelen
 * telt niet) en meldt één keer per keer afspelen: POST /api/v1/media/listens. Zonder verbinding
 * (offline muziek, in de auto zonder bereik) gaat de melding in een kleine rij op het toestel,
 * met het tijdstip; die gaat mee bij de volgende melding die wel lukt.
 */
object ListenRule {
    const val MIN_TRACK_MS = 30_000L
    const val CAP_MS = 4 * 60_000L

    /** Hoeveel ms je moet horen; null: dit nummer telt nooit (korter dan 30 s). */
    fun threshold(durationMs: Long?): Long? = when {
        durationMs == null || durationMs <= 0 -> CAP_MS
        durationMs < MIN_TRACK_MS -> null
        else -> minOf(durationMs / 2, CAP_MS)
    }
}

/** De teller voor het nummer dat nu speelt (puur, getest in PureTest). */
class ListenCounter {
    var nodeId: String? = null
        private set
    var played: Long = 0
        private set
    var startedAt: String = ""
        private set
    private var duration: Long? = null
    private var since: Long? = null // de klok sinds het spelen, null als het niet speelt
    private var done = false

    /** Een nieuw nummer (of opnieuw van voren): de teller begint opnieuw. */
    fun start(node: String?, durationMs: Long?, nowMs: Long, startedIso: String, playing: Boolean) {
        nodeId = node
        duration = durationMs?.takeIf { it > 0 }
        played = 0
        startedAt = startedIso
        since = if (playing) nowMs else null
        done = false
    }

    fun duration(ms: Long?) {
        if (ms != null && ms > 0) duration = ms
    }

    /**
     * Speelt het nu (`playing`), op de klok `nowMs` (elapsedRealtime). Geeft de gespeelde ms als
     * de drempel net gehaald is (één keer per keer afspelen), anders null.
     */
    fun update(playing: Boolean, nowMs: Long): Long? {
        since?.let { played += (nowMs - it).coerceAtLeast(0) }
        since = if (playing) nowMs else null
        if (done || nodeId == null) return null
        val need = ListenRule.threshold(duration) ?: return null
        if (played < need) return null
        done = true
        return played
    }
}

/** Melden, met een rij voor wat zonder verbinding niet aankwam. */
object Listens {
    private const val PREFS = "listens"
    private const val KEY = "pending"
    const val PENDING_MAX = 200
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }
    private val list = ListSerializer(ListenIn.serializer())

    fun now(): String = Instant.now().toString()

    private fun pending(context: Context): List<ListenIn> =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY, null)
            ?.let { runCatching { json.decodeFromString(list, it) }.getOrNull() } ?: emptyList()

    private fun save(context: Context, items: List<ListenIn>) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY, json.encodeToString(list, items.takeLast(PENDING_MAX))).apply()
    }

    /** Meldt deze luisterbeurt en wat nog in de rij stond (op een achtergronddraad). */
    @Synchronized
    fun report(app: PlatformApp, context: Context, item: ListenIn) {
        val todo = pending(context) + item
        val left = mutableListOf<ListenIn>()
        for ((i, x) in todo.withIndex()) {
            val sent = runCatching {
                kotlinx.coroutines.runBlocking {
                    app.api.send("POST", "/api/v1/media/listens", ListenIn.serializer(), x, ListenOut.serializer())
                }
            }
            val e = sent.exceptionOrNull()
            // Geen verbinding of de server even weg: bewaren voor later. Een 4xx (geen toegang
            // meer, te veel): weggooien, die wordt niet beter
            if (e != null && (e !is ApiException || e.status == 0 || e.status >= 500 || e.status == 429)) {
                left += todo.subList(i, todo.size)
                break
            }
        }
        save(context, left)
    }
}
