package org.platform.app.music

import android.content.Context
import android.os.Bundle
import androidx.media3.common.MediaItem
import org.platform.app.PlatformApp
import org.platform.app.api.Api
import org.platform.app.api.ArtistDetail
import org.platform.app.api.MusicSearch
import java.text.Normalizer
import java.util.Locale

/**
 * "Speel X op HomeCloud-X" (19-12): spraak in Android Auto en de Google Assistent. Media3 maakt van
 * playFromSearch een MediaItem zonder id met requestMetadata.searchQuery (en de extra's van de
 * Assistent, zoals EXTRA_MEDIA_FOCUS); MusicService.onAddMediaItems geeft dat hier door. De
 * Assistent op de telefoon stuurt MEDIA_PLAY_FROM_SEARCH naar MainActivity, die hetzelfde doet.
 *
 * Wat we spelen (pick, puur, getest in PureTest):
 * - geen tekst ("speel muziek op HomeCloud-X"): de slimme lijst Meest gespeeld, anders Nieuw toegevoegd;
 * - de Assistent zegt dat het een album of artiest is (focus): dat album of die artiest;
 * - een nummer, album of artiest met precies die naam, in die volgorde;
 * - anders de nummers die passen, dan het eerste album, dan de eerste artiest.
 * Zoeken gaat naar GET /api/v1/media/music/search (api/app/media/music_search.py).
 */
object VoiceSearch {
    // MediaStore.EXTRA_MEDIA_FOCUS en zijn waarden (de strings zelf, zonder MediaStore te laden)
    private const val FOCUS = "android.intent.extra.focus"
    private const val EXTRA_ARTIST = "android.intent.extra.artist"
    private const val EXTRA_ALBUM = "android.intent.extra.album"
    const val FOCUS_ARTIST = "vnd.android.cursor.item/artist"
    const val FOCUS_ALBUM = "vnd.android.cursor.item/album"

    /** Hooguit zoveel nummers in de wachtrij na één spraakopdracht. */
    const val MAX_TRACKS = 100

    /** Hooguit zoveel albums van een artiest. */
    private const val MAX_ALBUMS = 20

    sealed interface Pick {
        data object Smart : Pick
        data object Nothing : Pick
        data class Tracks(val start: Int = 0) : Pick
        data class Album(val id: String) : Pick
        data class Artist(val key: String) : Pick
    }

    /** Zonder hoofdletters, accenten en leestekens, voor "precies die naam". */
    fun norm(text: String): String =
        Normalizer.normalize(text, Normalizer.Form.NFD)
            .replace(Regex("\\p{M}+"), "")
            .lowercase(Locale.ROOT)
            .replace(Regex("[^\\p{L}\\p{N}]+"), " ")
            .trim()

    /** Wat er moet spelen voor `query` (met de focus en de extra's van de Assistent). */
    fun pick(query: String, focus: String?, artist: String?, album: String?, found: MusicSearch): Pick {
        val q = norm(query)
        if (q.isEmpty() && artist.isNullOrBlank() && album.isNullOrBlank()) return Pick.Smart
        if (focus == FOCUS_ALBUM && found.albums.isNotEmpty()) {
            val want = norm(album ?: query)
            return Pick.Album((found.albums.firstOrNull { norm(it.title) == want } ?: found.albums.first()).id)
        }
        if (focus == FOCUS_ARTIST && found.artists.isNotEmpty()) {
            val want = norm(artist ?: query)
            return Pick.Artist((found.artists.firstOrNull { norm(it.name) == want } ?: found.artists.first()).key)
        }
        found.tracks.indexOfFirst { norm(it.track.title) == q }.takeIf { it >= 0 }?.let { return Pick.Tracks(it) }
        found.albums.firstOrNull { norm(it.title) == q }?.let { return Pick.Album(it.id) }
        found.artists.firstOrNull { norm(it.name) == q }?.let { return Pick.Artist(it.key) }
        if (found.tracks.isNotEmpty()) return Pick.Tracks()
        found.albums.firstOrNull()?.let { return Pick.Album(it.id) }
        found.artists.firstOrNull()?.let { return Pick.Artist(it.key) }
        return Pick.Nothing
    }

    /** Het verzoek voor MusicService: een item zonder id met de zoektekst (zoals Media3 het doet). */
    fun request(query: String, extras: Bundle?): MediaItem =
        MediaItem.Builder()
            .setRequestMetadata(
                MediaItem.RequestMetadata.Builder().setSearchQuery(query).setExtras(extras).build(),
            )
            .build()

    /** Een zoekverzoek in plaats van een gewoon item? */
    fun isRequest(item: MediaItem): Boolean = item.mediaId.isEmpty() && item.requestMetadata.searchQuery != null

    suspend fun search(app: PlatformApp, query: String, limit: Int = 20): MusicSearch =
        app.api.get("/api/v1/media/music/search?q=${Api.q(query.take(100))}&limit=$limit", MusicSearch.serializer())

    /** Het nummer op plek `start` vooraan, de rest in dezelfde volgorde erachter. */
    fun <T> first(items: List<T>, start: Int): List<T> =
        if (start <= 0 || start >= items.size) items else listOf(items[start]) + items.filterIndexed { i, _ -> i != start }

    /** De nummers die moeten spelen, het eerste eerst. Leeg: niets gevonden. */
    suspend fun resolve(app: PlatformApp, context: Context, item: MediaItem): List<MediaItem> {
        val query = item.requestMetadata.searchQuery.orEmpty().trim()
        val extras = item.requestMetadata.extras
        val focus = extras?.getString(FOCUS)
        val artist = extras?.getString(EXTRA_ARTIST)
        val album = extras?.getString(EXTRA_ALBUM)
        val text = query.ifEmpty { listOfNotNull(album, artist).joinToString(" ") }
        val found = if (text.isBlank()) MusicSearch() else search(app, text, 50)
        return when (val p = pick(query, focus, artist, album, found)) {
            Pick.Smart -> {
                val most = MusicTree.children(app, context, "smart:most_played")
                (most.ifEmpty { MusicTree.children(app, context, "smart:recent") }).take(MAX_TRACKS)
            }
            is Pick.Tracks -> first(MusicTree.smartItems(app, found.tracks), p.start).take(MAX_TRACKS)
            is Pick.Album -> MusicTree.children(app, context, "album:${p.id}")
            is Pick.Artist -> {
                val detail = app.api.get("/api/v1/media/artists/${android.net.Uri.encode(p.key)}", ArtistDetail.serializer())
                val out = mutableListOf<MediaItem>()
                for (a in detail.albums.take(MAX_ALBUMS)) {
                    if (out.size >= MAX_TRACKS) break
                    out += runCatching { MusicTree.children(app, context, "album:${a.id}") }.getOrDefault(emptyList())
                }
                out.take(MAX_TRACKS)
            }
            Pick.Nothing -> emptyList()
        }
    }

    /** De resultaten voor het zoekveld in de auto: nummers (spelen), albums en artiesten (bladeren). */
    fun results(app: PlatformApp, found: MusicSearch): List<MediaItem> =
        MusicTree.smartItems(app, found.tracks) +
            found.albums.map { MusicTree.album(app, it) } +
            found.artists.map { MusicTree.artist(it.key, it.name, it.album_count) }
}
