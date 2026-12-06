@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.tethered.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Bedtime
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.MonitorHeart
import androidx.compose.material.icons.filled.Air
import androidx.compose.material.icons.filled.WaterDrop
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.tethered.app.AppTab
import com.tethered.app.data.ApiException
import com.tethered.app.data.BaselineEntry
import com.tethered.app.data.BaselineMetric
import com.tethered.app.data.Dashboard
import com.tethered.app.data.DateText
import com.tethered.app.data.DayRecord
import com.tethered.app.data.Fmt
import com.tethered.app.data.NowResponse
import com.tethered.app.data.ReminderSettings
import com.tethered.app.data.SleepNight
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.time.format.TextStyle
import java.util.Locale
import kotlin.math.roundToInt

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DashboardScreen(onAllDays: () -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var dash by remember { mutableStateOf<Dashboard?>(app.lastDashboard) }
    var now by remember { mutableStateOf<NowResponse?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var relink by remember { mutableStateOf<String?>(null) }
    var refreshing by remember { mutableStateOf(false) }

    suspend fun load() {
        refreshing = true
        try {
            val d = app.api.get<Dashboard>("/api/dashboard")
            dash = d
            app.lastDashboard = d
            error = null
            relink = null
            if (d.linked) now = runCatching { app.api.get<NowResponse>("/api/me/now") }.getOrNull()
        } catch (e: ApiException) {
            if (e.status == 409) relink = e.message else error = e.message
        } finally {
            refreshing = false
        }
    }
    LaunchedEffect(Unit) { load() }

    PullToRefreshBox(refreshing, onRefresh = { scope.launch { load() } }, Modifier.fillMaxSize()) {
        LazyColumn(Modifier.fillMaxSize()) {
            error?.let { item { ErrorBanner(it) } }
            val d = dash
            when {
                relink != null -> item {
                    SectionCard {
                        Text("Reconnect your band", style = MaterialTheme.typography.titleMedium)
                        Muted(relink.orEmpty())
                        Button({ app.go(AppTab.BAND) }) { Text("Go to Band") }
                    }
                }
                d == null -> if (refreshing) item { Loading() }
                !d.linked -> item {
                    SectionCard {
                        Text("No band linked", style = MaterialTheme.typography.titleMedium)
                        Muted("Link a Sensor Bio band to see your own sleep, heart and activity here. Without one you can still be part of groups and look out for others.")
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button({ app.go(AppTab.BAND) }) { Text("Link a band") }
                            OutlinedButton({ app.go(AppTab.GROUPS) }) { Text("Go to groups") }
                        }
                    }
                }
                else -> {
                    item { Header(d) }
                    d.note?.let { note ->
                        item {
                            SectionCard {
                                Muted(note)
                                TextButton({ app.go(AppTab.BAND) }) { Text("Connect my band →") }
                            }
                        }
                    }
                    item { HowYoureDoing(d) }
                    now?.let { n -> item { RightNow(n) } }
                    item { Scores(d) }
                    item { Steps(d) }
                    d.sleep?.let { s -> item { LastNight(d, s) } }
                    item { Heart(d) }
                    item { YourUsual(d, onAllDays) }
                }
            }
        }
    }
}

@Composable
private fun Header(d: Dashboard) {
    val app = LocalApp.current
    val parts = buildList {
        DateText.day(d.asOf)?.let { add(DateText.mediumDate(it)) }
        d.device?.type?.let { add(it) }
        d.device?.battery?.let { add("battery ${it.roundToInt()}%") }
        d.device?.lastUpload?.let { add("synced ${DateText.ago(it)}") }
    }
    Column(Modifier.padding(horizontal = 20.dp, vertical = 12.dp)) {
        Text("Hi ${app.me?.firstName ?: "there"}", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
        Muted(parts.joinToString(" · "))
    }
}

@Composable
private fun HowYoureDoing(d: Dashboard) {
    SectionCard("How you're doing", footer = "Compared with your usual (below). These are wellness patterns, not medical advice.") {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Dot(StateStyle.color(d.overall?.state), 14)
            Spacer(Modifier.width(10.dp))
            Text(d.overall?.text ?: "Getting to know your usual", style = MaterialTheme.typography.titleLarge)
        }
        if (d.signals.isEmpty()) Muted("Nothing stands out compared with your usual. Nice and steady.")
        d.signals.forEach { s ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(StateStyle.categoryIcon(s.category), null, Modifier.size(18.dp),
                    tint = if ((s.severity ?: 1) >= 2) Warn else MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.width(8.dp))
                Text(s.text)
            }
        }
    }
}

@Composable
private fun RightNow(n: NowResponse) {
    val app = LocalApp.current
    if (n.presence == null && n.bedtime == null && n.movement == null) return
    SectionCard("Right now") {
        n.presence?.let { p ->
            Text("${p.emoji ?: "🟢"}  ${p.label}${p.detail?.let { " · $it" } ?: ""}", fontWeight = FontWeight.Medium)
            if (p.inferred == true) Muted("Estimated from your usual sleep hours and no recent movement. Your band's data arrives when your phone syncs.")
        }
        val bed = n.bedtime
        val usual = bed?.usualTime
        if (bed != null && usual != null) {
            val m = bed.minutesFromBedtime
            val whenText = when {
                m == null -> ""
                m < 0 -> " · in ${DateText.duration(-m.toDouble())}"
                m <= 180 -> " · ${DateText.duration(m.toDouble())} ago"
                else -> ""
            }
            Text("🌙 Usual bedtime ${DateText.clock(usual)}$whenText")
            Muted(if (bed.source == "personal") "From your recent nights." else "A default until your band has a few nights of sleep.")
        }
        val mv = n.movement
        if (mv != null && n.presence?.status != "asleep") {
            if (mv.sitting == true) {
                Text("🪑 Sitting for ${DateText.duration(mv.stillMin?.toDouble())} · no new steps across syncs")
            } else {
                Text("👟 ${Fmt.int(mv.stepsToday)} steps today${mv.stillMin?.takeIf { it > 0 }?.let { " · no new steps in $it min" } ?: ""}")
            }
            Muted("Checked from your band's syncs (last sync ${DateText.ago(mv.lastSync)}).")
        }
        TextButton({ app.go(AppTab.YOU) }) { Text(remindersLine(n.reminders)) }
    }
}

private fun remindersLine(r: ReminderSettings?): String {
    val on = listOfNotNull(
        "wind-down".takeIf { r?.bedtimeReminder == true },
        "move".takeIf { r?.moveReminder == true },
        "water".takeIf { r?.waterReminder == true },
    )
    return if (on.isEmpty()) "Reminders are off. Change" else "Reminders on: ${on.joinToString(", ")}. Change"
}

@Composable
private fun Scores(d: Dashboard) {
    SectionCard("Scores") {
        Row(Modifier.fillMaxWidth()) {
            ScoreRing("Sleep", d.scores?.sleep, Color(0xFF5B5FC7), Modifier.weight(1f))
            ScoreRing("Recovery", d.scores?.recovery, Color(0xFFD6457A), Modifier.weight(1f))
            ScoreRing("Activity", d.scores?.activity, Color(0xFFE08A1E), Modifier.weight(1f))
        }
    }
}

@Composable
private fun Steps(d: Dashboard) {
    val isToday = DateText.day(d.asOf) == LocalDate.now()
    val steps = d.today?.steps ?: 0.0
    val goal = d.goals?.steps ?: 8000.0
    SectionCard(if (isToday) "Today so far" else (DateText.day(d.asOf)?.let { DateText.mediumDate(it) } ?: "Steps")) {
        Row(verticalAlignment = Alignment.Bottom) {
            Text(Fmt.int(steps), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            Spacer(Modifier.width(6.dp))
            Muted("of ${Fmt.int(goal)} steps", Modifier.padding(bottom = 4.dp))
        }
        LinearProgressIndicator({ (steps / goal.coerceAtLeast(1.0)).toFloat().coerceIn(0f, 1f) }, Modifier.fillMaxWidth(), color = Color(0xFFE08A1E))
        if (d.days.size > 1) {
            BarChart(d.days.map { it.steps }, d.days.map { weekday(it) }, Color(0xFFE08A1E))
        }
        d.vitals?.let { v -> v.heartRate?.let { Muted("Heart rate ${Fmt.int(it)} bpm · ${DateText.time(v.heartRateAt)}") } }
        d.scores?.activity?.let { Muted("Activity score ${Fmt.int(it)}") }
    }
}

private fun weekday(day: DayRecord): String =
    DateText.day(day.date)?.dayOfWeek?.getDisplayName(TextStyle.NARROW, Locale.getDefault()) ?: ""

@Composable
private fun LastNight(d: Dashboard, s: SleepNight) {
    SectionCard("Last night") {
        Row {
            Metric("Asleep", DateText.duration(s.asleepMin), icon = Icons.Filled.Bedtime, modifier = Modifier.weight(1f))
            Metric("Bedtime", DateText.time(s.start).ifBlank { "–" }, modifier = Modifier.weight(1f))
            Metric("Score", Fmt.int(s.score), modifier = Modifier.weight(1f))
        }
        SleepStagesBar(s)
        if (d.days.count { it.sleepMin != null } > 1) {
            Muted("Hours asleep, with your goal")
            LineChart(d.days.map { it.sleepMin?.div(60) }, Color(0xFF5B5FC7), goal = d.goals?.sleepMin?.div(60))
        }
    }
}

@Composable
fun SleepStagesBar(s: SleepNight) {
    val stages = listOf(
        Triple("Deep", s.deepMin ?: 0.0, Color(0xFF3B3F9E)),
        Triple("Light", s.lightMin ?: 0.0, Color(0xFF5B8FD6)),
        Triple("REM", s.remMin ?: 0.0, Color(0xFF4FB6C9)),
        Triple("Awake", s.awakeMin ?: 0.0, Color(0xFFE08A1E)),
    )
    val total = stages.sumOf { it.second }
    if (total <= 0) return
    Row(Modifier.fillMaxWidth().height(12.dp), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        stages.filter { it.second > 0 }.forEach { (_, minutes, color) ->
            Box(Modifier.weight((minutes / total).toFloat()).fillMaxHeight().background(color, RoundedCornerShape(3.dp)))
        }
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        stages.forEach { (label, minutes, color) ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Dot(color, 7)
                Spacer(Modifier.width(4.dp))
                Muted("$label ${DateText.duration(minutes)}")
            }
        }
    }
}

@Composable
private fun Heart(d: Dashboard) {
    val v = d.vitals ?: return
    SectionCard("Heart") {
        Row {
            Column(Modifier.weight(1f)) {
                Metric("Resting HR", Fmt.int(v.restingHr), "bpm", Icons.Filled.Favorite)
                Muted(vsUsual(v.restingHr, d.baseline[BaselineMetric.RESTING_HR.key], " bpm"))
            }
            Column(Modifier.weight(1f)) {
                Metric("HRV", Fmt.int(v.hrv), "ms", Icons.Filled.MonitorHeart)
                Muted(vsUsual(v.hrv, d.baseline[BaselineMetric.HRV.key], " ms"))
            }
        }
        Row {
            Metric("Blood oxygen (night)", Fmt.int(v.spo2), "%", Icons.Filled.WaterDrop, Modifier.weight(1f))
            Metric("Breathing (night)", Fmt.num(v.respRate, 1), "/min", Icons.Filled.Air, Modifier.weight(1f))
        }
        if (d.days.count { it.restingHr != null } > 1) {
            Muted("Resting heart rate by day")
            LineChart(d.days.map { it.restingHr }, Color(0xFFD6457A), minZero = false)
        }
        if (d.days.count { it.restingHrv != null } > 1) {
            Muted("HRV by day")
            LineChart(d.days.map { it.restingHrv }, Color(0xFF3E8E6E), minZero = false)
        }
    }
}

private fun vsUsual(value: Double?, base: BaselineEntry?, unit: String): String {
    val usual = base?.value ?: return ""
    value ?: return ""
    val diff = (value - usual).roundToInt()
    return if (diff == 0) "Same as your usual" else "${if (diff > 0) "+" else ""}$diff$unit vs your usual"
}

@Composable
private fun YourUsual(d: Dashboard, onAllDays: () -> Unit) {
    val app = LocalApp.current
    val n = d.historyDays ?: 0
    SectionCard(
        "Your usual",
        footer = "Built from $n day${if (n == 1) "" else "s"} of your data, plus your health information while there isn't much history yet.",
    ) {
        BaselineMetric.entries.forEach { metric ->
            val e = d.baseline[metric.key]
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(metric.label, Modifier.weight(1f))
                    Text(metric.format(e?.value), fontWeight = FontWeight.Bold)
                    Spacer(Modifier.width(8.dp))
                    Pill(e?.sourceLabel ?: "–")
                }
                e?.why?.let { Muted(it) }
            }
        }
        HorizontalDivider()
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            TextButton(onAllDays) { Text("All days") }
            TextButton({ app.go(AppTab.ACTIVITY) }) { Text("Status history") }
            TextButton({ app.go(AppTab.YOU) }) { Text("Health info") }
        }
        d.device?.let { dev ->
            HorizontalDivider()
            LabeledValue(dev.type ?: "Band", dev.battery?.let { "${it.roundToInt()}% battery" } ?: "")
            dev.lastUpload?.let { LabeledValue("Last sync", DateText.ago(it)) }
        }
    }
}

/** Every stored day, newest first (the website's "All days" table). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AllDaysScreen(onBack: () -> Unit) {
    val app = LocalApp.current
    val days = app.lastDashboard?.days.orEmpty().reversed()
    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("All days") }, navigationIcon = {
            IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
        })
        if (days.isEmpty()) Muted("No days yet.", Modifier.padding(20.dp))
        LazyColumn {
            items(days, key = { it.date }) { d ->
                Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 10.dp)) {
                    Text(DateText.day(d.date)?.let { DateText.dayLabel(it) } ?: d.date, fontWeight = FontWeight.Bold)
                    Row(Modifier.fillMaxWidth().padding(top = 4.dp)) {
                        Cell("Sleep", DateText.duration(d.sleepMin), Modifier.weight(1f))
                        Cell("Bedtime", d.bedHour?.let { DateText.clock(it) } ?: "–", Modifier.weight(1f))
                        Cell("Steps", Fmt.int(d.steps), Modifier.weight(1f))
                    }
                    Row(Modifier.fillMaxWidth().padding(top = 4.dp)) {
                        Cell("Resting HR", Fmt.int(d.restingHr), Modifier.weight(1f))
                        Cell("HRV", Fmt.int(d.restingHrv), Modifier.weight(1f))
                        Cell("Scores", listOf(d.sleepScore, d.recoveryScore, d.activityScore).joinToString(" / ") { Fmt.int(it) }, Modifier.weight(1f))
                    }
                }
                HorizontalDivider()
            }
        }
    }
}

@Composable
private fun Cell(title: String, value: String, modifier: Modifier) {
    Column(modifier) {
        Muted(title)
        Text(value)
    }
}
