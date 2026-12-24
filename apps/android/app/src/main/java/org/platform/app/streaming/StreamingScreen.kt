package org.platform.app.streaming

import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.StreamingOverview
import org.platform.app.api.StreamingService
import org.platform.app.ui.Loaded
import org.platform.app.ui.isTv
import org.platform.app.ui.tvFocus

/** Streaming (0.11.0): de diensten van de plugin streaming openen in hun eigen app, en je spelers. */
@Composable
fun StreamingScreen(app: PlatformApp) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val tv = remember { context.isTv() }
    val english = remember { context.resources.configuration.locales[0].language != "nl" }
    Loaded(Unit, { app.api.get("/api/v1/streaming", StreamingOverview.serializer()) }) { data, reload ->
        var link by remember { mutableStateOf("") }
        var busy by remember { mutableStateOf(false) }
        val video = data.services.filter { it.kind == "video" }
        val music = data.services.filter { it.kind == "music" }
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                Text(stringResource(R.string.streaming), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(16.dp))
                Text(
                    stringResource(R.string.streaming_intro),
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(horizontal = 16.dp),
                )
            }
            if (video.isNotEmpty()) {
                item { Header(stringResource(R.string.streaming_video)) }
                items(video, key = { it.id }) { s -> ServiceItem(s, tv, english) }
            }
            if (music.isNotEmpty()) {
                item { Header(stringResource(R.string.streaming_music)) }
                items(music, key = { it.id }) { s -> ServiceItem(s, tv, english) }
            }
            item { Header(stringResource(R.string.streaming_pins)) }
            item {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 16.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    OutlinedTextField(
                        value = link,
                        onValueChange = { link = it },
                        label = { Text(stringResource(R.string.streaming_link)) },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    Button(enabled = !busy && link.isNotBlank(), onClick = {
                        busy = true
                        scope.launch {
                            try {
                                Streaming.addPin(app, link)
                                link = ""
                                reload()
                            } catch (e: Exception) {
                                Toast.makeText(context, e.message ?: "", Toast.LENGTH_LONG).show()
                            } finally {
                                busy = false
                            }
                        }
                    }) { Text(stringResource(R.string.streaming_add)) }
                }
            }
            if (data.pins.isEmpty()) {
                item { Text(stringResource(R.string.streaming_pins_none), modifier = Modifier.padding(16.dp)) }
            }
            items(data.pins, key = { it.id }) { pin ->
                ListItem(
                    headlineContent = { Text(pin.title.ifEmpty { pin.link }, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                    supportingContent = { Text("${pin.service} · ${pin.kind}") },
                    trailingContent = {
                        IconButton(onClick = {
                            scope.launch {
                                runCatching { Streaming.removePin(app, pin.id) }
                                reload()
                            }
                        }) { Icon(Icons.Filled.Delete, contentDescription = stringResource(R.string.streaming_remove)) }
                    },
                    modifier = Modifier.tvFocus().clickable {
                        if (!Streaming.openPin(context, pin)) {
                            Toast.makeText(context, R.string.streaming_no_app, Toast.LENGTH_SHORT).show()
                        }
                    },
                )
            }
            item { Text(stringResource(R.string.streaming_why), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(16.dp)) }
        }
    }
}

@Composable
private fun Header(text: String) {
    Text(text, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(start = 16.dp, top = 20.dp, bottom = 4.dp))
}

@Composable
private fun ServiceItem(s: StreamingService, tv: Boolean, english: Boolean) {
    val context = LocalContext.current
    val installed = remember(s.id) { Streaming.installed(context, s, tv) }
    val how = stringResource(if (installed) R.string.streaming_opens_app else R.string.streaming_opens_site)
    ListItem(
        headlineContent = { Text(s.name) },
        supportingContent = {
            val note = Streaming.noteOf(s, english)
            Text(if (installed || note.isEmpty()) how else "$how · $note", maxLines = 3, overflow = TextOverflow.Ellipsis)
        },
        modifier = Modifier.tvFocus().clickable {
            if (!Streaming.open(context, s, tv)) {
                Toast.makeText(context, R.string.streaming_no_app, Toast.LENGTH_SHORT).show()
            }
        },
    )
}
