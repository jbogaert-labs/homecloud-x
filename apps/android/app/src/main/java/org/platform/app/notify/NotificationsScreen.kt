package org.platform.app.notify

import android.Manifest
import android.os.Build
import android.text.format.DateUtils
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.Event
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.ui.errorText

/**
 * Meldingen (0.9.0): het belletje van het platform in de app. Nieuwste eerst, ongelezen vet met
 * een stip; tikken opent de pagina (een map, Gesprekken, een bibliotheek) en markeert ze gelezen.
 * Trek omlaag om te vernieuwen. Bovenaan *Alles gelezen*, en voor een beheerder het Meldingscentrum.
 */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun NotificationsScreen(app: PlatformApp, open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val items by Notifs.items.collectAsState()
    val unread by Notifs.unread.collectAsState()
    var loading by remember { mutableStateOf(true) }
    var errorCause by remember { mutableStateOf<Throwable?>(null) }

    suspend fun reload() {
        loading = true
        errorCause = runCatching { Notifs.check(app) }.exceptionOrNull()
        loading = false
    }
    LaunchedEffect(Unit) { reload() }
    val error = errorCause?.let { errorText(it) }

    // Android 13+: zonder toestemming geen meldingen; één keer vragen op dit scherm
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}
    LaunchedEffect(Unit) {
        if (Build.VERSION.SDK_INT >= 33 && Notifs.enabled(context)) ask.launch(Manifest.permission.POST_NOTIFICATIONS)
    }

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 12.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.notify_title), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
            if (unread > 0) {
                TextButton(onClick = { scope.launch { runCatching { Notifs.markAll(app) } } }) {
                    Text(stringResource(R.string.notify_all_read))
                }
            }
        }
        TextButton(onClick = { open("meldingen") }, modifier = Modifier.padding(horizontal = 8.dp)) {
            Text(stringResource(R.string.notify_admin_board))
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(horizontal = 16.dp)) }
        PullToRefreshBox(isRefreshing = loading, onRefresh = { scope.launch { reload() } }, modifier = Modifier.weight(1f)) {
            if (items.isEmpty() && !loading) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Icon(Icons.Filled.Notifications, contentDescription = null, modifier = Modifier.size(48.dp), tint = MaterialTheme.colorScheme.outline)
                        Text(stringResource(R.string.notify_empty), color = MaterialTheme.colorScheme.outline)
                    }
                }
            } else {
                LazyColumn(Modifier.fillMaxSize()) {
                    items(items, key = { it.id }) { n ->
                        Row(
                            Modifier.fillMaxWidth().clickable {
                                scope.launch { runCatching { if (!n.read) Notifs.markRead(app, listOf(n.id)) } }
                                Notifs.routeOf(n.link)?.let(open)
                            },
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            ListItem(
                                modifier = Modifier.weight(1f),
                                leadingContent = { Icon(iconOf(Notifs.channelOf(n.kind, n.params)), contentDescription = null) },
                                headlineContent = {
                                    Text(
                                        n.text.ifBlank { stringResource(R.string.notify_fallback) },
                                        fontWeight = if (n.read) FontWeight.Normal else FontWeight.SemiBold,
                                        maxLines = 3,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                },
                                supportingContent = { Text(ago(n.at), style = MaterialTheme.typography.bodySmall) },
                                trailingContent = {
                                    if (!n.read) Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primary, modifier = Modifier.size(10.dp)) {}
                                },
                                colors = ListItemDefaults.colors(),
                            )
                            IconButton(onClick = { scope.launch { runCatching { Notifs.delete(app, n.id) } } }) {
                                Icon(Icons.Filled.Close, contentDescription = stringResource(R.string.notify_delete))
                            }
                            Spacer(Modifier.width(4.dp))
                        }
                        HorizontalDivider()
                    }
                }
            }
        }
    }
}

private fun iconOf(c: NChannel): ImageVector = when (c) {
    NChannel.CHAT -> Icons.Filled.Chat
    NChannel.CALL -> Icons.Filled.Phone
    NChannel.SOCIAL -> Icons.Filled.Share
    NChannel.REMINDER -> Icons.Filled.Event
    NChannel.MEDIA -> Icons.Filled.Download
    NChannel.SECURITY -> Icons.Filled.Security
    NChannel.SYSTEM -> Icons.Filled.Notifications
}

/** "5 min. geleden", "gisteren" ... in de taal van het toestel. */
private fun ago(at: String): String =
    runCatching {
        val ms = java.time.OffsetDateTime.parse(at).toInstant().toEpochMilli()
        DateUtils.getRelativeTimeSpanString(ms, System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS).toString()
    }.getOrDefault("")
