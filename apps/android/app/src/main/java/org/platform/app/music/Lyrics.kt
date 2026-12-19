package org.platform.app.music

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.media3.session.MediaController
import kotlinx.coroutines.delay
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.Api
import org.platform.app.api.ApiException
import org.platform.app.api.LyricLine
import org.platform.app.api.Lyrics

/** Zo vaak (ms) kijkt het venster waar het nummer is. */
private const val POLL_MS = 250L

/**
 * De regel die nu gezongen wordt: de laatste met ms <= positie, of -1 (voor de eerste regel, of
 * zonder tijden). De server sorteert de regels op tijd.
 */
fun lyricIndex(lines: List<LyricLine>, positionMs: Long): Int {
    var lo = 0
    var hi = lines.size - 1
    var found = -1
    while (lo <= hi) {
        val mid = (lo + hi) ushr 1
        val at = lines[mid].ms ?: return -1
        if (at <= positionMs) {
            found = mid
            lo = mid + 1
        } else {
            hi = mid - 1
        }
    }
    return found
}

/** De songtekst van een nummer; 404 (de plugin songteksten staat uit) is geen tekst. */
suspend fun fetchLyrics(app: PlatformApp, nodeId: String): Lyrics = try {
    app.api.get("/api/v1/media/lyrics/${Api.q(nodeId)}", Lyrics.serializer())
} catch (e: ApiException) {
    if (e.status == 404) Lyrics() else throw e
}

/**
 * De songtekst van het nummer dat speelt (plugin songteksten). Met tijden (LRC) licht de regel op
 * die nu gezongen wordt en schuift het venster mee; tik op een regel om ernaartoe te springen.
 */
@Composable
fun LyricsDialog(app: PlatformApp, c: MediaController, tick: Int, onClose: () -> Unit) {
    val nodeId = remember(tick) { c.currentMediaItem?.mediaId }
    var lyrics by remember(nodeId) { mutableStateOf<Lyrics?>(null) }
    var failed by remember(nodeId) { mutableStateOf<String?>(null) }
    var position by remember { mutableLongStateOf(c.currentPosition) }
    val list = rememberLazyListState()
    LaunchedEffect(nodeId) {
        if (nodeId == null) return@LaunchedEffect
        runCatching { fetchLyrics(app, nodeId) }
            .onSuccess { lyrics = it }
            .onFailure { failed = it.message ?: it.javaClass.simpleName }
    }
    LaunchedEffect(Unit) {
        while (true) {
            position = c.currentPosition
            delay(POLL_MS)
        }
    }
    val l = lyrics
    val active = if (l != null && l.synced) lyricIndex(l.lines, position) else -1
    LaunchedEffect(active) {
        if (active >= 0) list.animateScrollToItem((active - 2).coerceAtLeast(0))
    }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(stringResource(R.string.music_lyrics)) },
        text = {
            Column {
                when {
                    failed != null -> Text(failed.orEmpty())
                    l == null -> Text(stringResource(R.string.music_lyrics_loading))
                    l.lines.isEmpty() -> Text(stringResource(R.string.music_lyrics_none))
                    else -> {
                        LazyColumn(state = list, modifier = Modifier.heightIn(max = 420.dp).fillMaxWidth()) {
                            itemsIndexed(l.lines) { i, line ->
                                val ms = line.ms
                                val now = i == active
                                Text(
                                    line.text.ifEmpty { if (l.synced) "♪" else "" },
                                    textAlign = TextAlign.Center,
                                    fontWeight = if (now) FontWeight.SemiBold else FontWeight.Normal,
                                    style = if (now) MaterialTheme.typography.titleMedium else MaterialTheme.typography.bodyLarge,
                                    color = if (!l.synced || now) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .then(if (l.synced && ms != null) Modifier.clickable { c.seekTo(ms) } else Modifier)
                                        .padding(vertical = 4.dp),
                                )
                            }
                        }
                        if (!l.synced) {
                            Text(
                                stringResource(R.string.music_lyrics_unsynced),
                                style = MaterialTheme.typography.bodySmall,
                                modifier = Modifier.padding(top = 8.dp),
                            )
                        }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.close)) } },
    )
}
