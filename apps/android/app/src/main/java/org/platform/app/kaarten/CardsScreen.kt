package org.platform.app.kaarten

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.ContextWrapper
import android.view.WindowManager
import android.widget.Toast
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.automirrored.filled.AddToHomeScreen
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat
import coil.compose.AsyncImage
import kotlinx.coroutines.launch
import org.platform.app.MainActivity
import org.platform.app.PlatformApp
import org.platform.app.R

/** Winkelkaarten (plugin thuis-winkelkaarten): alle kaarten, ook zonder internet. */
@Composable
fun CardsScreen(app: PlatformApp, open: (String) -> Unit) {
    val context = LocalContext.current
    val state by remember { CardStore.state(app) }.collectAsState()
    var query by rememberSaveable { mutableStateOf("") }
    var result by remember { mutableStateOf<CardStore.Sync?>(null) }
    LaunchedEffect(Unit) { result = CardStore.sync(app) }
    val cards = state?.cards.orEmpty()
    val groups = remember(cards, query) { CardLogic.group(cards, query) }
    val sections = listOf(
        R.string.cards_favorites to groups.favorites,
        R.string.cards_recent to groups.recent,
        R.string.cards_rest to groups.rest,
    ).filter { it.second.isNotEmpty() }
    LazyVerticalGrid(
        columns = GridCells.Adaptive(150.dp),
        contentPadding = PaddingValues(16.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        modifier = Modifier.fillMaxSize(),
    ) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(R.string.cards_title), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
                if (remember { ShortcutManagerCompat.isRequestPinShortcutSupported(context) }) {
                    IconButton(onClick = { pin(context) }) {
                        Icon(Icons.AutoMirrored.Filled.AddToHomeScreen, contentDescription = stringResource(R.string.cards_pin))
                    }
                }
                Button(onClick = { open("kaart_wijzig/new") }) {
                    Icon(Icons.Filled.Add, contentDescription = null, modifier = Modifier.size(18.dp))
                    Text(stringResource(R.string.cards_add), modifier = Modifier.padding(start = 6.dp))
                }
            }
        }
        val note = when (result) {
            CardStore.Sync.OFFLINE -> R.string.cards_offline
            CardStore.Sync.OFF -> R.string.cards_off
            CardStore.Sync.FAILED -> R.string.cards_failed
            CardStore.Sync.REFUSED -> R.string.cards_refused
            else -> null
        }
        if (note != null) item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                Text(stringResource(note), style = MaterialTheme.typography.bodyMedium)
                val waiting = state?.waiting ?: 0
                if (waiting > 0) Text(stringResource(R.string.cards_waiting, waiting), style = MaterialTheme.typography.bodySmall)
            }
        }
        if (cards.isEmpty()) {
            if (result != null) item(span = { GridItemSpan(maxLineSpan) }) { Text(stringResource(R.string.cards_empty)) }
            return@LazyVerticalGrid
        }
        item(span = { GridItemSpan(maxLineSpan) }) {
            OutlinedTextField(
                value = query,
                onValueChange = { query = it.take(100) },
                singleLine = true,
                label = { Text(stringResource(R.string.cards_search)) },
                leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        if (sections.isEmpty()) item(span = { GridItemSpan(maxLineSpan) }) { Text(stringResource(R.string.cards_none)) }
        sections.forEach { (title, list) ->
            item(key = title, span = { GridItemSpan(maxLineSpan) }) {
                val name = if (title == R.string.cards_rest && sections.size == 1) R.string.cards_all else title
                Text(stringResource(name), style = MaterialTheme.typography.titleMedium)
            }
            items(list, key = { it.id }) { c -> Tile(c) { open("kaarten/${c.id}") } }
        }
    }
}

@Composable
private fun Tile(card: ShopCard, onClick: () -> Unit) {
    val color = CardLogic.color(card.title, card.data.kleur)
    val ink = if (CardLogic.lightInk(color)) Color.White else Color.Black
    Column(
        Modifier.fillMaxWidth().aspectRatio(1.586f).clip(RoundedCornerShape(12.dp)).background(Color(color))
            .clickable(onClick = onClick).padding(12.dp),
        verticalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            card.title, color = ink, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold,
            maxLines = 2, overflow = TextOverflow.Ellipsis,
        )
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (card.favorite) Icon(Icons.Filled.Star, contentDescription = stringResource(R.string.cards_favorite), tint = ink, modifier = Modifier.size(16.dp))
            card.shared?.let {
                Text(stringResource(R.string.cards_from, it.owner), color = ink, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

/** De kaarten als eigen icoon op het beginscherm: aan de kassa één tik. */
private fun pin(context: Context) {
    val intent = Intent(context, MainActivity::class.java).setAction("org.platform.app.OPEN").putExtra("route", "kaarten")
    val info = ShortcutInfoCompat.Builder(context, "kaarten")
        .setShortLabel(context.getString(R.string.cards_pin_short))
        .setLongLabel(context.getString(R.string.cards_title))
        .setIcon(IconCompat.createWithResource(context, R.drawable.ic_shortcut_cards))
        .setIntent(intent)
        .build()
    ShortcutManagerCompat.requestPinShortcut(context, info, null)
}

private tailrec fun Context.activity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.activity()
    else -> null
}

/** Zolang dit op het scherm staat: volle helderheid, en het scherm gaat niet uit. */
@Composable
private fun BrightAndAwake() {
    val context = LocalContext.current
    DisposableEffect(Unit) {
        val window = context.activity()?.window
        val before = window?.attributes?.screenBrightness ?: WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
        fun brightness(value: Float) {
            window?.attributes = window?.attributes?.apply { screenBrightness = value }
        }
        brightness(WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_FULL)
        window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        onDispose {
            brightness(before)
            window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }
}

/** De code, zwart op wit, met elk vakje een heel aantal pixels breed (anders scant het slecht). */
@Composable
fun CodeView(data: CardData, name: String, tall: Boolean, modifier: Modifier = Modifier) {
    val matrix = remember(data.codetype, data.nummer) { runCatching { Codes.encode(data.codetype, data.nummer) }.getOrNull() } ?: return
    val label = stringResource(R.string.cards_code, CodeType.of(data.codetype)?.label.orEmpty(), name)
    BoxWithConstraints(modifier.fillMaxWidth().background(Color.White), contentAlignment = Alignment.Center) {
        val density = LocalDensity.current
        val room = constraints.maxWidth
        val limit = with(density) { (if (tall) 420.dp else 140.dp).toPx() }
        // Een vierkante code niet groter dan het scherm hoog is
        val fit = if (matrix.linear) room / matrix.width else minOf(room / matrix.width, (minOf(room.toFloat(), limit) / matrix.height).toInt())
        val px = fit.coerceAtLeast(1)
        val height = if (matrix.linear) with(density) { (if (tall) 180.dp else 70.dp).roundToPx() } else matrix.height * px
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Canvas(
                Modifier.size(with(density) { (matrix.width * px).toDp() }, with(density) { height.toDp() })
                    .semantics { contentDescription = label },
            ) {
                drawRect(Color.White)
                val cell = if (matrix.linear) size.height else px.toFloat()
                for (y in 0 until matrix.height) {
                    var x = 0
                    while (x < matrix.width) {
                        if (!matrix[x, y]) {
                            x++
                            continue
                        }
                        val from = x
                        while (x < matrix.width && matrix[x, y]) x++
                        // Zonder antialiasing: scherpe randen
                        drawIntoBars(from * px, y * cell, (x - from) * px, cell)
                    }
                }
            }
            if (tall && matrix.linear && px < 3) {
                Text(stringResource(R.string.cards_turn), color = Color.DarkGray, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

private fun androidx.compose.ui.graphics.drawscope.DrawScope.drawIntoBars(x: Int, y: Float, w: Int, h: Float) =
    drawRect(Color.Black, Offset(x.toFloat(), y), Size(w.toFloat(), h))

/** Een kaart aan de kassa: de code groot op wit, het nummer eronder, het scherm helder en wakker. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CardScreen(app: PlatformApp, id: String, open: (String) -> Unit, onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val state by remember { CardStore.state(app) }.collectAsState()
    val card = state?.cards?.find { it.id == id }
    var removing by remember { mutableStateOf(false) }
    val gone = state != null && card == null
    LaunchedEffect(gone) {
        if (!gone) return@LaunchedEffect
        if (!removing) Toast.makeText(context, R.string.cards_gone, Toast.LENGTH_LONG).show()
        onBack()
    }
    if (card == null) return
    BrightAndAwake()
    LaunchedEffect(id) { CardStore.used(app, id) }
    var ask by remember { mutableStateOf(false) }
    // Altijd licht, ook met een donker thema: zwart op wit scant
    MaterialTheme(colorScheme = lightColorScheme(primary = MaterialTheme.colorScheme.primary)) {
        Surface(color = Color.White, contentColor = Color.Black, modifier = Modifier.fillMaxSize()) {
            Column(
                Modifier.verticalScroll(rememberScrollState()).padding(vertical = 16.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(card.title, style = MaterialTheme.typography.headlineSmall, textAlign = TextAlign.Center, modifier = Modifier.padding(horizontal = 16.dp))
                CodeView(card.data, card.title, tall = true)
                SelectionContainer {
                    Text(
                        Codes.readable(card.data.kaartnummer?.ifBlank { null } ?: card.data.nummer),
                        style = MaterialTheme.typography.headlineMedium,
                        fontWeight = FontWeight.SemiBold,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.padding(horizontal = 16.dp),
                    )
                }
                card.data.notities?.let { Text(it, modifier = Modifier.padding(horizontal = 16.dp)) }
                FlowRow(horizontalArrangement = Arrangement.Center, modifier = Modifier.padding(horizontal = 8.dp)) {
                    TextButton(onClick = { scope.launch { CardStore.favorite(app, id, !card.favorite) } }) {
                        Text(stringResource(if (card.favorite) R.string.cards_unfavorite else R.string.cards_favorite))
                    }
                    if (card.editable) TextButton(onClick = { open("kaart_wijzig/$id") }) { Text(stringResource(R.string.cards_edit)) }
                    if (card.shared == null) {
                        TextButton(onClick = { open("kaart_delen/$id") }) { Text(stringResource(R.string.cards_share)) }
                        TextButton(onClick = { ask = true }) { Text(stringResource(R.string.cards_remove)) }
                    }
                }
                card.data.foto?.let { node ->
                    AsyncImage(
                        model = CardStore.photo(context, node),
                        contentDescription = stringResource(R.string.cards_photo_of, card.title),
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 32.dp),
                    )
                }
            }
        }
    }
    if (ask) AlertDialog(
        onDismissRequest = { ask = false },
        title = { Text(stringResource(R.string.cards_remove_title, card.title)) },
        text = { Text(stringResource(R.string.cards_remove_shared)) },
        confirmButton = {
            TextButton(onClick = {
                ask = false
                removing = true
                scope.launch { CardStore.delete(app, id) }
            }) { Text(stringResource(R.string.cards_remove)) }
        },
        dismissButton = { TextButton(onClick = { ask = false }) { Text(stringResource(R.string.cancel)) } },
    )
}
