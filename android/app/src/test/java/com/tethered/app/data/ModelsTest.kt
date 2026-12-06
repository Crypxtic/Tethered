package com.tethered.app.data

import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The fixtures are real responses from the Tethered server (see README, "Refreshing the test
 * fixtures"), so these tests fail if the app's models drift from the API.
 */
class ModelsTest {
    private fun fixture(name: String): String =
        requireNotNull(javaClass.classLoader?.getResource("fixtures/$name.json")) { "missing fixture $name" }.readText()

    private inline fun <reified T> decode(name: String): T = TetheredJson.decodeFromString(fixture(name))

    @Test fun me() {
        val me = decode<Me>("me")
        assertEquals("Ada", me.firstName)
        assertEquals("demo", me.band?.provider)
        assertFalse(me.band!!.needsRelink)
        assertNotNull(me.settings.tz)
    }

    @Test fun dashboard() {
        val d = decode<Dashboard>("dashboard")
        assertTrue(d.linked)
        assertTrue(d.days.isNotEmpty())
        assertNotNull(d.overall)
        // baseline keys stay snake_case (map keys aren't renamed)
        assertTrue(BaselineMetric.entries.all { d.baseline.containsKey(it.key) })
    }

    @Test fun rightNow() {
        val n = decode<NowResponse>("now")
        assertNotNull(n.presence)
    }

    @Test fun groups() {
        val groups = decode<List<GroupSummary>>("groups")
        assertEquals("Family", groups.single().name)
        val detail = decode<GroupDetail>("group_detail")
        assertEquals(2, detail.members.size)
        assertTrue(detail.me.canInvite)
        assertTrue(detail.members.any { it.isSelf })
    }

    @Test fun chatHidesOthersNudges() {
        val messages = decode<List<GroupMessage>>("messages")
        assertTrue(messages.any { it.kind == "text" && it.body == "hi" })
        val nudge = messages.first { it.kind == "nudge" }
        assertEquals("general", nudge.nudgeType)
    }

    @Test fun invites() {
        val invite = decode<Invite>("invite")
        assertTrue(invite.url.endsWith("/join/${invite.code}"))
        assertEquals("tethered://join/${invite.code}", invite.appUrl)
        assertEquals(0, invite.uses)
        val preview = decode<InvitePreview>("invite_preview")
        assertEquals("Family", preview.group.name)
        assertFalse(preview.alreadyMember)
        assertFalse(decode<AcceptedInvite>("invite_accept").alreadyMember)
        assertEquals(1, decode<List<Invite>>("invites").size)
    }

    @Test fun sharingAndPause() {
        val s = decode<Sharing>("sharing")
        assertEquals("trend", s.levels["sleep"])
        assertNull(s.pausedUntil)
        val paused = decode<Sharing>("sharing_paused")
        assertNotNull(DateText.instant(paused.pausedUntil))      // pandas format: "2026-12-06 23:27:00-06:00"
        assertNotNull(decode<PauseResponse>("pause").pausedUntil)
    }

    @Test fun activityAndNotifications() {
        val items = decode<List<ActivityItem>>("activity")
        val status = items.first { it.kind == "status" }
        assertNotNull(status.statusDetail)
        assertNull(items.first { it.kind == "nudge_sent" }.statusDetail)
        val n = decode<NotificationsResponse>("notifications")
        assertTrue(n.unread > 0)
        assertEquals(n.unread, n.items.count { it.readAt == null })
    }

    @Test fun profile() {
        val empty = decode<HealthProfile>("profile_empty")
        assertEquals("metric", empty.units)
        assertTrue(empty.conditions.isEmpty())
        val p = decode<HealthProfile>("profile")
        assertEquals("imperial", p.units)
        assertEquals(listOf("asthma"), p.conditions)
        assertEquals(480, p.goalSleepMin)
    }

    @Test fun profileUpdateOmitsNulls() {
        val body = HealthProfileUpdate(null, "female", null, null, "metric", emptyList(), emptyList(), emptyList(), null, null, 9000, null)
        val json = TetheredJson.parseToJsonElement(TetheredJson.encodeToString(body)).jsonObject
        assertEquals(setOf("sex", "units", "conditions", "medications", "allergies", "goal_steps"), json.keys)
    }

    @Test fun mobility() {
        val start = decode<MobilitySession>("mobility_start")
        assertEquals(listOf("internal_rotation", "external_rotation"), start.steps?.map { it.movement })
        assertEquals(3.0, start.timing!!.setupS, 0.0)
        assertEquals(20.0, start.timing!!.maxMoveS, 0.0)
        assertEquals(3.0, start.timing!!.zeroS, 0.0)
        assertTrue(start.exercise!!.zero.isNotBlank())
        assertTrue(start.steps!!.all { it.instruction.isNotBlank() })   // "do" in the JSON
        val done = decode<MobilitySession>("mobility_done")
        assertEquals("done", done.status)
        assertNotNull(done.summary)
        assertTrue(done.results!!.any { it.movement == "external_rotation" && it.angle != null })
        assertEquals(1, decode<List<MobilitySession>>("mobility_history").size)
    }

    @Test fun bandCommands() {
        val got = decode<BandCommands>("band_commands")
        assertEquals(1000L, got.pollMs)                                   // a check is running: poll every second
        assertEquals(listOf("hold_done"), got.commands.map { it.pattern })
        assertEquals(BandBuzz(pulse = false, seconds = 1), got.commands[0].band)
    }

    @Test fun requestBodiesAreSnakeCase() {
        val nudge = TetheredJson.encodeToString(NudgeBody(toUser = 2, body = "hey", kind = "bedtime"))
        assertEquals("""{"to_user":2,"body":"hey","kind":"bedtime"}""", nudge)
        assertEquals("{}", TetheredJson.encodeToString(ReadBody()))                 // null = mark all read
        assertEquals("""{"move_reminder":true}""", TetheredJson.encodeToString(SettingsUpdate(moveReminder = true)))
        val steps = TetheredJson.encodeToString(MobilityStep("flexion", 0.0, 1500.0))
        assertEquals("""{"movement":"flexion","start":0.0,"end":1500.0}""", steps)
    }

    @Test fun orgUserIdsMayBeNumbersOrStrings() {
        val users = TetheredJson.decodeFromString<OrgUsers>(
            """{"users":[{"id":42,"email":"a@x.com"},{"id":"abc","linked_to":{"user_id":3,"name":"Cy"}}],"pagination":{}}""")
        assertEquals(listOf("42", "abc"), users.users.map { it.idString })
        assertEquals("Cy", users.users[1].linkedTo?.name)
    }
}
