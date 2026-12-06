package com.tethered.app.ui

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.tethered.app.data.ApiException
import com.tethered.app.data.DateText
import com.tethered.app.data.MobilityExercise
import com.tethered.app.data.MobilityResult
import com.tethered.app.data.MobilitySession
import com.tethered.app.data.MobilityStart
import com.tethered.app.data.MobilityStep
import com.tethered.app.data.MotionReadings
import com.tethered.app.data.OkResponse
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.Locale
import kotlin.math.roundToInt

/** Records the phone's accelerometer (m/s², gravity included) with timestamps in ms. */
private class MotionRecorder(context: Context) : SensorEventListener {
    private val manager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val sensor: Sensor? = manager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    val available get() = sensor != null
    private val t = ArrayList<Double>()
    private val x = ArrayList<Double>()
    private val y = ArrayList<Double>()
    private val z = ArrayList<Double>()
    private var origin = 0L

    /** Time since start() in ms, on the same clock as the samples. */
    fun nowMs(): Double = (SystemClock.elapsedRealtimeNanos() - origin) / 1e6

    fun start() {
        synchronized(this) { t.clear(); x.clear(); y.clear(); z.clear() }
        origin = SystemClock.elapsedRealtimeNanos()
        sensor?.let { manager.registerListener(this, it, 20_000) }   // ~50 Hz
    }

    fun stop(): MotionReadings {
        manager.unregisterListener(this)
        synchronized(this) { return MotionReadings(t.toList(), x.toList(), y.toList(), z.toList()) }
    }

    override fun onSensorChanged(event: SensorEvent) {
        val ms = (event.timestamp - origin) / 1e6
        if (ms < 0) return
        synchronized(this) {
            if (t.size >= MAX_SAMPLES) return
            t += ms; x += event.values[0].toDouble(); y += event.values[1].toDouble(); z += event.values[2].toDouble()
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    companion object { const val MAX_SAMPLES = 60_000 }
}

private sealed interface Stage {
    data object History : Stage
    data object Setup : Stage
    data class Zeroing(val session: MobilitySession, val secondsLeft: Int, val recording: Boolean) : Stage
    data class Exercising(val session: MobilitySession, val index: Int, val phase: String, val instruction: String, val progress: Float) : Stage
    data object Uploading : Stage
    data class Done(val session: MobilitySession) : Stage
}

/**
 * Shoulder mobility check: hold the phone in the hand of the arm being checked (screen facing out,
 * like a band on the wrist), zero it with the arm relaxed, then do five guided movements. The
 * server turns the readings into angles and compares them with typical ranges.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MobilityScreen(onBack: () -> Unit) {
    val app = LocalApp.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val recorder = remember { MotionRecorder(context) }
    var stage by remember { mutableStateOf<Stage>(Stage.History) }
    var history by remember { mutableStateOf<List<MobilitySession>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var side by remember { mutableStateOf("right") }
    var practice by remember { mutableStateOf(false) }
    var speak by remember { mutableStateOf(true) }
    var job by remember { mutableStateOf<Job?>(null) }
    var confirmDelete by remember { mutableStateOf<MobilitySession?>(null) }

    var tts by remember { mutableStateOf<TextToSpeech?>(null) }
    DisposableEffect(Unit) {
        var engine: TextToSpeech? = null
        engine = TextToSpeech(context) { status -> if (status == TextToSpeech.SUCCESS) { engine?.setLanguage(Locale.getDefault()); tts = engine } }
        onDispose {
            recorder.stop()
            engine?.shutdown()
        }
    }
    fun say(text: String) { if (speak) tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "mobility") }

    suspend fun loadHistory() {
        try { history = app.api.get<List<MobilitySession>>("/api/mobility/sessions") } catch (e: ApiException) { error = e.message }
    }
    LaunchedEffect(Unit) { loadHistory() }

    fun cancel() {
        job?.cancel()
        job = null
        recorder.stop()
        tts?.stop()
        stage = Stage.History
    }
    BackHandler(enabled = stage != Stage.History) { cancel() }

    /** Zero (3 s still), then the guided movements, recording the whole way through. */
    fun perform(session: MobilitySession) {
        job = scope.launch {
            try {
                val timing = session.timing ?: return@launch
                val steps = session.steps.orEmpty()
                // zero
                stage = Stage.Zeroing(session, 3, recording = false)
                say("Let your arm hang relaxed at your side, holding the phone. Keep still.")
                delay(4_000)
                recorder.start()
                for (s in 3 downTo 1) {
                    stage = Stage.Zeroing(session, s, recording = true)
                    delay(1_000)
                }
                val zero = recorder.stop()
                app.api.post<MotionReadings, MobilitySession>("/api/mobility/sessions/${session.id}/zero", zero)
                say("Zeroed.")
                delay(1_000)

                // movements
                recorder.start()
                val marks = mutableListOf<MobilityStep>()
                for ((i, step) in steps.withIndex()) {
                    val start = recorder.nowMs()
                    suspend fun phase(name: String, text: String, seconds: Double) {
                        say(text)
                        val total = (seconds * 1000).toLong()
                        var elapsed = 0L
                        while (elapsed < total) {
                            stage = Stage.Exercising(session, i, name, text, elapsed / total.toFloat())
                            delay(100)
                            elapsed += 100
                        }
                    }
                    phase("Get ready", "${step.title}. ${step.setup}", timing.setupS)
                    phase("Move", step.instruction, timing.moveS)
                    phase("Hold", step.hold, timing.holdS)
                    phase("Return", "Back to the start, and relax.", timing.returnS)
                    marks += MobilityStep(step.movement, start, recorder.nowMs())
                    delay(1_000)
                }
                val readings = recorder.stop()
                stage = Stage.Uploading
                say("All done. Working out your results.")
                val done = app.api.post<MobilityExercise, MobilitySession>(
                    "/api/mobility/sessions/${session.id}/readings", MobilityExercise(readings, marks))
                stage = Stage.Done(done)
                loadHistory()
            } catch (e: ApiException) {
                recorder.stop()
                error = e.message
                stage = Stage.Setup
            }
        }
    }

    fun begin() {
        error = null
        if (!recorder.available) { error = "This phone has no motion sensor."; return }
        scope.launch {
            try {
                val session = app.api.post<MobilityStart, MobilitySession>("/api/mobility/sessions",
                    MobilityStart(side, if (practice) "practice" else "phone"))
                perform(session)
            } catch (e: ApiException) {
                error = e.message
            }
        }
    }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Shoulder mobility") }, navigationIcon = {
            IconButton({ if (stage == Stage.History) onBack() else cancel() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
        })
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
            error?.let { ErrorBanner(it) }
            when (val s = stage) {
                Stage.History -> {
                    SectionCard {
                        Text("How far does each arm move?", style = MaterialTheme.typography.titleMedium)
                        Muted("Five guided movements, about two minutes. Your phone's motion sensor measures each one and compares it with typical ranges. This is a wellness check, not a diagnosis.")
                        Button({ error = null; stage = Stage.Setup }) { Text("Start a check") }
                    }
                    SectionCard("Past checks") {
                        val list = history
                        when {
                            list == null -> Muted("Loading…")
                            list.isEmpty() -> Muted("None yet.")
                            else -> list.forEach { session ->
                                SessionSummary(session, onDelete = { confirmDelete = session })
                                HorizontalDivider()
                            }
                        }
                    }
                }
                Stage.Setup -> SectionCard("Before you start") {
                    Text("Which arm?")
                    SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                        SegmentedButton(side == "left", { side = "left" }, SegmentedButtonDefaults.itemShape(0, 2)) { Text("Left") }
                        SegmentedButton(side == "right", { side = "right" }, SegmentedButtonDefaults.itemShape(1, 2)) { Text("Right") }
                    }
                    Muted("Hold the phone firmly in your ${side} hand, screen facing away from your body, like a band on your wrist. Stand with space around you.")
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) { Text("Spoken instructions"); Muted("So you don't need to look at the screen.") }
                        Switch(speak, { speak = it })
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) { Text("Practice run"); Muted("Marked as practice in your history.") }
                        Switch(practice, { practice = it })
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button({ begin() }) { Text("Begin") }
                        TextButton({ stage = Stage.History }) { Text("Cancel") }
                    }
                }
                is Stage.Zeroing -> SectionCard("Zeroing") {
                    Text(if (s.recording) "Keep still… ${s.secondsLeft}" else "Let your arm hang relaxed at your side",
                        style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Muted("This is the starting point every movement is measured from.")
                    OutlinedButton({ cancel() }) { Text("Stop") }
                }
                is Stage.Exercising -> {
                    val steps = s.session.steps.orEmpty()
                    val step = steps[s.index]
                    SectionCard("Movement ${s.index + 1} of ${steps.size}") {
                        Text(step.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                        Text(s.phase.uppercase(), color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
                        Text(s.instruction, style = MaterialTheme.typography.titleMedium)
                        LinearProgressIndicator({ s.progress }, Modifier.fillMaxWidth())
                        OutlinedButton({ cancel() }) { Text("Stop") }
                    }
                }
                Stage.Uploading -> SectionCard { Text("Working out your results…"); LinearProgressIndicator(Modifier.fillMaxWidth()) }
                is Stage.Done -> {
                    SectionCard("Your results") { SessionSummary(s.session, onDelete = null) }
                    Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button({ stage = Stage.History }) { Text("Done") }
                        OutlinedButton({ side = if (side == "left") "right" else "left"; stage = Stage.Setup }) { Text("Check the other arm") }
                    }
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }

    confirmDelete?.let { session ->
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            title = { Text("Delete this check?") },
            text = { Text("Its results and recorded readings are removed.") },
            confirmButton = {
                TextButton({
                    confirmDelete = null
                    scope.launch {
                        try {
                            app.api.delete<OkResponse>("/api/mobility/sessions/${session.id}")
                            loadHistory()
                        } catch (e: ApiException) {
                            error = e.message
                        }
                    }
                }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton({ confirmDelete = null }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun SessionSummary(session: MobilitySession, onDelete: (() -> Unit)?) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("${session.side.replaceFirstChar { it.uppercase() }} shoulder${if (session.source == "practice") " (practice)" else ""}",
                    fontWeight = FontWeight.SemiBold)
                Muted(DateText.dateTime(session.completedAt ?: session.createdAt))
            }
            if (onDelete != null) TextButton(onDelete) { Text("Delete") }
        }
        session.summary?.let { Text(it.text) }
        session.results.orEmpty().forEach { ResultRow(it) }
    }
}

@Composable
private fun ResultRow(r: MobilityResult) {
    val color = when (r.status) {
        "normal" -> Good
        "slightly_under" -> Warn
        "under" -> StateStyle.color("rough")
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Dot(color, 8)
        Spacer(Modifier.width(8.dp))
        Text(r.label, Modifier.weight(1f))
        Text(
            when {
                r.error != null -> "Couldn't measure"
                r.angle != null -> "${r.angle.roundToInt()}°${r.normal?.let { " of ~${it.typical.roundToInt()}°" } ?: ""}"
                else -> "–"
            },
            color = color,
        )
    }
    r.error?.let { Muted(it) }
}
