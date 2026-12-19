package org.platform.app.telefoon

import android.Manifest
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.AlbumCard
import org.platform.app.api.AlbumPage
import org.platform.app.api.ApiException
import org.platform.app.api.Card as MediaCard
import org.platform.app.api.MediaHome
import org.platform.app.sync.Remote
import org.platform.app.ui.UploadService

/**
 * Telefoon koppelen op het scherm Synchroniseren (0.10.0): aan of uit, toegang tot de meldingen,
 * bestanden naar de cloud en de afstandsbediening.
 */
@Composable
fun TelefoonSection(app: PlatformApp, open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val version by Telefoon.updates.collectAsState()
    var resumed by remember { mutableIntStateOf(0) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { resumed++ }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val prefs = remember { TelefoonPrefs(context) }

    val on = remember(version, resumed) { Telefoon.isOn(context) }
    val access = remember(version, resumed) { PhoneListener.hasAccess(context) }
    val connected = remember(version, resumed) { prefs.connected }
    val lastError = remember(version, resumed) { prefs.lastError }

    fun turnOn() {
        busy = true
        error = null
        scope.launch {
            try {
                Telefoon.enable(app)
            } catch (e: ApiException) {
                error = if (e.status == 404) context.getString(R.string.phone_plugin_off) else e.message
            } catch (e: Exception) {
                error = e.message ?: e.toString()
            } finally {
                busy = false
            }
        }
    }

    val askNotify = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { turnOn() }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        scope.launch {
            try {
                val folder = Remote.folder(app, Remote.root(app).folder.id, prefs.folder).id
                UploadService.start(context, folder, uris)
                Toast.makeText(context, context.getString(R.string.phone_files_busy, prefs.folder), Toast.LENGTH_SHORT).show()
            } catch (e: Exception) {
                Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
            }
        }
    }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(stringResource(R.string.phone_section), style = MaterialTheme.typography.titleMedium)
        Text(stringResource(R.string.phone_hint), style = MaterialTheme.typography.bodySmall)
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.phone_setting), modifier = Modifier.weight(1f))
            Switch(checked = on, enabled = !busy, onCheckedChange = { want ->
                if (want) {
                    if (Build.VERSION.SDK_INT >= 33) askNotify.launch(Manifest.permission.POST_NOTIFICATIONS) else turnOn()
                } else {
                    busy = true
                    scope.launch {
                        try {
                            Telefoon.disable(app)
                        } finally {
                            busy = false
                        }
                    }
                }
            })
        }
        if (on) {
            Text(
                stringResource(if (connected) R.string.phone_connected else R.string.phone_connecting),
                style = MaterialTheme.typography.bodySmall,
            )
            if (!access) {
                Text(stringResource(R.string.phone_access_hint), style = MaterialTheme.typography.bodySmall)
                OutlinedButton(onClick = { openListenerSettings(context) }) { Text(stringResource(R.string.phone_access_open)) }
            } else {
                Text(stringResource(R.string.phone_access_ok), style = MaterialTheme.typography.bodySmall)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { pick.launch("*/*") }) { Text(stringResource(R.string.phone_files)) }
                OutlinedButton(onClick = { open("telefoon") }) { Text(stringResource(R.string.phone_remote)) }
            }
            Text(stringResource(R.string.phone_files_hint, prefs.folder), style = MaterialTheme.typography.bodySmall)
        }
        (error ?: lastError)?.let {
            Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        }
    }
}

private fun openListenerSettings(context: Context) {
    val intent = if (Build.VERSION.SDK_INT >= 30) {
        Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
            .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME, PhoneListener.component(context).flattenToString())
    } else {
        Intent("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS")
    }
    runCatching { context.startActivity(intent) }.onFailure {
        runCatching { context.startActivity(Intent("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS")) }
    }
}

/** 83 → "1:23" (puur, getest in PureTest). */
fun clock(seconds: Double?): String {
    if (seconds == null || seconds.isNaN()) return "–"
    val s = seconds.toLong().coerceAtLeast(0)
    val h = s / 3600
    val m = (s % 3600) / 60
    val sec = (s % 60).toString().padStart(2, '0')
    return if (h > 0) "$h:${m.toString().padStart(2, '0')}:$sec" else "$m:$sec"
}

/**
 * De afstandsbediening (0.10.0): de spelers van het platform (tabbladen, de desktop-app, de tv) en
 * wat er speelt; bedienen en iets uit Verder kijken of een album laten spelen. De eigen muziek
 * van deze app staat er niet tussen (die bedien je hier zelf).
 */
@Composable
fun RemoteScreen(app: PlatformApp) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var players by remember { mutableStateOf<List<RemotePlayer>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var chosen by remember { mutableStateOf<String?>(null) }
    var seek by remember { mutableStateOf<Float?>(null) }
    var video by remember { mutableStateOf<List<MediaCard>>(emptyList()) }
    var albums by remember { mutableStateOf<List<AlbumCard>>(emptyList()) }
    val own = app.session.phoneDevice

    LaunchedEffect(Unit) {
        while (true) {
            try {
                players = TelefoonApi.players(app).filter { it.device_id == null || it.device_id != own }
                error = null
            } catch (e: ApiException) {
                error = if (e.status == 404) context.getString(R.string.phone_plugin_off) else e.message
            } catch (e: Exception) {
                error = e.message ?: e.toString()
            }
            delay(3000)
        }
    }
    LaunchedEffect(Unit) {
        runCatching {
            val home = app.api.get("/api/v1/media/home", MediaHome.serializer())
            video = (home.continue_ + home.next_up).filter { it.node_id != null && it.kind != "show" }
                .distinctBy { it.node_id }.take(12)
            val music = home.libraries.filter { it.kind == "music" }.take(2)
            albums = music.flatMap {
                app.api.get("/api/v1/media/libraries/${it.id}/albums?sort=added", AlbumPage.serializer()).items.take(12)
            }
        }
    }

    val target = players?.firstOrNull { it.id == chosen } ?: players?.firstOrNull()

    fun send(body: ControlIn) {
        val t = target ?: return
        scope.launch {
            try {
                TelefoonApi.control(app, t.id, body)
            } catch (e: Exception) {
                Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_SHORT).show()
            }
        }
    }

    LazyColumn(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Text(stringResource(R.string.phone_remote), style = MaterialTheme.typography.titleLarge)
            Text(stringResource(R.string.phone_remote_hint), style = MaterialTheme.typography.bodySmall)
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        }
        val list = players
        if (list != null && list.isEmpty()) {
            item { Text(stringResource(R.string.phone_remote_none)) }
        }
        items(list.orEmpty(), key = { it.id }) { p ->
            val selected = p.id == target?.id
            Card(
                onClick = { chosen = p.id },
                colors = if (selected) CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer) else CardDefaults.cardColors(),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(Modifier.padding(12.dp)) {
                    Text(p.name, style = MaterialTheme.typography.titleSmall)
                    Text(
                        stringResource(
                            when (p.status) {
                                "playing" -> R.string.phone_status_playing
                                "paused" -> R.string.phone_status_paused
                                else -> R.string.phone_status_idle
                            },
                        ) + " · " + p.title.ifBlank { p.page },
                        style = MaterialTheme.typography.bodySmall,
                        maxLines = 1,
                    )
                }
            }
        }
        target?.let { t ->
            item {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (t.title.isNotBlank()) {
                        Text(t.title, style = MaterialTheme.typography.titleMedium)
                        if (t.subtitle.isNotBlank()) Text(t.subtitle, style = MaterialTheme.typography.bodyMedium)
                    }
                    val duration = t.duration
                    if (duration != null && duration > 0) {
                        Slider(
                            value = seek ?: (t.position ?: 0.0).toFloat().coerceIn(0f, duration.toFloat()),
                            valueRange = 0f..duration.toFloat(),
                            onValueChange = { seek = it },
                            onValueChangeFinished = {
                                seek?.let { send(ControlIn("seek", it.toDouble())) }
                                seek = null
                            },
                        )
                        Text("${clock(seek?.toDouble() ?: t.position)} / ${clock(duration)}", style = MaterialTheme.typography.bodySmall)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        FilledIconButton(onClick = { send(ControlIn("previous")) }, enabled = "previous" in t.can) {
                            Icon(Icons.Filled.SkipPrevious, contentDescription = stringResource(R.string.phone_previous))
                        }
                        TextButton(onClick = { send(ControlIn("seekby", -10.0)) }, enabled = "seek" in t.can) { Text("−10 s") }
                        FilledIconButton(onClick = { send(ControlIn("toggle")) }, enabled = "toggle" in t.can) {
                            Icon(
                                if (t.status == "playing") Icons.Filled.Pause else Icons.Filled.PlayArrow,
                                contentDescription = stringResource(if (t.status == "playing") R.string.phone_pause else R.string.phone_play),
                            )
                        }
                        TextButton(onClick = { send(ControlIn("seekby", 30.0)) }, enabled = "seek" in t.can) { Text("+30 s") }
                        FilledIconButton(onClick = { send(ControlIn("next")) }, enabled = "next" in t.can) {
                            Icon(Icons.Filled.SkipNext, contentDescription = stringResource(R.string.phone_next))
                        }
                    }
                    t.volume?.let { v ->
                        var vol by remember(t.id) { mutableStateOf(v.toFloat()) }
                        Text(stringResource(R.string.phone_volume), style = MaterialTheme.typography.bodySmall)
                        Slider(
                            value = vol,
                            valueRange = 0f..1f,
                            onValueChange = { vol = it },
                            onValueChangeFinished = { send(ControlIn("volume", vol.toDouble())) },
                        )
                    }
                    Text(stringResource(R.string.phone_play_on, t.name), style = MaterialTheme.typography.titleMedium)
                }
            }
            if (video.isNotEmpty()) {
                item { Text(stringResource(R.string.phone_continue), style = MaterialTheme.typography.titleSmall) }
                items(video, key = { "v" + it.node_id }) { c ->
                    TextButton(onClick = { send(ControlIn("open", item = PlayItem("video", c.node_id!!, c.title))) }) {
                        Text(if (c.season != null && c.episode != null) "${c.title} · S${c.season}E${c.episode}" else c.title)
                    }
                }
            }
            if (albums.isNotEmpty()) {
                item { Text(stringResource(R.string.phone_albums), style = MaterialTheme.typography.titleSmall) }
                items(albums, key = { "a" + it.id }) { a ->
                    TextButton(onClick = { send(ControlIn("open", item = PlayItem("album", a.id, a.title))) }) {
                        Text(if (a.album_artist.isNotBlank()) "${a.title} · ${a.album_artist}" else a.title)
                    }
                }
            }
        }
    }
}
