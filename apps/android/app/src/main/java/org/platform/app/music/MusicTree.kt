package org.platform.app.music

import android.content.Context
import android.net.Uri
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.AlbumCard
import org.platform.app.api.AlbumDetail
import org.platform.app.api.AlbumPage
import org.platform.app.api.Api
import org.platform.app.api.ArtistDetail
import org.platform.app.api.MediaHome
import org.platform.app.api.SmartList
import org.platform.app.api.appLanguage

/**
 * De boom voor Android Auto en andere bladeraars (0.2.41): root → muziekbibliotheken (en
 * "Offline", en "Slimme lijsten") → albums → nummers. Een id zegt wat het is: "lib:<id>",
 * "album:<id>", "offline", "smart", "smart:<kind>"; een nummer heeft gewoon zijn node-id (zoals
 * in de wachtrij van de app). Slimme lijsten (18-12): meest gespeeld, lang niet gehoord en nieuw
 * toegevoegd (GET /api/v1/media/smart/{kind}).
 *
 * Podcasts (0.9.2, plugin podcasts): met abonnementen ook "podcasts" → Verder luisteren
 * ("podlist:continue"), Nieuw ("podlist:new") en elk abonnement ("podfeed:<id>") →
 * afleveringen ("podep:<id>", Podcasts.EP). Een aflevering begint waar je stopte (MusicService).
 *
 * Zoeken (19-12, VoiceSearch.kt): een artiest uit de resultaten is "artist:<key>" → zijn albums.
 */
object MusicTree {
    const val ROOT = "root"
    const val OFFLINE = "offline"
    const val SMART = "smart"
    private const val SMART_PREFIX = "smart:"
    val SMART_KINDS = listOf("most_played", "forgotten", "recent")

    /** Hooguit zoveel nummers per slimme lijst in de auto. */
    const val SMART_MAX = 100

    /** De naam van een slimme lijst (de auto kent de strings van de app niet altijd). */
    fun smartName(kind: String, en: Boolean = appLanguage() == "en"): String = when (kind) {
        "most_played" -> if (en) "Most played" else "Meest gespeeld"
        "forgotten" -> if (en) "Not heard in a while" else "Lang niet gehoord"
        "recent" -> if (en) "Recently added" else "Nieuw toegevoegd"
        else -> if (en) "Smart playlists" else "Slimme lijsten"
    }
    private const val LIB = "lib:"
    private const val ALBUM = "album:"
    private const val ARTIST = "artist:"
    const val PODCASTS = "podcasts"
    private const val PODLIST = "podlist:"
    private const val PODFEED = "podfeed:"

    /** Hooguit zoveel albums per bibliotheek in de auto (een lange lijst leest daar niet). */
    const val MAX_ALBUMS = 500

    /** Wat een id is (puur, getest in PureTest): ("lib"|"album"|"artist"|"root"|"offline"|"smart"|
     * "smartlist"|"podcasts"|"podlist"|"podfeed"|"podep"|"track", id). */
    fun parse(id: String): Pair<String, String> = when {
        id == ROOT -> "root" to ""
        id == OFFLINE -> "offline" to ""
        id == SMART -> "smart" to ""
        id.startsWith(SMART_PREFIX) -> "smartlist" to id.removePrefix(SMART_PREFIX)
        id == PODCASTS -> "podcasts" to ""
        id.startsWith(PODLIST) -> "podlist" to id.removePrefix(PODLIST)
        id.startsWith(PODFEED) -> "podfeed" to id.removePrefix(PODFEED)
        id.startsWith(Podcasts.EP) -> "podep" to id.removePrefix(Podcasts.EP)
        id.startsWith(LIB) -> "lib" to id.removePrefix(LIB)
        id.startsWith(ALBUM) -> "album" to id.removePrefix(ALBUM)
        id.startsWith(ARTIST) -> "artist" to id.removePrefix(ARTIST)
        else -> "track" to id
    }

    private fun folder(id: String, title: String, type: Int, subtitle: String? = null, art: Uri? = null): MediaItem =
        MediaItem.Builder()
            .setMediaId(id)
            .setMediaMetadata(
                MediaMetadata.Builder()
                    .setTitle(title)
                    .setSubtitle(subtitle)
                    .setArtworkUri(art)
                    .setIsBrowsable(true)
                    .setIsPlayable(false)
                    .setMediaType(type)
                    .build(),
            )
            .build()

    fun root(): MediaItem = folder(ROOT, "HomeCloud-X", MediaMetadata.MEDIA_TYPE_FOLDER_MIXED)

    fun artist(key: String, name: String, albums: Int): MediaItem =
        folder(ARTIST + key, name, MediaMetadata.MEDIA_TYPE_ARTIST, albums.takeIf { it > 0 }?.toString())

    fun album(app: PlatformApp, a: AlbumCard): MediaItem =
        folder(ALBUM + a.id, a.title, MediaMetadata.MEDIA_TYPE_ALBUM, a.album_artist, a.cover?.let { Uri.parse(app.api.url(it)) })

    private fun tracks(app: PlatformApp, d: AlbumDetail): List<MediaItem> = d.tracks.map { t ->
        track(t.node_id, t.title, t.artist ?: d.album.album_artist, d.album.title, d.album.cover?.let { Uri.parse(app.api.url(it)) })
    }

    private fun smartTracks(app: PlatformApp, l: SmartList): List<MediaItem> = smartItems(app, l.items)

    fun smartItems(app: PlatformApp, items: List<org.platform.app.api.SmartTrack>): List<MediaItem> = items.map { s ->
        track(s.track.node_id, s.track.title, s.track.artist, s.album, s.cover?.let { Uri.parse(app.api.url(it)) })
    }

    private fun track(node: String, title: String, artist: String?, album: String?, art: Uri?): MediaItem =
        MediaItem.Builder()
            .setMediaId(node)
            .setUri(musicUri(node))
            .setMediaMetadata(
                MediaMetadata.Builder()
                    .setTitle(title)
                    .setArtist(artist)
                    .setAlbumTitle(album)
                    .setArtworkUri(art)
                    .setIsBrowsable(false)
                    .setIsPlayable(true)
                    .setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC)
                    .build(),
            )
            .build()

    /** De kinderen van `id`; zonder verbinding alleen wat offline staat. */
    suspend fun children(app: PlatformApp, context: Context, id: String): List<MediaItem> {
        val (kind, key) = parse(id)
        return when (kind) {
            "root" -> {
                val offline = if (MusicOffline.albums(context).isNotEmpty()) {
                    listOf(folder(OFFLINE, "Offline", MediaMetadata.MEDIA_TYPE_FOLDER_ALBUMS))
                } else {
                    emptyList()
                }
                val libs = runCatching {
                    app.api.get("/api/v1/media/home", MediaHome.serializer()).libraries.filter { it.kind == "music" }
                }.getOrDefault(emptyList())
                val smart = if (libs.isNotEmpty()) listOf(folder(SMART, smartName(SMART), MediaMetadata.MEDIA_TYPE_FOLDER_PLAYLISTS)) else emptyList()
                // Podcasts alleen met de plugin aan en minstens één abonnement
                val pods = if (Podcasts.feeds(app).isNullOrEmpty()) {
                    emptyList()
                } else {
                    listOf(folder(PODCASTS, context.getString(R.string.podcasts), MediaMetadata.MEDIA_TYPE_FOLDER_PODCASTS))
                }
                smart + libs.map { folder(LIB + it.id, it.name, MediaMetadata.MEDIA_TYPE_FOLDER_ALBUMS) } + pods + offline
            }
            "smart" -> SMART_KINDS.map { folder(SMART_PREFIX + it, smartName(it), MediaMetadata.MEDIA_TYPE_PLAYLIST) }
            "smartlist" -> {
                if (key !in SMART_KINDS) return emptyList()
                smartTracks(app, app.api.get("/api/v1/media/smart/$key?limit=$SMART_MAX", SmartList.serializer()))
            }
            "podcasts" -> {
                val feeds = Podcasts.feeds(app).orEmpty()
                listOf(
                    folder(PODLIST + "continue", context.getString(R.string.podcasts_continue), MediaMetadata.MEDIA_TYPE_FOLDER_PODCASTS),
                    folder(PODLIST + "new", context.getString(R.string.podcasts_new), MediaMetadata.MEDIA_TYPE_FOLDER_PODCASTS),
                ) + feeds.map { f ->
                    folder(
                        PODFEED + f.id,
                        f.title,
                        MediaMetadata.MEDIA_TYPE_PODCAST,
                        f.author.takeIf { it.isNotEmpty() },
                        f.cover.takeIf { it.isNotEmpty() }?.let { Uri.parse(app.api.url(it)) },
                    )
                }
            }
            "podlist" -> Podcasts.list(app, if (key == "new") "new" else "continue").map { Podcasts.item(app, it) }
            "podfeed" -> {
                val page = Podcasts.episodes(app, key)
                page.items.map { Podcasts.item(app, it, page.feed.title, page.feed.cover) }
            }
            "offline" -> MusicOffline.albums(context).map { album(app, it.album) }
            "lib" -> {
                val out = mutableListOf<AlbumCard>()
                var cursor: String? = ""
                while (cursor != null && out.size < MAX_ALBUMS) {
                    val q = if (cursor.isEmpty()) "" else "?cursor=${Api.q(cursor)}"
                    val page = app.api.get("/api/v1/media/libraries/$key/albums$q", AlbumPage.serializer())
                    out += page.items
                    cursor = page.next
                }
                out.take(MAX_ALBUMS).map { album(app, it) }
            }
            "artist" -> app.api.get("/api/v1/media/artists/${Uri.encode(key)}", ArtistDetail.serializer()).albums.map { album(app, it) }
            "album" -> {
                val d = runCatching { app.api.get("/api/v1/media/albums/$key", org.platform.app.api.AlbumDetail.serializer()) }
                    .getOrElse { e -> MusicOffline.album(context, key) ?: throw e }
                tracks(app, d)
            }
            else -> emptyList()
        }
    }
}
