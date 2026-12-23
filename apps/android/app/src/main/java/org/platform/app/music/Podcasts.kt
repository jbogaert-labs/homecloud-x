package org.platform.app.music

import android.net.Uri
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonObject
import org.platform.app.PlatformApp
import org.platform.app.api.ApiException
import org.platform.app.api.PodcastEpisode
import org.platform.app.api.PodcastEpisodePage
import org.platform.app.api.PodcastFeed
import org.platform.app.api.PodcastProgressIn
import org.platform.app.api.PodcastSubscribeIn

/** Het adres in de wachtrij: platform-podcast://<aflevering-id>; de echte stroom komt bij het spelen. */
const val PODCAST_SCHEME = "platform-podcast"

fun podcastUri(id: String): Uri = Uri.parse("$PODCAST_SCHEME://$id")

/**
 * Podcasts (plugin podcasts, 0.9.2): de API, en hoe een aflevering in de wachtrij van
 * MusicService staat. Een aflevering heeft als mediaId "podep:<id>", zodat MusicService (en
 * Android Auto) hem uit elkaar houdt met een nummer. Waar je stopte, bewaart de server: de app
 * vraagt het bij het spelen (…/play) en stuurt elke 15 s, bij pauze en aan het einde de plek terug.
 */
object Podcasts {
    const val EP = "podep:"

    fun isEpisode(mediaId: String?): Boolean = mediaId?.startsWith(EP) == true

    fun episodeId(mediaId: String): String = mediaId.removePrefix(EP)

    fun mediaId(id: String): String = EP + id

    /** Waar het spelen begint (ms): de bewaarde plek, behalve vlak voor het einde (puur, PureTest). */
    fun resumeMs(positionS: Int, durationS: Int?, played: Boolean): Long = when {
        played || positionS <= 0 -> 0L
        durationS != null && durationS > 0 && positionS >= durationS - 10 -> 0L
        else -> positionS * 1000L
    }

    /** De plek in seconden om te bewaren; null als de speler nog niets weet (puur, PureTest). */
    fun seconds(positionMs: Long): Int? = if (positionMs < 0) null else (positionMs / 1000).toInt()

    /** Abonnementen; null als de plugin uit staat (404) of de server niet te bereiken is. */
    suspend fun feeds(app: PlatformApp): List<PodcastFeed>? = try {
        app.api.get("/api/v1/podcasts/feeds", ListSerializer(PodcastFeed.serializer()))
    } catch (e: Exception) {
        null
    }

    suspend fun episodes(app: PlatformApp, feed: String, limit: Int = 100): PodcastEpisodePage =
        app.api.get("/api/v1/podcasts/feeds/$feed/episodes?limit=$limit", PodcastEpisodePage.serializer())

    /** "continue" (verder luisteren) of "new" (nieuw, niet gehoord). */
    suspend fun list(app: PlatformApp, view: String): List<PodcastEpisode> =
        app.api.get("/api/v1/podcasts/episodes?view=$view", ListSerializer(PodcastEpisode.serializer()))

    suspend fun play(app: PlatformApp, id: String): PodcastEpisode =
        app.api.send("POST", "/api/v1/podcasts/episodes/$id/play", JsonObject.serializer(), JsonObject(emptyMap()), PodcastEpisode.serializer())!!

    suspend fun progress(app: PlatformApp, id: String, positionS: Int, durationS: Int?, played: Boolean? = null) {
        app.api.send<PodcastProgressIn, PodcastEpisode>(
            "PUT",
            "/api/v1/podcasts/episodes/$id/progress",
            PodcastProgressIn.serializer(),
            PodcastProgressIn(positionS, durationS?.takeIf { it > 0 }, played),
            null,
        )
    }

    suspend fun subscribe(app: PlatformApp, url: String): PodcastFeed =
        app.api.send("POST", "/api/v1/podcasts/feeds", PodcastSubscribeIn.serializer(), PodcastSubscribeIn(url), PodcastFeed.serializer())!!

    /** Staat de plugin aan? (een 404 plugin_off of not_found zegt van niet) */
    fun isOff(e: Throwable): Boolean = e is ApiException && e.status == 404

    /** Een aflevering als item voor de wachtrij en voor Android Auto. */
    fun item(app: PlatformApp, ep: PodcastEpisode, feedTitle: String? = null, cover: String? = null): MediaItem =
        MediaItem.Builder()
            .setMediaId(mediaId(ep.id))
            .setUri(podcastUri(ep.id))
            .setMediaMetadata(
                MediaMetadata.Builder()
                    .setTitle(ep.title)
                    .setArtist(ep.feed_title ?: feedTitle)
                    .setAlbumTitle(ep.feed_title ?: feedTitle)
                    .setArtworkUri((ep.cover ?: cover)?.takeIf { it.isNotEmpty() }?.let { Uri.parse(app.api.url(it)) })
                    .setIsBrowsable(false)
                    .setIsPlayable(true)
                    .setMediaType(MediaMetadata.MEDIA_TYPE_PODCAST_EPISODE)
                    .build(),
            )
            .build()
}
