package org.platform.app.kaarten

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.net.Uri
import android.util.Log
import android.util.Size
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.platform.app.PlatformApp
import org.platform.app.R
import java.util.concurrent.Executors

private fun reason(code: String): Int = when (code) {
    "kaart_cijfers" -> R.string.cards_bad_cijfers
    "kaart_itf" -> R.string.cards_bad_itf
    "kaart_lengte" -> R.string.cards_bad_lengte
    "kaart_controle" -> R.string.cards_bad_controle
    "kaart_lang" -> R.string.cards_bad_lang
    "kaart_tekens" -> R.string.cards_bad_tekens
    else -> R.string.cards_bad_leeg
}

/** Een kaart toevoegen ("new") of wijzigen: scannen, uit een foto of typen. Werkt zonder internet. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CardFormScreen(app: PlatformApp, id: String, onDone: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val old = remember(id) { CardStore.state(app).value?.cards?.find { it.id == id } }
    var title by rememberSaveable { mutableStateOf(old?.title.orEmpty()) }
    var number by rememberSaveable { mutableStateOf(old?.data?.nummer.orEmpty()) }
    var code by rememberSaveable { mutableStateOf(old?.data?.codetype ?: CodeType.EAN13.id) }
    // Zodra iemand zelf kiest of scant, raadt typen het type niet meer
    var chosen by rememberSaveable { mutableStateOf(old != null) }
    var printed by rememberSaveable { mutableStateOf(old?.data?.kaartnummer.orEmpty()) }
    var color by rememberSaveable { mutableStateOf(old?.data?.kleur.orEmpty()) }
    var notes by rememberSaveable { mutableStateOf(old?.data?.notities.orEmpty()) }
    var own by rememberSaveable { mutableStateOf<Uri?>(null) }
    var scanning by rememberSaveable { mutableStateOf(false) }
    var message by rememberSaveable { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val bad = if (number.isBlank()) null else Codes.problem(code, number)

    fun take(s: Codes.Scan) {
        scanning = false
        number = s.number
        code = s.type.id
        chosen = true
        message = context.getString(R.string.cards_found, s.type.label)
    }

    val camera = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        scanning = ok
        message = if (ok) "" else context.getString(R.string.cards_no_camera)
    }
    val photo = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        scanning = false
        message = context.getString(R.string.cards_reading)
        scope.launch {
            val hit = withContext(Dispatchers.Default) { readPhoto(context, uri) }
            if (hit != null) take(hit) else message = context.getString(R.string.cards_not_found)
        }
    }
    val picture = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri -> if (uri != null) own = uri }
    val images = PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(stringResource(if (old == null) R.string.cards_add else R.string.cards_form_edit), style = MaterialTheme.typography.headlineSmall)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = {
                when {
                    scanning -> scanning = false
                    ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED -> {
                        message = ""
                        scanning = true
                    }
                    else -> camera.launch(Manifest.permission.CAMERA)
                }
            }) { Text(stringResource(if (scanning) R.string.cards_stop else R.string.cards_scan)) }
            OutlinedButton(onClick = { photo.launch(images) }) { Text(stringResource(R.string.cards_photo)) }
        }
        if (scanning) {
            Scanner(
                onScan = ::take,
                onError = {
                    scanning = false
                    message = context.getString(R.string.cards_no_camera)
                },
            )
            Text(stringResource(R.string.cards_aim), style = MaterialTheme.typography.bodySmall)
        }
        if (message.isNotEmpty()) Text(message, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        OutlinedTextField(
            value = title, onValueChange = { title = it.take(300) }, singleLine = true,
            label = { Text(stringResource(R.string.cards_name)) }, modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = number,
            onValueChange = {
                number = it
                message = ""
                if (!chosen) code = Codes.guess(it).id
            },
            label = { Text(stringResource(R.string.cards_number)) },
            isError = bad != null,
            supportingText = bad?.let { { Text(stringResource(reason(it))) } },
            modifier = Modifier.fillMaxWidth(),
        )
        Text(stringResource(R.string.cards_type), style = MaterialTheme.typography.titleSmall)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            CodeType.entries.forEach { type ->
                FilterChip(
                    selected = code == type.id,
                    onClick = {
                        code = type.id
                        chosen = true
                    },
                    label = { Text(type.label) },
                )
            }
        }
        Text(stringResource(R.string.cards_type_hint), style = MaterialTheme.typography.bodySmall)
        if (number.isNotBlank() && bad == null) CodeView(CardData(number, code), title, tall = false)
        Text(stringResource(R.string.cards_color), style = MaterialTheme.typography.titleSmall)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val now = CardLogic.color(title, color)
            CardLogic.COLORS.forEachIndexed { i, hex ->
                val argb = CardLogic.color("", hex)
                val name = stringResource(R.string.cards_color_n, i + 1)
                Box(
                    Modifier.size(48.dp).clip(CircleShape).background(Color(argb))
                        .border(if (argb == now) 4.dp else 0.dp, if (argb == now) MaterialTheme.colorScheme.onSurface else Color.Transparent, CircleShape)
                        .selectable(selected = argb == now, role = Role.RadioButton) { color = hex }
                        .semantics { contentDescription = name },
                )
            }
        }
        OutlinedTextField(
            value = printed, onValueChange = { printed = it.take(200) }, singleLine = true,
            label = { Text(stringResource(R.string.cards_printed)) },
            supportingText = { Text(stringResource(R.string.cards_printed_hint)) },
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = notes, onValueChange = { notes = it.take(5000) },
            label = { Text(stringResource(R.string.cards_notes)) }, modifier = Modifier.fillMaxWidth(),
        )
        OutlinedButton(onClick = { picture.launch(images) }) {
            Text(stringResource(R.string.cards_own) + if (own != null) " ✓" else "")
        }
        Text(stringResource(R.string.cards_own_hint), style = MaterialTheme.typography.bodySmall)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = !busy && title.isNotBlank() && number.isNotBlank() && bad == null, onClick = {
                busy = true
                val data = CardData(
                    nummer = Codes.normal(code, number), codetype = code, kaartnummer = printed.trim().ifEmpty { null },
                    kleur = color.ifEmpty { null }, notities = notes.trim().ifEmpty { null }, foto = old?.data?.foto,
                )
                scope.launch {
                    val card = if (old == null) CardStore.create(app, title.trim(), data) else old.id.also { CardStore.edit(app, old, title.trim(), data) }
                    own?.let { uri ->
                        runCatching { CardStore.addPhoto(app, context, card, uri) }.onFailure {
                            Log.w("Winkelkaarten", "Foto niet bewaard", it)
                            Toast.makeText(context, R.string.cards_own_failed, Toast.LENGTH_LONG).show()
                        }
                    }
                    onDone()
                }
            }) { Text(stringResource(R.string.save)) }
            TextButton(onClick = onDone) { Text(stringResource(R.string.cancel)) }
        }
    }
}

/** Een foto op een paar groottes lezen: een grote foto van een kleine code leest beter verkleind. */
private fun readPhoto(context: Context, uri: Uri): Codes.Scan? {
    fun <T> open(use: (java.io.InputStream) -> T): T? = context.contentResolver.openInputStream(uri)?.use(use)
    return try {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        open { BitmapFactory.decodeStream(it, null, bounds) }
        val longest = maxOf(bounds.outWidth, bounds.outHeight)
        var sample = 1
        while (longest / (sample * 2) >= 2000) sample *= 2
        var hit: Codes.Scan? = null
        for (extra in listOf(1, 2, 4)) {
            val options = BitmapFactory.Options().apply { inSampleSize = sample * extra }
            val bitmap = open { BitmapFactory.decodeStream(it, null, options) } ?: return null
            val w = bitmap.width
            val h = bitmap.height
            val px = IntArray(w * h)
            bitmap.getPixels(px, 0, w, 0, 0, w, h)
            bitmap.recycle()
            hit = Codes.decode(Codes.gray(px, w, h), thorough = true)
            if (hit != null) break
        }
        hit
    } catch (e: Exception) {
        Log.w("Winkelkaarten", "Foto onleesbaar", e)
        null
    }
}

/** Het beeld van de camera, rechtop, zonder de opvulling aan het eind van elke rij. */
private fun gray(image: ImageProxy): Codes.Gray {
    val plane = image.planes[0]
    val w = image.width
    val h = image.height
    val data = ByteArray(w * h)
    for (y in 0 until h) {
        plane.buffer.position(y * plane.rowStride)
        plane.buffer.get(data, y * w, w)
    }
    var out = Codes.Gray(data, w, h)
    repeat(image.imageInfo.rotationDegrees / 90) { out = out.quarterTurn() }
    return out
}

/** De camera: leest tot dezelfde code twee keer na elkaar hetzelfde geeft (Code 39 en ITF hebben
 * geen controlecijfer; één misgelezen beeld zou een verkeerd nummer bewaren). */
@Composable
private fun Scanner(onScan: (Codes.Scan) -> Unit, onError: () -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val scan by rememberUpdatedState(onScan)
    val fail by rememberUpdatedState(onError)
    val view = remember { PreviewView(context).apply { implementationMode = PreviewView.ImplementationMode.COMPATIBLE } }
    DisposableEffect(owner) {
        val worker = Executors.newSingleThreadExecutor()
        val main = ContextCompat.getMainExecutor(context)
        var provider: ProcessCameraProvider? = null
        var closed = false
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener({
            if (closed) return@addListener
            try {
                val cameras = future.get()
                provider = cameras
                val preview = Preview.Builder().build().also { it.surfaceProvider = view.surfaceProvider }
                val analysis = ImageAnalysis.Builder()
                    .setResolutionSelector(
                        ResolutionSelector.Builder().setResolutionStrategy(
                            ResolutionStrategy(Size(1280, 720), ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER),
                        ).build(),
                    )
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                var last: Codes.Scan? = null
                analysis.setAnalyzer(worker) { image ->
                    val hit = image.use { runCatching { Codes.decode(gray(it)) }.getOrNull() } ?: return@setAnalyzer
                    if (hit == last) main.execute { if (!closed) scan(hit) }
                    last = hit
                }
                val back = CameraSelector.DEFAULT_BACK_CAMERA
                cameras.bindToLifecycle(owner, if (cameras.hasCamera(back)) back else CameraSelector.DEFAULT_FRONT_CAMERA, preview, analysis)
            } catch (e: Exception) {
                Log.w("Winkelkaarten", "Camera", e)
                fail()
            }
        }, main)
        onDispose {
            closed = true
            provider?.unbindAll()
            worker.shutdown()
        }
    }
    AndroidView(factory = { view }, modifier = Modifier.fillMaxWidth().height(280.dp).clip(MaterialTheme.shapes.medium))
}
