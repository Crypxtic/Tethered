package com.tethered.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.tethered.app.AppTab
import com.tethered.app.data.ApiException
import kotlinx.coroutines.launch

@Composable
fun SignInScreen() {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var creating by rememberSaveable { mutableStateOf(false) }
    var name by rememberSaveable { mutableStateOf("") }
    var email by rememberSaveable { mutableStateOf("") }
    var password by rememberSaveable { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val valid = email.contains("@") && password.length >= (if (creating) 8 else 1) && (!creating || name.isNotBlank())

    Column(
        Modifier.fillMaxSize().safeDrawingPadding().imePadding().verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Text("Tethered", style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold)
        Text(
            "Stay close to the people you care about. Your band notices a rough stretch, you hear about it first, and the people you chose get a gentle nudge to check in.",
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        if (app.pendingInvite != null) Muted("Sign in or create an account to join the group you were invited to.")
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
            SegmentedButton(!creating, { creating = false }, SegmentedButtonDefaults.itemShape(0, 2)) { Text("Sign in") }
            SegmentedButton(creating, { creating = true }, SegmentedButtonDefaults.itemShape(1, 2)) { Text("Create account") }
        }
        if (creating) {
            OutlinedTextField(name, { name = it }, Modifier.fillMaxWidth(), label = { Text("Your name") }, singleLine = true)
        }
        OutlinedTextField(email, { email = it }, Modifier.fillMaxWidth(), label = { Text("Email") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email))
        OutlinedTextField(password, { password = it }, Modifier.fillMaxWidth(),
            label = { Text(if (creating) "Password (8+ characters)" else "Password") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
        OutlinedTextField(app.serverUrl, { app.serverUrl = it }, Modifier.fillMaxWidth(), label = { Text("Tethered server") },
            singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            supportingText = { Text("Emulator: http://10.0.2.2:8000. Phone: your computer's address on the same Wi‑Fi, e.g. http://192.168.1.20:8000.") })
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        Button(
            onClick = {
                busy = true
                error = null
                scope.launch {
                    try {
                        if (creating) app.signUp(name, email, password) else app.signIn(email, password)
                    } catch (e: ApiException) {
                        error = e.message
                    } finally {
                        busy = false
                    }
                }
            },
            enabled = valid && !busy,
            modifier = Modifier.fillMaxWidth().height(50.dp),
        ) {
            if (busy) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
            else Text(if (creating) "Create account" else "Sign in")
        }
    }
}

/** First run after sign-up: 1. link your band, 2. health information, 3. all set. A band is optional. */
@Composable
fun OnboardingScreen() {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var step by rememberSaveable { mutableStateOf(0) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) { runCatching { app.reloadMe() } }
    val me = app.me

    Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        Row(Modifier.fillMaxWidth().padding(16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            listOf("1. Your band", "2. Health info", "3. All set").forEachIndexed { i, label ->
                Text(label, fontWeight = if (i == step) FontWeight.Bold else FontWeight.Normal,
                    color = if (i <= step) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        when (step) {
            0 -> Column(Modifier.weight(1f)) {
                Text("Hi ${me?.firstName ?: "there"}, let's link your band", style = MaterialTheme.typography.titleLarge,
                    modifier = Modifier.padding(horizontal = 16.dp))
                Muted("Your dashboard fills in from your Sensor Bio band.", Modifier.padding(horizontal = 16.dp))
                Column(Modifier.weight(1f)) { BandScreen(setupMode = true) }
                Column(Modifier.fillMaxWidth().padding(16.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Button({ step = 1 }, Modifier.fillMaxWidth()) { Text(if (me?.band == null) "I don't have a band" else "Continue") }
                    if (me?.band == null) {
                        Muted("No band? You can still join groups to look out for friends and family, and link one later.",
                            Modifier.padding(top = 6.dp))
                    }
                }
            }
            1 -> Column(Modifier.weight(1f)) {
                Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                    TextButton({ step = 0 }) { Text("← Back") }
                    TextButton({ step = 2 }) { Text("Skip for now") }
                }
                HealthProfileForm(saveLabel = "Save and continue", onSaved = { step = 2 })
            }
            else -> Column(
                Modifier.weight(1f).fillMaxWidth().padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Icon(Icons.Filled.CheckCircle, null, Modifier.size(64.dp), tint = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.height(12.dp))
                Text("You're all set", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                Spacer(Modifier.height(8.dp))
                Text(
                    when {
                        me?.band == null -> "You can join or start a group now, and link a band later from the Band tab."
                        me?.band?.provider == "demo" -> "Your dashboard is showing the demo band. Connect your own Sensor Bio band from the Band tab whenever you're ready."
                        else -> "Your dashboard will keep itself up to date as your band syncs."
                    },
                    textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                Spacer(Modifier.height(24.dp))
                Button(onClick = {
                    val hasBand = me?.band != null
                    scope.launch {
                        try {
                            app.finishOnboarding()
                            // a pending invite opens its join dialog on top
                            app.go(if (hasBand) AppTab.TODAY else AppTab.GROUPS)
                        } catch (e: ApiException) {
                            error = e.message
                        }
                    }
                }, modifier = Modifier.fillMaxWidth()) {
                    Text(when {
                        app.pendingInvite != null -> "Continue to your invite"
                        me?.band != null -> "Go to my dashboard"
                        else -> "Go to groups"
                    })
                }
                TextButton({ step = 1 }) { Text("← Back") }
            }
        }
    }
}
