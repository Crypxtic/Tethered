package com.tethered.app.data

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test
import java.time.LocalDate
import java.util.Locale

class HelpersTest {
    private lateinit var saved: Locale

    @Before fun pinLocale() { saved = Locale.getDefault(); Locale.setDefault(Locale.US) }
    @After fun restoreLocale() = Locale.setDefault(saved)

    @Test fun duration() {
        assertEquals("7h 32m", DateText.duration(452.0))
        assertEquals("45m", DateText.duration(45.4))
        assertEquals("–", DateText.duration(null))
    }

    @Test fun clockFromHours() {
        assertEquals("11:30 PM", DateText.clock(23.5).replace(' ', ' '))
        assertEquals("12:15 AM", DateText.clock(24.25).replace(' ', ' '))   // past midnight wraps
        assertEquals("11:15 PM", DateText.clock("23:15").replace(' ', ' '))
        assertEquals("–", DateText.clock(null as String?))
    }

    @Test fun parsesServerTimestamps() {
        assertNotNull(DateText.instant("2026-12-04T22:10:00+00:00"))
        assertNotNull(DateText.instant("2026-12-04T22:10:00Z"))
        assertNotNull(DateText.instant("2026-12-04 22:10:00-06:00"))   // pandas str()
        assertNull(DateText.instant("not a time"))
        assertEquals(LocalDate.of(2026, 12, 4), DateText.day("2026-12-04"))
    }

    @Test fun baselineFormatting() {
        assertEquals("8h 0m", BaselineMetric.SLEEP.format(480.0))
        assertEquals("55 bpm", BaselineMetric.RESTING_HR.format(54.6))
        assertEquals("–", BaselineMetric.HRV.format(Double.NaN))
        assertEquals("9,000", BaselineMetric.STEPS.format(9000.0))
    }

    @Test fun apiErrorDetail() {
        assertEquals("That invite code isn't valid anymore.", Api.detail("""{"detail":"That invite code isn't valid anymore."}"""))
        assertEquals("Birth date must be in the past.",
            Api.detail("""{"detail":[{"type":"value_error","msg":"Value error, Birth date must be in the past."}]}"""))
        assertNull(Api.detail("<html>Bad gateway</html>"))
    }
}
