package org.platform.app.notify

import android.Manifest
import android.content.Intent
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import org.platform.app.R

/**
 * Meldingen op het scherm Synchroniseren (0.9.0): aan of uit, *Meteen* (verbinding openhouden),
 * en een knop naar de instellingen van Android (geluid en "Niet storen" per soort).
 */
@Composable
fun NotifySection() {
    val context = LocalContext.current
    var on by remember { mutableStateOf(Notifs.enabled(context)) }
    var direct by remember { mutableStateOf(Notifs.direct(context)) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}

    Text(stringResource(R.string.notify_section), style = MaterialTheme.typography.titleMedium)
    Toggle(stringResource(R.string.notify_on), on) { v ->
        if (v && Build.VERSION.SDK_INT >= 33) ask.launch(Manifest.permission.POST_NOTIFICATIONS)
        Notifs.setEnabled(context, v)
        on = v
    }
    if (on) {
        Toggle(stringResource(R.string.notify_direct), direct) { v ->
            Notifs.setDirect(context, v)
            direct = v
        }
        Text(stringResource(R.string.notify_direct_hint), style = MaterialTheme.typography.bodySmall)
        OutlinedButton(onClick = {
            context.startActivity(
                Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            )
        }) { Text(stringResource(R.string.notify_android_settings)) }
    }
}

@Composable
private fun Toggle(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(label, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
