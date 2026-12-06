package com.tethered.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Bedtime
import androidx.compose.material.icons.filled.Circle
import androidx.compose.material.icons.filled.DirectionsWalk
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.MonitorHeart
import androidx.compose.material.icons.filled.Sensors
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.tethered.app.AppModel
import com.tethered.app.band.BandManager

val LocalApp = staticCompositionLocalOf<AppModel> { error("AppModel not provided") }
val LocalBand = staticCompositionLocalOf<BandManager> { error("BandManager not provided") }

private val Brand = Color(0xFF337A88)

@Composable
fun TetheredTheme(content: @Composable () -> Unit) {
    val colors = if (isSystemInDarkTheme()) {
        darkColorScheme(primary = Color(0xFF7FC4D1), secondary = Color(0xFF9CCFB8))
    } else {
        lightColorScheme(primary = Brand, secondary = Color(0xFF3E8E6E))
    }
    MaterialTheme(colorScheme = colors, content = content)
}

object StateStyle {
    fun color(state: String?): Color = when (state) {
        "steady" -> Color(0xFF2E9D5B)
        "off" -> Color(0xFFE08A1E)
        "rough" -> Color(0xFFD64545)
        else -> Color.Gray
    }

    fun label(state: String?): String = when (state) {
        "steady" -> "Doing steady"
        "off" -> "A bit off"
        "rough" -> "Rough stretch"
        else -> state.orEmpty()
    }

    fun categoryIcon(category: String): ImageVector = when (category) {
        "sleep" -> Icons.Filled.Bedtime
        "recovery" -> Icons.Filled.Favorite
        "activity" -> Icons.Filled.DirectionsWalk
        "stress" -> Icons.Filled.MonitorHeart
        "presence" -> Icons.Filled.Sensors
        else -> Icons.Filled.Circle
    }
}

val Warn = Color(0xFFE08A1E)
val Good = Color(0xFF2E9D5B)

@Composable
fun SectionCard(title: String? = null, modifier: Modifier = Modifier, footer: String? = null, content: @Composable ColumnScope.() -> Unit) {
    Column(modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)) {
        if (title != null) {
            Text(title.uppercase(), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(start = 4.dp, bottom = 6.dp))
        }
        Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow)) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp), content = content)
        }
        if (footer != null) {
            Text(footer, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(start = 4.dp, top = 6.dp))
        }
    }
}

@Composable
fun ErrorBanner(message: String) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Filled.Warning, contentDescription = null, tint = Warn)
        Spacer(Modifier.width(8.dp))
        Text(message, color = Warn, style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
fun Notice(message: String) {
    Text("✓ $message", color = Good, style = MaterialTheme.typography.bodyMedium,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp))
}

@Composable
fun Loading() {
    Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
}

@Composable
fun Muted(text: String, modifier: Modifier = Modifier) {
    Text(text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = modifier)
}

@Composable
fun LabeledValue(label: String, value: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label)
        Text(value, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
fun Metric(title: String, value: String, unit: String = "", icon: ImageVector? = null, modifier: Modifier = Modifier) {
    Column(modifier) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (icon != null) {
                Icon(icon, null, Modifier.size(14.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.width(4.dp))
            }
            Muted(title)
        }
        Row(verticalAlignment = Alignment.Bottom) {
            Text(value, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            if (unit.isNotEmpty()) {
                Spacer(Modifier.width(3.dp))
                Muted(unit, Modifier.padding(bottom = 3.dp))
            }
        }
    }
}

/** A 0-100 score as a ring. */
@Composable
fun ScoreRing(title: String, value: Double?, tint: Color, modifier: Modifier = Modifier) {
    val shown = value?.let { "${Math.round(it)}" } ?: "–"
    Column(modifier.semantics { contentDescription = "$title score $shown" }, horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.size(68.dp), contentAlignment = Alignment.Center) {
            Canvas(Modifier.fillMaxSize()) {
                val stroke = 8.dp.toPx()
                val inset = stroke / 2
                val arcSize = Size(size.width - stroke, size.height - stroke)
                drawArc(tint.copy(alpha = 0.18f), 0f, 360f, false, Offset(inset, inset), arcSize, style = Stroke(stroke))
                val sweep = 360f * ((value ?: 0.0) / 100.0).coerceIn(0.0, 1.0).toFloat()
                drawArc(tint, -90f, sweep, false, Offset(inset, inset), arcSize, style = Stroke(stroke, cap = StrokeCap.Round))
            }
            Text(shown, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        }
        Spacer(Modifier.height(4.dp))
        Muted(title)
    }
}

/** Simple bar chart for a short series (e.g. steps per day). */
@Composable
fun BarChart(values: List<Double?>, labels: List<String>, color: Color, modifier: Modifier = Modifier) {
    val max = (values.filterNotNull().maxOrNull() ?: 0.0).coerceAtLeast(1.0)
    Column(modifier) {
        Canvas(Modifier.fillMaxWidth().height(110.dp)) {
            if (values.isEmpty()) return@Canvas
            val slot = size.width / values.size
            val barW = slot * 0.6f
            values.forEachIndexed { i, v ->
                val h = (size.height * ((v ?: 0.0) / max)).toFloat()
                drawRoundRect(color, Offset(i * slot + (slot - barW) / 2, size.height - h), Size(barW, h),
                    androidx.compose.ui.geometry.CornerRadius(4.dp.toPx()))
            }
        }
        Row(Modifier.fillMaxWidth()) {
            labels.forEach { Muted(it, Modifier.weight(1f).padding(top = 2.dp)) }
        }
    }
}

/** Simple line chart with an optional dashed goal line. */
@Composable
fun LineChart(values: List<Double?>, color: Color, modifier: Modifier = Modifier, goal: Double? = null, minZero: Boolean = true) {
    val present = values.filterNotNull()
    Canvas(modifier.fillMaxWidth().height(110.dp)) {
        if (present.size < 2) return@Canvas
        var lo = if (minZero) 0.0 else present.min()
        var hi = maxOf(present.max(), goal ?: Double.MIN_VALUE)
        if (hi - lo < 1e-6) { hi += 1; lo -= 1 }
        val step = size.width / (values.size - 1).coerceAtLeast(1)
        fun y(v: Double) = (size.height - (v - lo) / (hi - lo) * size.height).toFloat()
        if (goal != null) {
            drawLine(Color.Gray, Offset(0f, y(goal)), Offset(size.width, y(goal)), strokeWidth = 1.dp.toPx(),
                pathEffect = androidx.compose.ui.graphics.PathEffect.dashPathEffect(floatArrayOf(8f, 8f)))
        }
        val path = Path()
        var started = false
        values.forEachIndexed { i, v ->
            if (v == null) return@forEachIndexed
            val p = Offset(i * step, y(v))
            if (!started) { path.moveTo(p.x, p.y); started = true } else path.lineTo(p.x, p.y)
            drawCircle(color, 3.dp.toPx(), p)
        }
        drawPath(path, color, style = Stroke(2.dp.toPx(), cap = StrokeCap.Round))
    }
}

@Composable
fun Dot(color: Color, size: Int = 8) {
    Box(Modifier.size(size.dp).background(color, CircleShape))
}

@Composable
fun Pill(text: String) {
    Text(text, style = MaterialTheme.typography.labelSmall,
        modifier = Modifier.background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(50)).padding(horizontal = 8.dp, vertical = 2.dp))
}
