package org.platform.app.media

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Shuffle
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import kotlinx.coroutines.launch
import okhttp3.RequestBody.Companion.toRequestBody
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.About
import org.platform.app.api.Api
import org.platform.app.api.Card
import org.platform.app.api.GenreCount
import org.platform.app.api.HomeMore
import org.platform.app.api.ItemBrief
import org.platform.app.api.ProgressBatchIn
import org.platform.app.api.ProgressBatchOut
import org.platform.app.api.ShowSeason
import org.platform.app.api.WatchlistState
import org.platform.app.ui.Loaded
import org.platform.app.ui.imageRequest
import org.platform.app.ui.tvFocus
import kotlin.random.Random

/**
 * Media zoals Plex (0.11.0): filters, Op mijn lijst, Meer zoals dit, gezien markeren en Verras me,
 * zoals de webpagina (web/src/media/Discover.tsx). De server: api/app/routers/media_discover.py.
 * Puur (getest in PureTest): de query van een bibliotheek, de decennia en de willekeurige aflevering.
 */
object Discover {
    /** De volgordes van een bibliotheek (sort=); "random" geeft geen volgende pagina. */
    val SORTS = listOf("title", "added", "year", "rating", "random")

    /** De filter gezien (watched=); "" is alles. */
    val WATCHED = listOf("", "unwatched", "progress", "watched")

    /** De filters van een bibliotheek; leeg = geen filter. */
    data class Filters(
        val genre: String = "",
        val person: String = "",
        val watched: String = "",
        val decade: Int? = null,
    ) {
        val any: Boolean get() = genre.isNotEmpty() || person.isNotEmpty() || watched.isNotEmpty() || decade != null
    }

    /** De query na ?limit=60 voor GET /libraries/{id}/items (elk stuk begint met &). */
    fun libraryQuery(cursor: String, q: String, sort: String, f: Filters): String = buildString {
        if (cursor.isNotEmpty()) append("&cursor=${Api.q(cursor)}")
        if (q.isNotEmpty()) append("&q=${Api.q(q)}")
        if (sort != "title") append("&sort=$sort")
        if (f.genre.isNotEmpty()) append("&genre=${Api.q(f.genre)}")
        if (f.person.isNotEmpty()) append("&person=${Api.q(f.person)}")
        if (f.watched.isNotEmpty()) append("&watched=${f.watched}")
        f.decade?.let { append("&decade=$it") }
    }

    /** De decennia van nu terug tot 1920, nieuwste eerst. */
    fun decades(year: Int): List<Int> = (year / 10 * 10 downTo 1920 step 10).toList()

    /** Een willekeurige aflevering die je nog niet zag (of eender welke als je alles zag). */
    fun randomEpisode(seasons: List<ShowSeason>, rnd: Random = Random.Default): Card? {
        val playable = seasons.flatMap { it.episodes }.filter { it.node_id != null }
        val fresh = playable.filter { !it.watched }
        val pool = fresh.ifEmpty { playable }
        return if (pool.isEmpty()) null else pool[rnd.nextInt(pool.size)]
    }

    /** "★ 7,4" (één cijfer na de komma, in de taal van het toestel). */
    fun ratingLabel(rating: Double): String = "★ " + String.format(java.util.Locale.getDefault(), "%.1f", rating)

    /** "1:42" uit milliseconden (uren:minuten, of minuten:seconden onder het uur). */
    fun clock(ms: Long): String {
        val s = ms / 1000
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
    }

    suspend fun setWatchlist(app: PlatformApp, kind: String, target: String, on: Boolean): Boolean {
        val path = "/api/v1/media/watchlist/$kind/$target"
        return app.api.call(if (on) "PUT" else "DELETE", path, if (on) ByteArray(0).toRequestBody(null) else null)
            .use { app.api.json.decodeFromString(WatchlistState.serializer(), it.body!!.string()).on_watchlist }
    }

    suspend fun markWatched(app: PlatformApp, body: ProgressBatchIn) {
        app.api.send("POST", "/api/v1/media/progress/batch", ProgressBatchIn.serializer(), body, ProgressBatchOut.serializer())
    }

    /** Een film: zijn scherm (over, op mijn lijst, meer zoals dit); de rest speelt meteen af. */
    fun open(card: Card): String? = if (card.kind == "movie" && card.node_id != null) "media/item/${card.node_id}" else target(card)
}

private fun toast(context: android.content.Context, text: String) =
    android.widget.Toast.makeText(context, text, android.widget.Toast.LENGTH_SHORT).show()

/** Op mijn lijst: een knop die wisselt; een volle lijst geeft de melding van de server. */
@Composable
fun WatchlistButton(app: PlatformApp, kind: String, target: String, initial: Boolean) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var on by remember(target, initial) { mutableStateOf(initial) }
    OutlinedButton(
        modifier = Modifier.tvFocus(),
        onClick = {
            scope.launch {
                try {
                    on = Discover.setWatchlist(app, kind, target, !on)
                } catch (e: Exception) {
                    toast(context, e.message ?: "")
                }
            }
        },
    ) {
        Icon(if (on) Icons.Filled.Check else Icons.Filled.Add, contentDescription = null)
        Text(stringResource(if (on) R.string.watchlist_remove else R.string.watchlist_add), modifier = Modifier.padding(start = 4.dp))
    }
}

/** Gezien of niet gezien markeren (POST /progress/batch); daarna herladen. */
@Composable
fun WatchedButton(app: PlatformApp, watched: Boolean, body: (Boolean) -> ProgressBatchIn, labels: Pair<Int, Int>? = null, done: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val (markOn, markOff) = labels ?: (R.string.mark_watched to R.string.mark_unwatched)
    OutlinedButton(
        modifier = Modifier.tvFocus(),
        onClick = {
            scope.launch {
                try {
                    Discover.markWatched(app, body(!watched))
                    done()
                } catch (e: Exception) {
                    toast(context, e.message ?: "")
                }
            }
        },
    ) {
        Icon(Icons.Filled.Check, contentDescription = null)
        Text(stringResource(if (watched) markOff else markOn), modifier = Modifier.padding(start = 4.dp))
    }
}

/** Waardering, genres en mensen; een tik op een genre of persoon filtert de bibliotheek. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AboutFacts(about: About, libraryId: String?, open: (String) -> Unit) {
    if (about.rating == null && about.genres.isEmpty() && about.people.isEmpty()) return
    fun go(param: String, value: String) {
        libraryId?.let { open("media/library/$it?$param=${Api.q(value)}") }
    }
    Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            about.rating?.let { AssistChip(onClick = {}, label = { Text(Discover.ratingLabel(it)) }) }
            about.genres.forEach { g -> AssistChip(modifier = Modifier.tvFocus(), onClick = { go("genre", g) }, label = { Text(g) }) }
        }
        listOf("director" to R.string.job_director, "creator" to R.string.job_creator, "cast" to R.string.job_cast).forEach { (job, label) ->
            val people = about.people.filter { it.job == job }
            if (people.isNotEmpty()) {
                Text(stringResource(label), style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 4.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    people.forEach { p -> AssistChip(modifier = Modifier.tvFocus(), onClick = { go("person", p.name) }, label = { Text(p.name) }) }
                }
            }
        }
    }
}

/** Een rij kaarten die films naar hun scherm stuurt (Meer zoals dit, de rijen van de start). */
@Composable
fun DiscoverRow(app: PlatformApp, title: String, cards: List<Card>, open: (String) -> Unit) {
    if (cards.isEmpty()) return
    Column(Modifier.padding(vertical = 8.dp)) {
        Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp))
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            items(cards, key = { "${it.kind}-${it.node_id}-${it.show_id}" }) { c ->
                Poster(app, c, Modifier.width(120.dp)) { Discover.open(c)?.let(open) }
            }
        }
    }
}

/** De extra rijen van de start: op mijn lijst, best beoordeeld en "omdat je … keek". */
@Composable
fun HomeMoreRows(app: PlatformApp, round: Int, open: (String) -> Unit) {
    var more by remember { mutableStateOf<HomeMore?>(null) }
    LaunchedEffect(round) {
        more = runCatching { app.api.get("/api/v1/media/home/more", HomeMore.serializer()) }.getOrNull()
    }
    val m = more ?: return
    Column {
        DiscoverRow(app, stringResource(R.string.row_watchlist), m.watchlist, open)
        m.because_title?.let { DiscoverRow(app, stringResource(R.string.row_because, it), m.because, open) }
        DiscoverRow(app, stringResource(R.string.row_top_rated), m.top_rated, open)
    }
}

/** Verras me: één willekeurige film die je nog niet zag (in een bibliotheek, of overal). */
@Composable
fun SurpriseButton(app: PlatformApp, libraryId: String?, genre: String = "", open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val none = stringResource(R.string.surprise_none)
    OutlinedButton(
        modifier = Modifier.tvFocus(),
        onClick = {
            scope.launch {
                val q = buildList {
                    libraryId?.let { add("library_id=$it") }
                    if (genre.isNotEmpty()) add("genre=${Api.q(genre)}")
                }.joinToString("&")
                val card = runCatching {
                    app.api.call("GET", "/api/v1/media/surprise" + if (q.isEmpty()) "" else "?$q").use { res ->
                        val text = res.body!!.string()
                        if (text.isBlank() || text == "null") null else app.api.json.decodeFromString(Card.serializer(), text)
                    }
                }.getOrNull()
                val to = card?.let { Discover.open(it) }
                if (to == null) toast(context, none) else open(to)
            }
        },
    ) {
        Icon(Icons.Filled.Shuffle, contentDescription = null)
        Text(stringResource(R.string.surprise), modifier = Modifier.padding(start = 4.dp))
    }
}

/** De filterbalk van een bibliotheek: gezien, genre en decennium, plus de persoon uit een tik. */
@Composable
fun LibraryFilters(app: PlatformApp, libraryId: String, filters: Discover.Filters, change: (Discover.Filters) -> Unit) {
    var genres by remember(libraryId) { mutableStateOf<List<GenreCount>>(emptyList()) }
    LaunchedEffect(libraryId) {
        genres = runCatching {
            app.api.get("/api/v1/media/libraries/$libraryId/genres", kotlinx.serialization.builtins.ListSerializer(GenreCount.serializer()))
        }.getOrDefault(emptyList())
    }
    LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        items(Discover.WATCHED) { w ->
            FilterChip(
                modifier = Modifier.tvFocus(),
                selected = filters.watched == w,
                onClick = { change(filters.copy(watched = w)) },
                label = {
                    Text(
                        stringResource(
                            when (w) {
                                "unwatched" -> R.string.filter_unwatched
                                "progress" -> R.string.filter_progress
                                "watched" -> R.string.filter_watched
                                else -> R.string.filter_all
                            },
                        ),
                    )
                },
            )
        }
        if (genres.isNotEmpty()) {
            item {
                Picker(
                    label = filters.genre.ifEmpty { stringResource(R.string.filter_any_genre) },
                    selected = filters.genre.isNotEmpty(),
                    options = listOf("" to stringResource(R.string.filter_any_genre)) + genres.map { it.name to "${it.name} (${it.count})" },
                ) { change(filters.copy(genre = it)) }
            }
        }
        item {
            val year = java.util.Calendar.getInstance().get(java.util.Calendar.YEAR)
            val context = LocalContext.current
            val decadeLabel = { d: Int -> context.getString(R.string.filter_decade, d) }
            val options = listOf("" to stringResource(R.string.filter_any_decade)) + Discover.decades(year).map { "$it" to decadeLabel(it) }
            Picker(
                label = filters.decade?.let { decadeLabel(it) } ?: stringResource(R.string.filter_any_decade),
                selected = filters.decade != null,
                options = options,
            ) { change(filters.copy(decade = it.toIntOrNull())) }
        }
        if (filters.person.isNotEmpty()) {
            item {
                FilterChip(
                    modifier = Modifier.tvFocus(),
                    selected = true,
                    onClick = { change(filters.copy(person = "")) },
                    label = { Text(stringResource(R.string.filter_person, filters.person)) },
                    trailingIcon = { Icon(androidx.compose.material.icons.Icons.Filled.Check, contentDescription = null) },
                )
            }
        }
        if (filters.any) {
            item {
                AssistChip(modifier = Modifier.tvFocus(), onClick = { change(Discover.Filters()) }, label = { Text(stringResource(R.string.filter_clear)) })
            }
        }
    }
}

/** Een chip die een lijstje opent (genre, decennium); werkt met de afstandsbediening. */
@Composable
private fun Picker(label: String, selected: Boolean, options: List<Pair<String, String>>, choose: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        FilterChip(modifier = Modifier.tvFocus(), selected = selected, onClick = { open = true }, label = { Text("$label ▾") })
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            options.forEach { (value, text) ->
                DropdownMenuItem(text = { Text(text) }, onClick = { open = false; choose(value) })
            }
        }
    }
}

/** Het scherm van een film (0.11.0): afspelen of verder kijken, over, op mijn lijst en meer zoals dit. */
@Composable
fun ItemScreen(app: PlatformApp, id: String, open: (String) -> Unit) {
    var round by remember(id) { mutableStateOf(0) }
    Loaded(id to round, {
        val item = app.api.get("/api/v1/media/items/$id", ItemBrief.serializer())
        val about = runCatching { app.api.get("/api/v1/media/items/$id/about", About.serializer()) }.getOrDefault(About())
        item to about
    }) { (item, about), _ ->
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                (item.backdrop ?: item.poster)?.let {
                    AsyncImage(
                        model = imageRequest(LocalContext.current, app.api.url(it)),
                        contentDescription = null,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f),
                    )
                }
            }
            item {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(item.title, style = MaterialTheme.typography.headlineSmall)
                    val sub = listOfNotNull(item.year?.toString(), item.duration_ms?.takeIf { it > 0 }?.let { Discover.clock(it) }).joinToString(" · ")
                    if (sub.isNotEmpty()) Text(sub, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        val p = item.progress
                        Button(modifier = Modifier.tvFocus(), onClick = { open("play/${item.node_id}") }) {
                            Icon(Icons.Filled.PlayArrow, contentDescription = null)
                            Text(
                                if (p != null && p.position_ms > 0 && !item.watched) stringResource(R.string.media_resume, Discover.clock(p.position_ms))
                                else stringResource(R.string.media_play),
                                modifier = Modifier.padding(start = 4.dp),
                            )
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        WatchlistButton(app, "item", item.node_id, about.on_watchlist)
                        WatchedButton(app, item.watched, { ProgressBatchIn(node_ids = listOf(item.node_id), watched = it) }) { round++ }
                    }
                    item.overview?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
                }
            }
            item { AboutFacts(about, item.library_id, open) }
            item { DiscoverRow(app, stringResource(R.string.similar), about.similar, open) }
        }
    }
}
