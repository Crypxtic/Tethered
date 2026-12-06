package com.tethered.app.data

import android.text.format.DateUtils
import java.text.NumberFormat
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * Parsing and friendly formatting for the server's timestamps (ISO 8601, sometimes with a space
 * instead of "T" when they come from pandas).
 */
object DateText {
    fun instant(s: String?): Instant? {
        if (s.isNullOrBlank()) return null
        val t = if (s.length > 10 && s[10] == ' ') s.substring(0, 10) + "T" + s.substring(11) else s
        return runCatching { OffsetDateTime.parse(t).toInstant() }.getOrNull()
            ?: runCatching { Instant.parse(t) }.getOrNull()
    }

    fun day(s: String?): LocalDate? = s?.take(10)?.let { runCatching { LocalDate.parse(it) }.getOrNull() }

    /** "5 min. ago" (or "in 3 days"), or the raw string if it can't be parsed. */
    fun ago(s: String?, now: Long = System.currentTimeMillis()): String {
        val i = instant(s) ?: return s.orEmpty()
        val ms = i.toEpochMilli()
        if (abs(now - ms) < 60_000) return "just now"
        return DateUtils.getRelativeTimeSpanString(ms, now, DateUtils.MINUTE_IN_MILLIS).toString()
    }

    fun agoMillis(ms: Long?): String = ms?.let { ago(Instant.ofEpochMilli(it).toString()) } ?: "not yet"

    fun time(s: String?): String =
        instant(s)?.atZone(ZoneId.systemDefault())?.toLocalTime()?.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT)).orEmpty()

    fun dateTime(s: String?): String =
        instant(s)?.atZone(ZoneId.systemDefault())?.format(DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT))
            ?: s.orEmpty()

    fun localDay(s: String?): LocalDate? = instant(s)?.atZone(ZoneId.systemDefault())?.toLocalDate()

    fun dayLabel(d: LocalDate, today: LocalDate = LocalDate.now()): String = when (d) {
        today -> "Today"
        today.minusDays(1) -> "Yesterday"
        else -> d.format(DateTimeFormatter.ofLocalizedDate(FormatStyle.FULL))
    }

    fun mediumDate(d: LocalDate): String = d.format(DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM))

    /** 23.5 → "11:30 PM" */
    fun clock(hour: Double): String {
        val h = ((hour % 24) + 24) % 24
        val minutes = (h * 60).roundToInt() % (24 * 60)
        return LocalTime.of(minutes / 60, minutes % 60).format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT))
    }

    /** "23:15" → "11:15 PM" */
    fun clock(hhmm: String?): String {
        if (hhmm == null) return "–"
        val parts = hhmm.split(":").mapNotNull { it.toDoubleOrNull() }
        return if (parts.size == 2) clock(parts[0] + parts[1] / 60) else hhmm
    }

    /** 452 → "7h 32m" */
    fun duration(minutes: Double?): String {
        if (minutes == null || minutes.isNaN()) return "–"
        val total = minutes.roundToInt()
        return if (total >= 60) "${total / 60}h ${total % 60}m" else "${total}m"
    }

    fun nowZoned(): ZonedDateTime = ZonedDateTime.now()
}

object Fmt {
    fun int(v: Double?): String = if (v == null || v.isNaN()) "–" else NumberFormat.getIntegerInstance().format(v.roundToInt())
    fun num(v: Double?, digits: Int = 0): String = when {
        v == null || v.isNaN() -> "–"
        digits == 0 -> int(v)
        else -> String.format("%.${digits}f", v)
    }
}
