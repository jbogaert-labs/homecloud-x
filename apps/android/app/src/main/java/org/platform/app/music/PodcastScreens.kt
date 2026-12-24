package org.platform.app.music

import android.content.Context
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import coil.compose.AsyncImage
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.PodcastEpisode
import org.platform.app.api.PodcastFeed
import org.platform.app.ui.Loaded

/** Een aflevering afspelen in MusicService (de wachtrij wordt alleen deze aflevering). */
fun playPodcast(app: PlatformApp, context: Context, ep: PodcastEpisode, feedTitle: String? = null, cover: String? = null) {
    val item = Podcasts.item(app, ep, feedTitle, cover)
    val f = Music.controller(context)
    f.addListener({
        val c = runCatching { f.get() }.getOrNull() ?: return@addListener
        c.shuffleModeEnabled = false
        c.setMediaItems(listOf(item), 0, Podcasts.resumeMs(ep.position_s, ep.duration_s, ep.played))
        c.prepare()
        c.play()
    }, ContextCompat.getMainExecutor(context))
}

/** "1:02:03" of "12:34" uit seconden (puur, PureTest). */
fun clock(seconds: Int): String {
    val s = seconds.coerceAtLeast(0)
    val h = s / 3600
    val m = (s % 3600) / 60
    val sec = s % 60
    return if (h > 0) "%d:%02d:%02d".format(h, m, sec) else "%d:%02d".format(m, sec)
}

@Composable
private fun PodCover(app: PlatformApp, cover: String?, size: Int) {
    AsyncImage(
        model = cover?.takeIf { it.isNotEmpty() }?.let { app.api.url(it) },
        contentDescription = null,
        contentScale = ContentScale.Crop,
        modifier = Modifier.size(size.dp).clip(RoundedCornerShape(6.dp)),
    )
}

@Composable
private fun EpisodeItem(app: PlatformApp, ep: PodcastEpisode, showFeed: Boolean, onPlay: () -> Unit) {
    val left = if (ep.position_s > 0 && !ep.played && ep.duration_s != null) ep.duration_s - ep.position_s else null
    val meta = listOfNotNull(
        if (showFeed) ep.feed_title else null,
        ep.published_at?.take(10),
        ep.duration_s?.let { clock(it) },
        left?.let { stringResource(R.string.podcasts_left, clock(it)) },
        if (ep.played) stringResource(R.string.podcasts_played) else null,
        if (ep.downloaded) stringResource(R.string.podcasts_on_server) else null,
    ).joinToString(" · ")
    ListItem(
        leadingContent = if (showFeed) ({ PodCover(app, ep.cover, 48) }) else null,
        headlineContent = { Text(ep.title, maxLines = 2, overflow = TextOverflow.Ellipsis) },
        supportingContent = {
            Column {
                Text(meta, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
                val d = ep.duration_s
                if (ep.position_s > 0 && !ep.played && d != null && d > 0) {
                    LinearProgressIndicator(
                        progress = { (ep.position_s.toFloat() / d).coerceIn(0f, 1f) },
                        modifier = Modifier.fillMaxWidth().padding(top = 4.dp),
                    )
                }
            }
        },
        modifier = Modifier.clickable(onClick = onPlay),
    )
}

/** Podcasts: verder luisteren, abonneren met een adres, en de abonnementen. */
@Composable
fun PodcastsScreen(app: PlatformApp, open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    Loaded(Unit, {
        val feeds = app.api.get("/api/v1/podcasts/feeds", kotlinx.serialization.builtins.ListSerializer(PodcastFeed.serializer()))
        feeds to Podcasts.list(app, "continue")
    }) { (feeds, going), reload ->
        var url by remember { mutableStateOf("") }
        var busy by remember { mutableStateOf(false) }
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                Text(stringResource(R.string.podcasts), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(16.dp))
            }
            item {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    OutlinedTextField(
                        value = url,
                        onValueChange = { url = it },
                        label = { Text(stringResource(R.string.podcasts_url)) },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    Button(enabled = !busy && url.isNotBlank(), onClick = {
                        busy = true
                        scope.launch {
                            try {
                                val f = Podcasts.subscribe(app, url.trim())
                                url = ""
                                Toast.makeText(context, context.getString(R.string.podcasts_subscribed, f.title), Toast.LENGTH_SHORT).show()
                                reload()
                            } catch (e: Exception) {
                                Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
                            } finally {
                                busy = false
                            }
                        }
                    }) { Text(stringResource(R.string.podcasts_subscribe)) }
                }
            }
            if (going.isNotEmpty()) {
                item {
                    Text(stringResource(R.string.podcasts_continue), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(16.dp, 16.dp, 16.dp, 4.dp))
                }
                items(going, key = { "c" + it.id }) { ep -> EpisodeItem(app, ep, showFeed = true) { playPodcast(app, context, ep) } }
            }
            item {
                Text(stringResource(R.string.podcasts_feeds), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(16.dp, 16.dp, 16.dp, 4.dp))
            }
            if (feeds.isEmpty()) {
                item { Text(stringResource(R.string.podcasts_none), modifier = Modifier.padding(16.dp)) }
            }
            items(feeds, key = { "f" + it.id }) { f ->
                ListItem(
                    leadingContent = { PodCover(app, f.cover, 56) },
                    headlineContent = { Text(f.title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                    supportingContent = { Text(pluralStringResource(R.plurals.podcasts_count, f.episodes, f.episodes, f.unplayed), style = MaterialTheme.typography.bodySmall) },
                    modifier = Modifier.clickable { open("podcasts/${f.id}") },
                )
            }
        }
    }
}

/** De afleveringen van één abonnement; tik om te spelen (verder waar je stopte). */
@Composable
fun PodcastFeedScreen(app: PlatformApp, id: String) {
    val context = LocalContext.current
    Loaded(id, { Podcasts.episodes(app, id) }) { page, _ ->
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    PodCover(app, page.feed.cover, 96)
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(page.feed.title, style = MaterialTheme.typography.titleLarge)
                        if (page.feed.author.isNotEmpty()) Text(page.feed.author, style = MaterialTheme.typography.bodyMedium)
                        Text(
                            page.feed.description,
                            maxLines = 4,
                            overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
            items(page.items, key = { it.id }) { ep ->
                EpisodeItem(app, ep, showFeed = false) { playPodcast(app, context, ep, page.feed.title, page.feed.cover) }
            }
        }
    }
}
