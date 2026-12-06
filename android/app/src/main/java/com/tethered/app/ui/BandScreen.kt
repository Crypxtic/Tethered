@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.tethered.app.ui

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.tethered.app.band.PairingUi
import com.tethered.app.data.ApiException
import com.tethered.app.data.BandLinkResponse
import com.tethered.app.data.ConnectBody
import com.tethered.app.data.ConnectResponse
import com.tethered.app.data.DateText
import kotlinx.coroutines.launch

/**
 * Everything about the band: linking the account whose data the dashboard reads (Sensor Bio
 * sign-in, organization request, demo), and this phone's Bluetooth connection through the SDK.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BandScreen(setupMode: Boolean = false) {
    val app = LocalApp.current
    val band = LocalBand.current
    LaunchedEffect(Unit) { runCatching { app.reloadMe() } }

    Column(Modifier.fillMaxSize()) {
        if (!setupMode) TopAppBar(title = { Text("Band") })
        LazyColumn(Modifier.fillMaxSize()) {
            app.bandLinkMessage?.let { item { Notice(it) } }
            app.bandLinkError?.let { item { ErrorBanner(it) } }
            band.lastError?.let { item { ErrorBanner(it) } }
            item { AccountLink() }
            if (app.me?.sdkAvailable == true) item { PhoneConnection(setupMode) }
        }
    }
    band.pairing?.let { PairingDialog(it) }
}

// ------------------------------------------------------------------ account link (whose data the dashboard reads)

@Composable
private fun AccountLink() {
    val app = LocalApp.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val me = app.me ?: return
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var confirmUnlink by remember { mutableStateOf(false) }

    fun act(block: suspend () -> Unit) {
        busy = true
        error = null
        scope.launch {
            try { block() } catch (e: ApiException) { error = e.message } finally { busy = false }
        }
    }

    /** Sensor Bio sign-in in a Custom Tab; the server sends it back to tethered://band/callback. */
    fun signInWithSensorBio() = act {
        app.bandLinkMessage = null
        app.bandLinkError = null
        val r = app.api.post<ConnectBody, ConnectResponse>("/api/band/connect", ConnectBody(app = true))
        CustomTabsIntent.Builder().setShowTitle(true).build().launchUrl(context, Uri.parse(r.url))
    }

    val link = me.band
    SectionCard("Your band's data") {
        if (link == null) {
            Text("No band linked", style = MaterialTheme.typography.titleMedium)
            Muted("Tethered reads your sleep, heart and activity from Sensor Bio. Pick how to link:")
            if (me.sensorbioAvailable) {
                Button({ signInWithSensorBio() }, Modifier.fillMaxWidth(), enabled = !busy) { Text("Sign in with Sensor Bio") }
                Muted("Opens Sensor Bio's sign-in, then comes back here.")
            }
            if (me.orgAvailable) {
                if (me.orgRequest) {
                    Muted("You asked to be linked through your organization. An admin will connect your band soon.")
                    TextButton({ act { app.api.delete<Map<String, Boolean>>("/api/band/org-request"); app.reloadMe() } }, enabled = !busy) {
                        Text("Cancel request")
                    }
                } else {
                    OutlinedButton({ act { app.api.post<Map<String, Boolean>>("/api/band/org-request"); app.reloadMe() } },
                        Modifier.fillMaxWidth(), enabled = !busy) { Text("My organization gave me a band") }
                    Muted("Asks an admin to link it for you.")
                }
            }
            OutlinedButton({ act { app.api.post<BandLinkResponse>("/api/band/demo"); app.reloadMe() } },
                Modifier.fillMaxWidth(), enabled = !busy) { Text("Try with a demo band") }
            Muted("Sample data, so you can see how Tethered works.")
        } else {
            Text(link.title, style = MaterialTheme.typography.titleMedium)
            if (link.needsRelink) {
                Text("Sensor Bio needs you to sign in again before your data can update.", color = Warn)
                if (link.authMode == "org") Muted("Ask your organization's admin to link it again.")
                else Button({ signInWithSensorBio() }, enabled = !busy) { Text("Sign in again") }
            }
            link.linkedAt?.let { LabeledValue("Linked", DateText.ago(it)) }
            link.lastSyncedAt?.let { LabeledValue("Data last fetched", DateText.ago(it)) }
            if (link.provider == "demo" && me.sensorbioAvailable) {
                TextButton({ signInWithSensorBio() }, enabled = !busy) { Text("Connect my own Sensor Bio band instead") }
            }
            TextButton({ confirmUnlink = true }, enabled = !busy) { Text("Unlink", color = MaterialTheme.colorScheme.error) }
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    }

    if (confirmUnlink) {
        AlertDialog(
            onDismissRequest = { confirmUnlink = false },
            title = { Text("Unlink your band?") },
            text = { Text("Your dashboard and groups stop getting new data until you link again. Nothing is deleted from Sensor Bio.") },
            confirmButton = {
                TextButton({
                    confirmUnlink = false
                    act { app.api.delete<BandLinkResponse>("/api/band"); app.lastDashboard = null; app.reloadMe() }
                }) { Text("Unlink", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton({ confirmUnlink = false }) { Text("Cancel") } },
        )
    }
}

// ------------------------------------------------------------------ this phone ↔ band (Sensor Bio SDK)

private fun blePermissions(): Array<String> =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
    else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)

private fun hasBlePermissions(context: Context) =
    blePermissions().all { ContextCompat.checkSelfPermission(context, it) == PackageManager.PERMISSION_GRANTED }

@Composable
private fun PhoneConnection(setupMode: Boolean) {
    val app = LocalApp.current
    val band = LocalBand.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var permitted by remember { mutableStateOf(hasBlePermissions(context)) }
    var confirmForget by remember { mutableStateOf(false) }
    val askPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        permitted = result.values.all { it }
        if (permitted) band.startPairing()
    }
    fun pair() = if (permitted) band.startPairing() else askPermission.launch(blePermissions())

    SectionCard("This phone and your band", footer = "Pairing lets this phone pull data from your band over Bluetooth and send it to Sensor Bio, and shows your heart rate live.") {
        when {
            !band.isSignedIn -> {
                Muted("Connect this phone to Sensor Bio as you, then pair your band.")
                Button({ band.signIn(app.me?.email) }, Modifier.fillMaxWidth(), enabled = !band.isRegistering) {
                    if (band.isRegistering) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                    else Text("Connect this phone")
                }
            }
            !band.hasDevice -> {
                if (!band.bluetoothAvailable) Text("Bluetooth is off. Turn it on to pair.", color = Warn)
                Muted("Hold your band close to the phone. When it's found, press the band's button to confirm.")
                Button({ pair() }, Modifier.fillMaxWidth()) { Text("Pair my band") }
                if (!permitted) Muted("Tethered will ask for permission to find nearby devices.")
                TextButton({ scope.launch { band.signOut() } }) { Text("Disconnect this phone from Sensor Bio") }
            }
            else -> {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Dot(if (band.connected) Good else Color.Gray, 10)
                    Spacer(Modifier.width(8.dp))
                    Text(if (band.connected) "Connected" else "Not connected", fontWeight = FontWeight.Medium)
                }
                band.batteryLevel?.let { LabeledValue("Battery", "$it%${if (band.charging) " · charging" else ""}") }
                band.worn?.let { LabeledValue("On your wrist", if (it) "Yes" else "No") }
                if (band.syncing) {
                    Muted("Syncing ${band.percentSynced}%")
                    LinearProgressIndicator({ band.percentSynced / 100f }, Modifier.fillMaxWidth())
                } else {
                    LabeledValue("Last sync", DateText.agoMillis(band.lastSyncMillis))
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton({ band.syncNow() }, enabled = band.connected && !band.syncing) { Text("Sync now") }
                    OutlinedButton({ band.findMyBand() }, enabled = band.connected) { Text("Find my band") }
                    if (!band.connected) OutlinedButton({ if (permitted) band.reconnect() else askPermission.launch(blePermissions()) }) { Text("Reconnect") }
                }
                if (!setupMode) LiveHeart()
                TextButton({ confirmForget = true }) { Text("Forget this band", color = MaterialTheme.colorScheme.error) }
            }
        }
    }

    if (confirmForget) {
        AlertDialog(
            onDismissRequest = { confirmForget = false },
            title = { Text("Forget this band?") },
            text = { Text("This phone disconnects from the band and clears what the Sensor Bio app stored here. Your account link and history stay.") },
            confirmButton = {
                TextButton({ confirmForget = false; scope.launch { band.signOut() } }) {
                    Text("Forget", color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = { TextButton({ confirmForget = false }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun LiveHeart() {
    val band = LocalBand.current
    HorizontalDivider()
    Row(verticalAlignment = Alignment.CenterVertically) {
        androidx.compose.material3.Icon(Icons.Filled.Favorite, null, tint = Color(0xFFD6457A))
        Spacer(Modifier.width(6.dp))
        Text(band.liveHr?.let { "$it bpm" } ?: "Waiting for heart rate…", style = MaterialTheme.typography.titleMedium)
        band.liveHrv?.let { Spacer(Modifier.width(12.dp)); Muted("HRV $it ms") }
    }
    if (band.hrSamples.size > 1) LineChart(band.hrSamples.map { it.bpm.toDouble() }, Color(0xFFD6457A), minZero = false)
    else Muted("Live heart rate shows while the band is connected and on your wrist.")
}

@Composable
private fun PairingDialog(state: PairingUi) {
    val band = LocalBand.current
    AlertDialog(
        onDismissRequest = { band.finishPairing() },
        title = {
            Text(when (state) {
                is PairingUi.Scanning -> "Looking for your band"
                is PairingUi.Connecting -> "Connecting"
                is PairingUi.AwaitingConfirmation -> "Press the button on your band"
                PairingUi.Paired -> "Band paired"
                is PairingUi.Failed -> "Pairing didn't work"
            })
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                when (state) {
                    is PairingUi.Scanning -> {
                        LinearProgressIndicator(Modifier.fillMaxWidth())
                        if (state.devices.isEmpty()) Muted("Keep the band close to your phone.")
                        else Muted("Tap your band:")
                        state.devices.forEach { d ->
                            Text(d.label, Modifier.fillMaxWidth().clickable { band.choose(d) }.padding(vertical = 10.dp),
                                fontWeight = FontWeight.Medium)
                        }
                    }
                    is PairingUi.Connecting -> {
                        LinearProgressIndicator(Modifier.fillMaxWidth())
                        Muted(state.device.label)
                    }
                    is PairingUi.AwaitingConfirmation -> Muted("Its light will flash. Press the button once to confirm it's yours.")
                    PairingUi.Paired -> Muted("Your band will sync in the background whenever it's near this phone.")
                    is PairingUi.Failed -> Text(state.message)
                }
            }
        },
        confirmButton = {
            when (state) {
                is PairingUi.Failed -> TextButton({ band.retryPairing() }) { Text("Try again") }
                PairingUi.Paired -> TextButton({ band.finishPairing() }) { Text("Done") }
                else -> {}
            }
        },
        dismissButton = {
            if (state !is PairingUi.Paired) TextButton({ band.finishPairing() }) { Text(if (state is PairingUi.Failed) "Close" else "Cancel") }
        },
    )
}
