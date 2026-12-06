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
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.roundToInt
import kotlin.math.sqrt

/** "Held still for N seconds": steady readings and the arm not drifting (same rule as the website). */
private class Stillness(private val g: Double) {
    private val win = ArrayDeque<DoubleArray>()
    private var since: Double? = null
    private var angleAt: Double? = null

    fun push(t: Double, x: Double, y: Double, z: Double, angle: Double?) {
        win.addLast(doubleArrayOf(t, x, y, z))
        while (win.isNotEmpty() && t - win.first()[0] > 500) win.removeFirst()
        var still = win.size >= 5
        if (still) {
            for (k in 1..3) {
                val m = win.sumOf { it[k] } / win.size
                val sd = sqrt(win.sumOf { (it[k] - m) * (it[k] - m) } / win.size)
                if (sd > 0.06 * g) still = false
            }
            if (abs(sqrt(x * x + y * y + z * z) / g - 1) > 0.12) still = false
        }
        val at = angleAt
        if (still && since != null && angle != null && at != null && abs(angle - at) > 3) still = false
        if (!still) { since = null; angleAt = null; return }
        if (since == null) { since = t; angleAt = angle }
    }

    fun seconds(now: Double): Double = since?.let { (now - it) / 1000 } ?: 0.0
    fun since(): Double? = since
    fun reset() { since = null; angleAt = null; win.clear() }
}

/** Live angle from the start pose: smoothed gravity direction against the saved reference. */
private class LiveAngle {
    private var ref: DoubleArray? = null
    private var lp: DoubleArray? = null

    fun push(x: Double, y: Double, z: Double) {
        lp = lp?.let { doubleArrayOf(it[0] * 0.85 + x * 0.15, it[1] * 0.85 + y * 0.15, it[2] * 0.85 + z * 0.15) } ?: doubleArrayOf(x, y, z)
    }
    fun setRef() { lp?.let { ref = unit(it) } }
    fun angle(): Double? {
        val r = ref ?: return null
        val u = unit(lp ?: return null)
        val dot = (u[0] * r[0] + u[1] * r[1] + u[2] * r[2]).coerceIn(-1.0, 1.0)
        return Math.toDegrees(acos(dot))
    }
    private fun unit(v: DoubleArray): DoubleArray {
        val n = sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).takeIf { it > 0 } ?: 1.0
        return doubleArrayOf(v[0] / n, v[1] / n, v[2] / n)
    }
}

/**
 * Records the phone's accelerometer (m/s², gravity included) with timestamps in ms, from start()
 * until stop(), and keeps a live angle and stillness reading. Events arrive on the main thread.
 */
private class MotionRecorder(context: Context) : SensorEventListener {
    private val manager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val sensor: Sensor? = manager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    val available get() = sensor != null
    val live = LiveAngle()
    val still = Stillness(SensorManager.GRAVITY_EARTH.toDouble())
    private val t = ArrayList<Double>()
    private val x = ArrayList<Double>()
    private val y = ArrayList<Double>()
    private val z = ArrayList<Double>()
    private var origin = 0L
    private var running = false

    /** Time since start() in ms, on the same clock as the samples. */
    fun nowMs(): Double = (SystemClock.elapsedRealtimeNanos() - origin) / 1e6

    fun start() {
        if (running) return
        synchronized(this) { t.clear(); x.clear(); y.clear(); z.clear() }
        origin = SystemClock.elapsedRealtimeNanos()
        sensor?.let { manager.registerListener(this, it, 20_000) }   // ~50 Hz
        running = true
    }

    fun stop() {
        manager.unregisterListener(this)
        running = false
    }

    /** The readings recorded between two times (ms since start). */
    fun slice(from: Double, to: Double): MotionReadings = synchronized(this) {
        val keep = t.indices.filter { t[it] in from..to }
        MotionReadings(keep.map { t[it] }, keep.map { x[it] }, keep.map { y[it] }, keep.map { z[it] })
    }

    override fun onSensorChanged(event: SensorEvent) {
        val ms = (event.timestamp - origin) / 1e6
        if (ms < 0) return
        val (ax, ay, az) = Triple(event.values[0].toDouble(), event.values[1].toDouble(), event.values[2].toDouble())
        live.push(ax, ay, az)
        still.push(ms, ax, ay, az, live.angle())
        synchronized(this) {
            if (t.size >= MAX_SAMPLES) return
            t += ms; x += ax; y += ay; z += az
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    companion object { const val MAX_SAMPLES = 60_000 }
}

private sealed interface Stage {
    data object History : Stage
    data object Setup : Stage
    data class Zeroing(val session: MobilitySession, val waitingLong: Boolean) : Stage
    data class ZeroFailed(val session: MobilitySession, val message: String) : Stage
    data class Ready(val session: MobilitySession) : Stage
    data class Exercising(
        val session: MobilitySession, val index: Int, val phase: String, val instruction: String,
        val progress: Float?, val angle: Double?,
    ) : Stage
    data object Uploading : Stage
    data class Done(val session: MobilitySession) : Stage
}

private const val UP = "Slowly come back to the start: forearm pointing up."

/**
 * Shoulder mobility check, lying shoulder rotation: lie on your back, upper arm out to the side,
 * elbow bent 90° with the forearm pointing up, phone held in that hand. Zero when still, then
 * rotate toward the legs and toward the head. The band (if connected) and the phone buzz when
 * the start is saved, when each rotation has been held still long enough, and at the end. The
 * server turns the readings into angles and compares them with healthy adult ranges.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MobilityScreen(onBack: () -> Unit) {
    val app = LocalApp.current
    val band = LocalBand.current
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

    /** Runs a timed phase, reporting progress 0..1 every 100 ms. */
    suspend fun timed(seconds: Double, show: (Float) -> Unit) {
        val began = recorder.nowMs()
        while (true) {
            val p = ((recorder.nowMs() - began) / (seconds * 1000)).toFloat()
            if (p >= 1f) break
            show(p)
            delay(100)
        }
    }

    /** Zero: wait for real stillness in the start pose, buzz, then save it on the server. */
    fun zero(session: MobilitySession) {
        job?.cancel()
        job = scope.launch {
            val timing = session.timing ?: return@launch
            try {
                recorder.start()
                recorder.still.reset()
                stage = Stage.Zeroing(session, waitingLong = false)
                say(session.exercise?.zero ?: "Lie in the start position, forearm pointing straight up. Relax and keep still.")
                val began = recorder.nowMs()
                while (recorder.still.seconds(recorder.nowMs()) < timing.zeroS) {
                    if (recorder.nowMs() - began > 10_000) stage = Stage.Zeroing(session, waitingLong = true)
                    delay(100)
                }
                val now = recorder.nowMs()
                val from = recorder.still.since() ?: (now - timing.zeroS * 1000)
                val readings = recorder.slice(from, now)            // just the still part
                band.buzz("zeroed")
                say("Zeroed.")
                app.api.post<MotionReadings, MobilitySession>("/api/mobility/sessions/${session.id}/zero", readings)
                recorder.live.setRef()
                stage = Stage.Ready(session)
            } catch (e: ApiException) {
                stage = Stage.ZeroFailed(session, e.message)
            }
        }
    }

    /** The guided rotations: get into position, move and hold still until the buzz, come back. */
    fun workout(session: MobilitySession) {
        job?.cancel()
        job = scope.launch {
            val timing = session.timing ?: return@launch
            val steps = session.steps.orEmpty()
            try {
                val begin = recorder.nowMs()
                val marks = mutableListOf<MobilityStep>()
                for ((i, step) in steps.withIndex()) {
                    val start = recorder.nowMs()
                    say("${step.title}. ${step.setup}")
                    timed(timing.setupS) { p -> stage = Stage.Exercising(session, i, "Get into position", step.setup, p, null) }
                    recorder.live.setRef()                        // measured from this start pose

                    say(step.instruction)
                    recorder.still.reset()
                    val began = recorder.nowMs()
                    var timedOut = false
                    while (true) {
                        val now = recorder.nowMs()
                        val a = recorder.live.angle()
                        stage = Stage.Exercising(session, i, "Move, then hold still", step.instruction, null, a)
                        if (a != null && a >= 10 && recorder.still.seconds(now) >= timing.holdS) break
                        if (now - began > timing.maxMoveS * 1000) { timedOut = true; break }
                        delay(100)
                    }
                    band.buzz("hold_done")

                    val back = if (timedOut) "Time's up for this one. $UP" else UP
                    say(back)
                    timed(timing.returnS) { p -> stage = Stage.Exercising(session, i, "Return", back, p, recorder.live.angle()) }
                    marks += MobilityStep(step.movement, start, recorder.nowMs())
                }
                val readings = recorder.slice(begin, recorder.nowMs())
                recorder.stop()
                band.buzz("complete")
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
                zero(session)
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
                        Text("How far does your shoulder rotate?", style = MaterialTheme.typography.titleMedium)
                        Muted("Two slow rotations lying on your back, about a minute. Your phone's motion sensor measures each one and compares it with healthy adult ranges. This is a wellness check, not a diagnosis.")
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
                    Muted("Lie on your back. Move your $side upper arm out to the side at shoulder height, resting on the floor, and bend your elbow to 90° so your forearm points straight up. Hold the phone firmly in your $side hand.")
                    Muted(if (band.connected) "Your band buzzes at each cue, and so does the phone."
                          else "The phone vibrates at each cue. Connect your band on the Band tab to feel it on your wrist too.")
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
                is Stage.Zeroing -> SectionCard("Zeroing the sensor") {
                    Text(s.session.exercise?.zero ?: "Lie in the start position, forearm pointing straight up. Relax and keep still.",
                        style = MaterialTheme.typography.titleMedium)
                    Muted(if (s.waitingLong) "Still waiting for you to keep still… Relax your arm and let it rest." else "Wait for the buzz.")
                    LinearProgressIndicator(Modifier.fillMaxWidth())
                    OutlinedButton({ cancel() }) { Text("Stop") }
                }
                is Stage.ZeroFailed -> SectionCard("Let's try that again") {
                    Text(s.message, color = MaterialTheme.colorScheme.error)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button({ zero(s.session) }) { Text("Zero again") }
                        TextButton({ cancel() }) { Text("Stop") }
                    }
                }
                is Stage.Ready -> SectionCard("Zeroed ✓") {
                    Text("Your starting position is saved. Every movement is measured from here.")
                    Text("Next: two slow rotations. After each one, hold still until you feel the buzz, then come back to the start.")
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button({ workout(s.session) }) { Text("I'm ready") }
                        OutlinedButton({ zero(s.session) }) { Text("Zero again") }
                    }
                }
                is Stage.Exercising -> {
                    val steps = s.session.steps.orEmpty()
                    val step = steps[s.index]
                    SectionCard("Rotation ${s.index + 1} of ${steps.size}") {
                        Text(step.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                        Text(s.phase.uppercase(), color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
                        Text(s.instruction, style = MaterialTheme.typography.titleMedium)
                        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(s.angle?.let { "${it.roundToInt()}°" } ?: "–", style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold)
                            Muted("approximate, live")
                        }
                        s.progress?.let { p -> LinearProgressIndicator({ p }, Modifier.fillMaxWidth()) }
                            ?: Muted("Hold still at the end until you feel the buzz.")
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
