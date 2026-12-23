package org.platform.app.music

import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.ResolvingDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.LibraryResult
import androidx.media3.session.MediaLibraryService
import androidx.media3.session.MediaLibraryService.LibraryParams
import androidx.media3.session.MediaLibraryService.MediaLibrarySession
import androidx.media3.session.MediaSession
import com.google.common.collect.ImmutableList
import com.google.common.util.concurrent.SettableFuture
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import kotlinx.coroutines.runBlocking
import org.platform.app.PlatformApp
import org.platform.app.api.ListenIn
import org.platform.app.api.PlayIn
import org.platform.app.api.PlayOut
import org.platform.app.api.PodcastEpisode
import androidx.core.content.ContextCompat
import org.platform.app.media.streamUrl
import java.util.concurrent.ConcurrentHashMap

/** Het adres in de wachtrij: platform-music://<node-id>; de echte stroom komt pas bij het spelen. */
const val MUSIC_SCHEME = "platform-music"

/** Zo vaak (ms) kijkt MusicService of het nummer dat speelt al als luisterbeurt telt. */
const val TICK_MS = 5_000L

fun musicUri(node: String): Uri = Uri.parse("$MUSIC_SCHEME://$node")

/**
 * Muziek op de achtergrond (Android-app 0.2): een MediaSessionService met ExoPlayer. Speelt door
 * met het scherm uit, met een melding en de knoppen op het vergrendelscherm, een koptelefoon of
 * in de auto. Elk nummer krijgt pas een sessie (POST …/play) als ExoPlayer het opent: de
 * wachtrij kan dus een heel album zijn zonder tien sessies tegelijk. Een sessie die intussen
 * verlopen is, geeft een fout; dan één keer opnieuw (nieuwe sessie).
 */
@OptIn(UnstableApi::class)
class MusicService : MediaLibraryService() {
    private var session: MediaLibrarySession? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val resolved = ConcurrentHashMap<String, Pair<Uri, Long>>()

    // Luisterbeurten (Listens.kt): de klok van wat echt speelde, elke TICK_MS nagekeken
    private val counter = ListenCounter()
    private val ticker = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            session?.player?.let { countListen(it) }
            ticker.postDelayed(this, TICK_MS)
        }
    }

    private fun startListen(player: Player) {
        val duration = player.duration.takeIf { it != C.TIME_UNSET && it > 0 }
        counter.start(player.currentMediaItem?.mediaId, duration, SystemClock.elapsedRealtime(), Listens.now(), player.isPlaying)
    }

    private fun countListen(player: Player) {
        counter.duration(player.duration.takeIf { it != C.TIME_UNSET && it > 0 })
        val played = counter.update(player.isPlaying, SystemClock.elapsedRealtime()) ?: return
        val node = counter.nodeId?.takeIf { MusicTree.parse(it).first == "track" } ?: return
        val item = ListenIn(node, played, counter.startedAt)
        val app = application as PlatformApp
        scope.launch { Listens.report(app, this@MusicService, item) }
    }

    private fun resolve(app: PlatformApp, node: String): Uri {
        // Offline (0.2.36): staat het nummer helemaal op het toestel, dan van daar
        MusicOffline.local(this, node)?.let { return Uri.fromFile(it) }
        val now = SystemClock.elapsedRealtime()
        resolved[node]?.let { (uri, at) -> if (now - at < 20 * 60_000) return uri }
        val out = runBlocking {
            app.api.send("POST", "/api/v1/media/$node/play", PlayIn.serializer(), PlayIn(), PlayOut.serializer())!!
        }
        val uri = Uri.parse(streamUrl(app, out))
        resolved[node] = uri to now
        return uri
    }

    /** Het antwoord van …/play per aflevering (adres met token, 12 uur geldig, en de plek). */
    private val podcasts = ConcurrentHashMap<String, Pair<PodcastEpisode, Long>>()

    private fun podcastInfo(app: PlatformApp, id: String, fresh: Boolean = false): PodcastEpisode {
        val now = SystemClock.elapsedRealtime()
        if (!fresh) podcasts[id]?.let { (ep, at) -> if (now - at < 6 * 3600_000L) return ep }
        val ep = runBlocking { Podcasts.play(app, id) }
        podcasts[id] = ep to now
        return ep
    }

    private fun resolvePodcast(app: PlatformApp, id: String): Uri =
        Uri.parse(app.api.url(podcastInfo(app, id).url ?: throw java.io.IOException("no url")))

    /** De aflevering die nu speelt (de id, zonder "podep:"), voor het bewaren van de plek. */
    private var podcastNow: String? = null

    /** Stuurt de plek van de aflevering naar de server (op de achtergrond; een fout geeft niets). */
    private fun savePodcast(app: PlatformApp, player: Player, id: String, played: Boolean? = null) {
        val position = if (played == true) 0 else Podcasts.seconds(player.currentPosition) ?: return
        val duration = player.duration.takeIf { it != C.TIME_UNSET && it > 0 }?.let { (it / 1000).toInt() }
        podcasts.remove(id) // de volgende keer de nieuwe plek vragen
        scope.launch { runCatching { Podcasts.progress(app, id, position, duration, played) } }
    }

    /** Een aflevering begint waar je stopte: de plek vragen en erheen springen. */
    private fun resumePodcast(app: PlatformApp, player: Player, id: String) {
        scope.launch {
            val ep = runCatching { podcastInfo(app, id, fresh = true) }.getOrNull() ?: return@launch
            val at = Podcasts.resumeMs(ep.position_s, ep.duration_s, ep.played)
            if (at <= 0) return@launch
            ContextCompat.getMainExecutor(this@MusicService).execute {
                val current = player.currentMediaItem?.mediaId
                if (current == Podcasts.mediaId(id) && player.currentPosition < 5_000) player.seekTo(at)
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        val app = application as PlatformApp
        val sources = ResolvingDataSource.Factory(DefaultDataSource.Factory(this)) { spec: DataSpec ->
            val uri = spec.uri
            when {
                uri.scheme == MUSIC_SCHEME && uri.host != null -> spec.withUri(resolve(app, uri.host!!))
                uri.scheme == PODCAST_SCHEME && uri.host != null -> spec.withUri(resolvePodcast(app, uri.host!!))
                else -> spec
            }
        }
        val player = ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(sources))
            .setAudioAttributes(
                AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MUSIC).build(),
                true,
            )
            .setHandleAudioBecomingNoisy(true)
            .build()
        var retried: String? = null
        player.addListener(object : Player.Listener {
            override fun onPlayerError(error: PlaybackException) {
                // Verlopen sessie (410) of netwerk weg: één keer met een nieuwe sessie
                val id = player.currentMediaItem?.mediaId ?: return
                if (retried == id) return
                retried = id
                resolved.remove(id)
                podcasts.remove(Podcasts.episodeId(id))
                player.prepare()
                player.play()
            }

            override fun onIsPlayingChanged(isPlaying: Boolean) {
                countListen(player)
                val id = podcastNow ?: return
                if (!isPlaying && player.playbackState != Player.STATE_ENDED) savePodcast(app, player, id)
            }

            // Een ander nummer, of hetzelfde opnieuw (herhalen): eerst het vorige afronden.
            // Podcasts (0.9.2): verder waar je stopte, en de plek terug naar de server
            override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
                countListen(player)
                startListen(player)
                val before = podcastNow
                if (before != null && reason == Player.MEDIA_ITEM_TRANSITION_REASON_AUTO) {
                    savePodcast(app, player, before, played = true)
                }
                val id = mediaItem?.mediaId?.takeIf { Podcasts.isEpisode(it) }?.let { Podcasts.episodeId(it) }
                podcastNow = id
                if (id != null) resumePodcast(app, player, id)
            }

            override fun onPlaybackStateChanged(state: Int) {
                val id = podcastNow ?: return
                if (state == Player.STATE_ENDED) savePodcast(app, player, id, played = true)
            }
        })
        ticker.postDelayed(tick, TICK_MS)
        // Elke 15 s tijdens het spelen de plek van een aflevering bewaren
        val podTicker = android.os.Handler(mainLooper)
        podTicker.post(object : Runnable {
            override fun run() {
                val id = podcastNow
                if (id != null && player.isPlaying) savePodcast(app, player, id)
                podTicker.postDelayed(this, 15_000)
            }
        })
        this.podTicker = podTicker
        // Een MediaLibrarySession (0.2.41): Android Auto bladert in de boom van MusicTree
        session = MediaLibrarySession.Builder(this, player, object : MediaLibrarySession.Callback {
                override fun onGetLibraryRoot(
                    session: MediaLibrarySession,
                    browser: MediaSession.ControllerInfo,
                    params: LibraryParams?,
                ): ListenableFuture<LibraryResult<MediaItem>> =
                    Futures.immediateFuture(LibraryResult.ofItem(MusicTree.root(), params))

                override fun onGetChildren(
                    session: MediaLibrarySession,
                    browser: MediaSession.ControllerInfo,
                    parentId: String,
                    page: Int,
                    pageSize: Int,
                    params: LibraryParams?,
                ): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> {
                    val result = SettableFuture.create<LibraryResult<ImmutableList<MediaItem>>>()
                    scope.launch {
                        val all = runCatching { MusicTree.children(app, this@MusicService, parentId) }.getOrDefault(emptyList())
                        val from = (page.coerceAtLeast(0).toLong() * pageSize.coerceAtLeast(1)).coerceAtMost(all.size.toLong()).toInt()
                        val to = (from.toLong() + pageSize.coerceAtLeast(1)).coerceAtMost(all.size.toLong()).toInt()
                        result.set(LibraryResult.ofItemList(ImmutableList.copyOf(all.subList(from, to)), params))
                    }
                    return result
                }

                // Een item van de app heeft alleen de node-id (mediaId): het adres hier invullen.
                // Een spraakopdracht ("speel X op HomeCloud-X", 19-12) is een item zonder id met een
                // zoektekst: VoiceSearch maakt daar nummers van.
                override fun onAddMediaItems(
                    mediaSession: MediaSession,
                    controller: MediaSession.ControllerInfo,
                    mediaItems: MutableList<MediaItem>,
                ): ListenableFuture<MutableList<MediaItem>> {
                    if (mediaItems.none { VoiceSearch.isRequest(it) }) return Futures.immediateFuture(withUris(mediaItems))
                    val result = SettableFuture.create<MutableList<MediaItem>>()
                    scope.launch {
                        val out = mutableListOf<MediaItem>()
                        for (item in mediaItems) {
                            if (VoiceSearch.isRequest(item)) {
                                out += runCatching { VoiceSearch.resolve(app, this@MusicService, item) }.getOrDefault(emptyList())
                            } else {
                                out += item
                            }
                        }
                        result.set(withUris(out))
                    }
                    return result
                }

                // Het zoekveld in de auto (19-12): eerst zoeken en het aantal melden, dan de lijst
                override fun onSearch(
                    session: MediaLibrarySession,
                    browser: MediaSession.ControllerInfo,
                    query: String,
                    params: LibraryParams?,
                ): ListenableFuture<LibraryResult<Void>> {
                    scope.launch {
                        val found = runCatching { VoiceSearch.search(app, query) }.getOrNull()
                        val items = found?.let { VoiceSearch.results(app, it) }.orEmpty()
                        searches[query] = items
                        session.notifySearchResultChanged(browser, query, items.size, params)
                    }
                    return Futures.immediateFuture(LibraryResult.ofVoid(params))
                }

                override fun onGetSearchResult(
                    session: MediaLibrarySession,
                    browser: MediaSession.ControllerInfo,
                    query: String,
                    page: Int,
                    pageSize: Int,
                    params: LibraryParams?,
                ): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> {
                    val result = SettableFuture.create<LibraryResult<ImmutableList<MediaItem>>>()
                    scope.launch {
                        val all = searches[query]
                            ?: runCatching { VoiceSearch.results(app, VoiceSearch.search(app, query)) }.getOrDefault(emptyList())
                        val size = pageSize.coerceAtLeast(1)
                        val from = (page.coerceAtLeast(0).toLong() * size).coerceAtMost(all.size.toLong()).toInt()
                        val to = (from.toLong() + size).coerceAtMost(all.size.toLong()).toInt()
                        result.set(LibraryResult.ofItemList(ImmutableList.copyOf(all.subList(from, to)), params))
                    }
                    return result
                }
            }).build()
    }

    /** De laatste zoekresultaten per zoektekst (het zoekveld in de auto vraagt ze in pagina's). */
    private val searches = object : LinkedHashMap<String, List<MediaItem>>(8, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, List<MediaItem>>?) = size > 8
    }.let { java.util.Collections.synchronizedMap(it) }

    private fun withUris(items: List<MediaItem>): MutableList<MediaItem> = items.map {
        val uri = if (Podcasts.isEpisode(it.mediaId)) podcastUri(Podcasts.episodeId(it.mediaId)) else musicUri(it.mediaId)
        it.buildUpon().setUri(uri).build()
    }.toMutableList()

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaLibrarySession? = session

    override fun onTaskRemoved(rootIntent: Intent?) {
        val p = session?.player
        if (p == null || !p.playWhenReady || p.mediaItemCount == 0) stopSelf()
    }

    private var podTicker: android.os.Handler? = null

    override fun onDestroy() {
        ticker.removeCallbacks(tick)
        podTicker?.removeCallbacksAndMessages(null)
        podTicker = null
        session?.run {
            countListen(player)
            player.release()
            release()
        }
        session = null
        scope.cancel()
        super.onDestroy()
    }
}
