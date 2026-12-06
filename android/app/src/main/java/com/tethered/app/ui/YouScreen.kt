@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.tethered.app.ui

import android.app.DatePickerDialog
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.InputChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.SnapshotStateList
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.tethered.app.data.ApiException
import com.tethered.app.data.DateText
import com.tethered.app.data.HealthProfile
import com.tethered.app.data.HealthProfileUpdate
import com.tethered.app.data.SettingsUpdate
import kotlinx.coroutines.launch
import java.time.LocalDate
import kotlin.math.roundToInt

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun YouScreen(onHealth: () -> Unit, onAdmin: () -> Unit, onMobility: () -> Unit) {
    val app = LocalApp.current
    val band = LocalBand.current
    val scope = rememberCoroutineScope()
    val me = app.me ?: return
    var error by remember { mutableStateOf<String?>(null) }

    fun remind(update: SettingsUpdate) {
        scope.launch {
            try { app.updateReminders(update) } catch (e: ApiException) { error = e.message }
        }
    }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("You") })
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
            error?.let { ErrorBanner(it) }
            SectionCard("Account") {
                Text(me.name, style = MaterialTheme.typography.titleMedium)
                me.email?.let { Muted(it) }
            }
            SectionCard("Reminders", footer = "Sent as notifications, timed to your own evening (${me.settings.tz ?: "your time zone"}).") {
                ReminderRow("Wind-down before bed", "About 30 minutes before your usual bedtime.", me.settings.bedtimeReminder == true) {
                    remind(SettingsUpdate(bedtimeReminder = it))
                }
                ReminderRow("Time to move", "When you've been sitting for a long stretch.", me.settings.moveReminder == true) {
                    remind(SettingsUpdate(moveReminder = it))
                }
                ReminderRow("Drink some water", "A few gentle reminders through the day.", me.settings.waterReminder == true) {
                    remind(SettingsUpdate(waterReminder = it))
                }
            }
            SectionCard("Health") {
                NavRow("Health information", if (me.hasProfile) "Age, height, conditions, goals and emergency contact" else "Not filled in yet", onHealth)
                HorizontalDivider()
                NavRow("Shoulder mobility check", "Measure how far each arm moves, using your phone", onMobility)
            }
            if (me.isAdmin) {
                SectionCard("Admin") {
                    NavRow("Organization bands", "Link people to bands your organization manages", onAdmin)
                }
            }
            SectionCard("Server") {
                Muted(app.serverUrl)
            }
            SectionCard {
                TextButton({
                    scope.launch {
                        if (band.isSignedIn) band.signOut()
                        app.signOut()
                    }
                }) { Text("Sign out", color = MaterialTheme.colorScheme.error) }
            }
        }
    }
}

@Composable
private fun ReminderRow(title: String, detail: String, on: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title)
            Muted(detail)
        }
        Switch(on, onChange)
    }
}

@Composable
private fun NavRow(title: String, detail: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.Medium)
            Muted(detail)
        }
        Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, null)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HealthProfileScreen(onBack: () -> Unit) {
    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Health information") }, navigationIcon = {
            IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
        })
        HealthProfileForm(saveLabel = "Save", onSaved = onBack)
    }
}

private const val CM_PER_IN = 2.54
private const val KG_PER_LB = 0.45359237

/**
 * Health information that sets your starting "usual" before your band has history, plus goals and
 * an emergency contact. Stored metric; shown in the units you pick.
 */
@Composable
fun HealthProfileForm(saveLabel: String, onSaved: () -> Unit) {
    val app = LocalApp.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var loaded by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    var units by remember { mutableStateOf("metric") }
    var birthDate by remember { mutableStateOf<LocalDate?>(null) }
    var sex by remember { mutableStateOf<String?>(null) }
    var heightCm by remember { mutableStateOf("") }
    var heightFt by remember { mutableStateOf("") }
    var heightIn by remember { mutableStateOf("") }
    var weight by remember { mutableStateOf("") }
    val conditions = remember { mutableStateListOf<String>() }
    val medications = remember { mutableStateListOf<String>() }
    val allergies = remember { mutableStateListOf<String>() }
    var emergencyName by remember { mutableStateOf("") }
    var emergencyPhone by remember { mutableStateOf("") }
    var goalSteps by remember { mutableStateOf("") }
    var goalSleepHours by remember { mutableStateOf("") }

    fun showHeight(cm: Double?) {
        heightCm = cm?.roundToInt()?.toString().orEmpty()
        if (cm == null) { heightFt = ""; heightIn = ""; return }
        val totalIn = (cm / CM_PER_IN).roundToInt()
        heightFt = (totalIn / 12).toString()
        heightIn = (totalIn % 12).toString()
    }

    fun heightInCm(): Double? = if (units == "metric") heightCm.toDoubleOrNull()
    else {
        val ft = heightFt.toDoubleOrNull()
        val inch = heightIn.toDoubleOrNull()
        if (ft == null && inch == null) null else ((ft ?: 0.0) * 12 + (inch ?: 0.0)) * CM_PER_IN
    }

    fun weightInKg(): Double? = weight.toDoubleOrNull()?.let { if (units == "metric") it else it * KG_PER_LB }

    LaunchedEffect(Unit) {
        try {
            val p = app.api.get<HealthProfile>("/api/profile")
            units = p.units
            birthDate = DateText.day(p.birthDate)
            sex = p.sex
            showHeight(p.heightCm)
            weight = p.weightKg?.let { if (units == "metric") it else it / KG_PER_LB }?.let { Math.round(it).toString() }.orEmpty()
            conditions.addAll(p.conditions); medications.addAll(p.medications); allergies.addAll(p.allergies)
            emergencyName = p.emergencyName.orEmpty()
            emergencyPhone = p.emergencyPhone.orEmpty()
            goalSteps = p.goalSteps?.toString().orEmpty()
            goalSleepHours = p.goalSleepMin?.let { (it / 60.0).toString().removeSuffix(".0") }.orEmpty()
        } catch (e: ApiException) {
            error = e.message
        }
        loaded = true
    }

    fun switchUnits(to: String) {
        if (to == units) return
        val cm = heightInCm()
        val kg = weightInKg()
        units = to
        showHeight(cm)
        weight = kg?.let { if (to == "metric") it else it / KG_PER_LB }?.let { Math.round(it).toString() }.orEmpty()
    }

    if (!loaded) { Loading(); return }

    Column(Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState())) {
        Muted("Used to set your starting \"usual\" until your band has a couple of weeks of data. Only you see this.",
            Modifier.padding(horizontal = 20.dp, vertical = 8.dp))
        SectionCard("About you") {
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                SegmentedButton(units == "metric", { switchUnits("metric") }, SegmentedButtonDefaults.itemShape(0, 2)) { Text("Metric") }
                SegmentedButton(units == "imperial", { switchUnits("imperial") }, SegmentedButtonDefaults.itemShape(1, 2)) { Text("Imperial") }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Muted("Birth date")
                    Text(birthDate?.let { DateText.mediumDate(it) } ?: "Not set")
                }
                OutlinedButton({
                    val d = birthDate ?: LocalDate.now().minusYears(40)
                    DatePickerDialog(context, { _, y, m, day -> birthDate = LocalDate.of(y, m + 1, day) }, d.year, d.monthValue - 1, d.dayOfMonth)
                        .apply { datePicker.maxDate = System.currentTimeMillis() }
                        .show()
                }) { Text("Choose") }
                if (birthDate != null) IconButton({ birthDate = null }) { Icon(Icons.Filled.Close, "Clear birth date") }
            }
            Muted("Sex")
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("female" to "Female", "male" to "Male", "intersex" to "Intersex", "prefer_not" to "Prefer not to say").forEach { (v, label) ->
                    androidx.compose.material3.FilterChip(sex == v, { sex = if (sex == v) null else v }, label = { Text(label) })
                }
            }
            if (units == "metric") {
                NumberField(heightCm, { heightCm = it }, "Height (cm)")
            } else {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    NumberField(heightFt, { heightFt = it }, "Height (ft)", Modifier.weight(1f))
                    NumberField(heightIn, { heightIn = it }, "(in)", Modifier.weight(1f))
                }
            }
            NumberField(weight, { weight = it }, if (units == "metric") "Weight (kg)" else "Weight (lb)")
        }
        SectionCard("Health conditions and medicines", footer = "Helps make sense of your numbers, e.g. a beta blocker lowers heart rate.") {
            ChipList("Conditions", "e.g. asthma", conditions)
            ChipList("Medications", "e.g. metoprolol", medications)
            ChipList("Allergies", "e.g. penicillin", allergies)
        }
        SectionCard("Goals") {
            NumberField(goalSteps, { goalSteps = it }, "Daily steps (1,000–50,000)")
            NumberField(goalSleepHours, { goalSleepHours = it }, "Sleep each night, hours (4–12)", decimal = true)
        }
        SectionCard("Emergency contact", footer = "Shown only to you, so it's handy when you need it.") {
            OutlinedTextField(emergencyName, { emergencyName = it.take(80) }, Modifier.fillMaxWidth(), label = { Text("Name") }, singleLine = true)
            OutlinedTextField(emergencyPhone, { emergencyPhone = it.take(30) }, Modifier.fillMaxWidth(), label = { Text("Phone") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone))
        }
        error?.let { ErrorBanner(it) }
        Button(
            onClick = {
                busy = true
                error = null
                val body = HealthProfileUpdate(
                    birthDate = birthDate?.toString(),
                    sex = sex,
                    heightCm = heightInCm()?.let { Math.round(it * 10) / 10.0 },
                    weightKg = weightInKg()?.let { Math.round(it * 10) / 10.0 },
                    units = units,
                    conditions = conditions.toList(),
                    medications = medications.toList(),
                    allergies = allergies.toList(),
                    emergencyName = emergencyName.trim().ifBlank { null },
                    emergencyPhone = emergencyPhone.trim().ifBlank { null },
                    goalSteps = goalSteps.toIntOrNull(),
                    goalSleepMin = goalSleepHours.toDoubleOrNull()?.let { (it * 60).roundToInt() },
                )
                scope.launch {
                    try {
                        app.api.put<HealthProfileUpdate, HealthProfile>("/api/profile", body)
                        runCatching { app.reloadMe() }
                        onSaved()
                    } catch (e: ApiException) {
                        error = e.message
                    } finally {
                        busy = false
                    }
                }
            },
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().padding(16.dp),
        ) { Text(saveLabel) }
    }
}

@Composable
private fun NumberField(value: String, onChange: (String) -> Unit, label: String, modifier: Modifier = Modifier.fillMaxWidth(), decimal: Boolean = false) {
    OutlinedTextField(
        value, { v -> onChange(v.filter { it.isDigit() || (decimal && it == '.') }.take(6)) }, modifier,
        label = { Text(label) }, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = if (decimal) KeyboardType.Decimal else KeyboardType.Number),
    )
}

@Composable
private fun ChipList(title: String, placeholder: String, items: SnapshotStateList<String>) {
    var draft by remember { mutableStateOf("") }
    fun add() {
        val v = draft.trim().take(120)
        if (v.isNotEmpty() && v !in items && items.size < 30) items += v
        draft = ""
    }
    Text(title, fontWeight = FontWeight.Medium)
    if (items.isNotEmpty()) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items.toList().forEach { item ->
                InputChip(selected = false, onClick = { items.remove(item) }, label = { Text(item) },
                    trailingIcon = { Icon(Icons.Filled.Close, "Remove $item") })
            }
        }
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(draft, { draft = it }, Modifier.weight(1f), placeholder = { Text(placeholder) }, singleLine = true)
        TextButton({ add() }, enabled = draft.isNotBlank()) { Text("Add") }
    }
}
