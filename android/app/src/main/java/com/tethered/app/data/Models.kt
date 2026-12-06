package com.tethered.app.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.decodeFromJsonElement

// Shapes of the Tethered server's JSON. Property names are converted to/from snake_case by
// TetheredJson; map keys are not. Health numbers are Doubles: the server sends floats from
// pandas and ints from the profile.

// ------------------------------------------------------------------ account

@Serializable
data class Me(
    val id: Int,
    val name: String,
    val email: String? = null,
    val onboarded: Boolean = false,
    val band: BandLink? = null,
    val hasProfile: Boolean = false,
    val sensorbioAvailable: Boolean = false,
    val orgAvailable: Boolean = false,
    val sdkAvailable: Boolean = false,
    val orgRequest: Boolean = false,
    val isAdmin: Boolean = false,
    val settings: ReminderSettings = ReminderSettings(),
) {
    val firstName get() = name.trim().substringBefore(' ').ifBlank { "there" }
}

@Serializable
data class ReminderSettings(
    val bedtimeReminder: Boolean? = null,
    val moveReminder: Boolean? = null,
    val waterReminder: Boolean? = null,
    val tz: String? = null,
)

/** Only the fields that are set are sent (explicitNulls = false). */
@Serializable
data class SettingsUpdate(
    val bedtimeReminder: Boolean? = null,
    val moveReminder: Boolean? = null,
    val waterReminder: Boolean? = null,
)

@Serializable data class SignupBody(val name: String, val email: String, val password: String)
@Serializable data class LoginBody(val email: String, val password: String)
@Serializable data class TimezoneBody(val tz: String)
@Serializable data class OkResponse(val ok: Boolean? = null)

// ------------------------------------------------------------------ band

@Serializable
data class BandLink(
    val provider: String,                 // demo | sensorbio
    val authMode: String? = null,         // oauth | org
    val externalId: String? = null,
    val linkedAt: String? = null,
    val lastSyncedAt: String? = null,
    val status: String? = null,           // ok | needs_relink
) {
    val needsRelink get() = status == "needs_relink"
    val title get() = when {
        provider != "sensorbio" -> "Demo band linked"
        authMode == "org" -> "Sensor Bio band linked through your organization"
        else -> "Sensor Bio band linked"
    }
}

@Serializable data class BandLinkResponse(val link: BandLink? = null)
@Serializable data class ConnectBody(val app: Boolean)
@Serializable data class ConnectResponse(val url: String, val callbackScheme: String? = null)
@Serializable data class CompleteBody(val code: String, val state: String)

/** `POST /api/band/sdk-token`: single-use credentials for registerUser. The SDK key never leaves the server. */
@Serializable
data class SdkToken(
    val organizationId: String,
    val sdkToken: String,
    val userId: String,
    val expiresAt: String? = null,
    val expiresInSeconds: Int? = null,
)

// ------------------------------------------------------------------ dashboard

@Serializable
data class Dashboard(
    val linked: Boolean,
    val source: String? = null,
    val status: String? = null,
    val asOf: String? = null,
    val note: String? = null,
    val goals: Goals? = null,
    val scores: Scores? = null,
    val today: Today? = null,
    val sleep: SleepNight? = null,
    val vitals: Vitals? = null,
    val device: DeviceInfo? = null,
    val days: List<DayRecord> = emptyList(),
    val historyDays: Int? = null,
    val overall: Overall? = null,
    val signals: List<Signal> = emptyList(),
    val baseline: Map<String, BaselineEntry?> = emptyMap(),
) {
    @Serializable data class Goals(val steps: Double? = null, val sleepMin: Double? = null)
    @Serializable data class Scores(val sleep: Double? = null, val recovery: Double? = null, val activity: Double? = null)
    @Serializable data class Today(val steps: Double? = null)
}

@Serializable
data class SleepNight(
    val date: String? = null,
    val score: Double? = null,
    val start: String? = null,
    val end: String? = null,
    val asleepMin: Double? = null,
    val deepMin: Double? = null,
    val lightMin: Double? = null,
    val remMin: Double? = null,
    val awakeMin: Double? = null,
    val efficiency: Double? = null,
)

@Serializable
data class Vitals(
    val restingHr: Double? = null,
    val hrv: Double? = null,
    val spo2: Double? = null,
    val respRate: Double? = null,
    val heartRate: Double? = null,
    val heartRateAt: String? = null,
)

@Serializable data class DeviceInfo(val type: String? = null, val battery: Double? = null, val lastUpload: String? = null)

@Serializable
data class DayRecord(
    val date: String,
    val steps: Double? = null,
    val sleepMin: Double? = null,
    val restingHr: Double? = null,
    val restingHrv: Double? = null,
    val sleepScore: Double? = null,
    val recoveryScore: Double? = null,
    val activityScore: Double? = null,
    val bedHour: Double? = null,
)

@Serializable data class Overall(val state: String, val text: String)

@Serializable
data class Signal(
    val kind: String? = null,
    val category: String,
    val severity: Int? = null,
    val text: String,
    val day: String? = null,
)

/** A person's "usual" for one metric (keys like "sleep_min", "resting_hr"). */
@Serializable
data class BaselineEntry(
    val value: Double? = null,
    val spread: Double? = null,
    val days: Int? = null,
    val source: String? = null,           // personal | blended | profile | learning
    val why: String? = null,
) {
    val sourceLabel get() = when (source) {
        "personal" -> "Yours"
        "blended" -> "Learning"
        "profile" -> "Expected"
        "learning" -> "Not yet"
        else -> "–"
    }
}

enum class BaselineMetric(val key: String, val label: String) {
    SLEEP("sleep_min", "Sleep"),
    RESTING_HR("resting_hr", "Resting heart rate"),
    HRV("resting_hrv", "HRV"),
    STEPS("steps", "Steps"),
    BEDTIME("bed_hour", "Bedtime");

    fun format(v: Double?): String = when {
        v == null || v.isNaN() -> "–"
        this == SLEEP -> DateText.duration(v)
        this == RESTING_HR -> "${Math.round(v)} bpm"
        this == HRV -> "${Math.round(v)} ms"
        this == STEPS -> Fmt.int(v)
        else -> DateText.clock(v)
    }
}

// ------------------------------------------------------------------ right now

@Serializable
data class NowResponse(
    val presence: Presence? = null,
    val bedtime: NowBedtime? = null,
    val movement: Movement? = null,
    val reminders: ReminderSettings? = null,
)

@Serializable
data class Presence(
    val status: String,                   // active | around | asleep | offline | unknown
    val label: String,
    val emoji: String? = null,
    val detail: String? = null,
    val inferred: Boolean? = null,
)

@Serializable
data class NowBedtime(
    val usualTime: String? = null,
    val source: String? = null,
    val inWindow: Boolean? = null,
    val minutesFromBedtime: Int? = null,
)

/** Private sitting detection (never shared with groups). */
@Serializable
data class Movement(
    val stepsToday: Double? = null,
    val lastSync: String? = null,
    val stillSince: String? = null,
    val stillMin: Int? = null,
    val sitting: Boolean? = null,
    val syncAgeMin: Int? = null,
)

// ------------------------------------------------------------------ groups

@Serializable
data class GroupSummary(
    val id: Int,
    val name: String,
    val kind: String,                     // peer | care
    val focusUser: Int? = null,
    val role: String,
    val memberCount: Int = 0,
    val unread: Int = 0,
    val members: List<MemberRef> = emptyList(),
    val attention: List<String> = emptyList(),
) {
    @Serializable data class MemberRef(val id: Int, val name: String)
}

@Serializable
data class GroupDetail(val group: Info, val me: MyRole, val members: List<MemberCard>) {
    @Serializable data class Info(val id: Int, val name: String, val kind: String, val createdAt: String? = null)
    @Serializable data class MyRole(val role: String, val canInvite: Boolean)
}

@Serializable
data class MemberCard(
    val userId: Int,
    val name: String,
    val role: String,
    val isSelf: Boolean,
    val hasBand: Boolean,
    val tracked: Boolean,
    val paused: Boolean? = null,
    val presence: Presence? = null,
    val bedtime: SharedBedtime? = null,
    val overall: Overall? = null,
    val signals: List<SharedSignal> = emptyList(),
    val lastSynced: String? = null,
    val stale: Boolean? = null,
    val lastNudgeAt: String? = null,
    val nudgeIdeas: List<String> = emptyList(),
    val bedtimeNudge: BedtimeNudge? = null,
)

@Serializable data class SharedBedtime(val usualTime: String, val inWindow: Boolean? = null, val past: Boolean? = null)
@Serializable data class SharedSignal(val category: String, val text: String, val severity: Int? = null, val day: String? = null)

@Serializable
data class BedtimeNudge(
    val available: Boolean,
    val reason: String? = null,
    val usualTime: String? = null,
    val sentAt: String? = null,
    val ideas: List<String> = emptyList(),
)

@Serializable data class NewGroupBody(val name: String, val kind: String)
@Serializable data class CreatedId(val id: Int)

@Serializable
data class GroupMessage(
    val id: Int,
    val kind: String,                     // text | nudge | system
    val at: String,
    val fromUser: Int? = null,
    val fromName: String? = null,
    val toUser: Int? = null,
    val toName: String? = null,
    val body: String? = null,
    val nudgeType: String? = null,
)

@Serializable data class MessageBody(val body: String)
@Serializable data class NudgeBody(val toUser: Int, val body: String, val kind: String)

@Serializable
data class Sharing(
    val levels: Map<String, String> = emptyMap(),
    val tracked: Boolean? = null,
    val pausedUntil: String? = null,
)

@Serializable data class SharingUpdate(val levels: Map<String, String>)
@Serializable data class PauseBody(val hours: Double)
@Serializable data class PauseResponse(val pausedUntil: String? = null)

@Serializable
data class Invite(
    val code: String,
    val url: String,
    val appUrl: String? = null,
    val expiresAt: String,
    val uses: Int? = null,
    val maxUses: Int? = null,
)

@Serializable
data class InvitePreview(val code: String, val group: Group, val invitedBy: String, val alreadyMember: Boolean) {
    @Serializable data class Group(val id: Int, val name: String, val kind: String, val memberCount: Int)
}

@Serializable data class AcceptedInvite(val groupId: Int, val alreadyMember: Boolean)

// ------------------------------------------------------------------ history & notifications

@Serializable
data class ActivityItem(
    val id: String,
    val at: String,
    val kind: String,
    val summary: String,
    val group: String? = null,
    val groupId: Int? = null,
    val actor: String? = null,
    val detail: JsonElement? = null,
) {
    /** Only status changes carry what the app shows ("Why"); other kinds' detail varies. */
    val statusDetail: StatusDetail?
        get() {
            val d = detail
            return if (kind != "status" || d !is JsonObject) null
            else runCatching { TetheredJson.decodeFromJsonElement<StatusDetail>(d) }.getOrNull()
        }
}

@Serializable
data class StatusDetail(
    val state: String? = null,
    val previous: String? = null,
    val day: String? = null,
    val notes: List<String> = emptyList(),
    val baseline: Map<String, BaselineEntry?> = emptyMap(),
)

@Serializable data class NotificationsResponse(val unread: Int, val items: List<AppNotification> = emptyList())

@Serializable
data class AppNotification(
    val id: Int,
    val kind: String,
    val title: String,
    val body: String? = null,
    val link: String? = null,
    val createdAt: String,
    val readAt: String? = null,
)

@Serializable data class ReadBody(val ids: List<Int>? = null)

// ------------------------------------------------------------------ health profile (stored metric)

@Serializable
data class HealthProfile(
    val birthDate: String? = null,        // yyyy-MM-dd
    val sex: String? = null,              // female | male | intersex | prefer_not
    val heightCm: Double? = null,
    val weightKg: Double? = null,
    val units: String = "metric",         // metric | imperial (display only)
    val conditions: List<String> = emptyList(),
    val medications: List<String> = emptyList(),
    val allergies: List<String> = emptyList(),
    val emergencyName: String? = null,
    val emergencyPhone: String? = null,
    val goalSteps: Int? = null,
    val goalSleepMin: Int? = null,
)

/** PUT /api/profile body: every field is sent, nulls included, so clearing a field clears it. */
@Serializable
data class HealthProfileUpdate(
    val birthDate: String?,
    val sex: String?,
    val heightCm: Double?,
    val weightKg: Double?,
    val units: String,
    val conditions: List<String>,
    val medications: List<String>,
    val allergies: List<String>,
    val emergencyName: String?,
    val emergencyPhone: String?,
    val goalSteps: Int?,
    val goalSleepMin: Int?,
)

// ------------------------------------------------------------------ admin (organization band linking)

@Serializable data class OrgUsers(val users: List<OrgUser> = emptyList())

@Serializable
data class OrgUser(
    val id: JsonElement,                  // Sensor Bio member ids may be strings or numbers
    val email: String? = null,
    val name: String? = null,
    val linkedTo: LinkedTo? = null,
) {
    val idString: String get() = (id as? kotlinx.serialization.json.JsonPrimitive)?.content ?: id.toString()
    @Serializable data class LinkedTo(val userId: Int, val name: String)
}

@Serializable
data class LinkRequests(val requests: List<Request> = emptyList(), val linked: List<Linked> = emptyList()) {
    @Serializable data class Request(val userId: Int, val email: String? = null, val requestedAt: String, val name: String)
    @Serializable
    data class Linked(
        val userId: Int,
        val name: String,
        val email: String? = null,
        val externalId: String? = null,
        val linkedAt: String? = null,
        val status: String? = null,
    )
}

@Serializable data class AdminLinkBody(val userId: Int, val externalId: String)

// ------------------------------------------------------------------ shoulder mobility check

@Serializable
data class MobilityProtocolStep(
    val movement: String,
    val title: String,
    val setup: String,
    @SerialName("do") val instruction: String,
    val hold: String,
    val pose: String,
)

@Serializable
data class MobilityTiming(
    val setupS: Double,
    val moveS: Double,
    val holdS: Double,                    // seconds held still at the far end before the buzz
    val returnS: Double,
    val maxMoveS: Double = 20.0,          // give up waiting for the hold after this
    val zeroS: Double = 3.0,              // seconds held still in the start pose to zero
)

/** The one exercise: where to start, and what to do while zeroing. */
@Serializable data class MobilityPose(val title: String, val start: String, val zero: String)

@Serializable
data class MobilitySession(
    val id: Int,
    val createdAt: String,
    val side: String,
    val source: String,
    val status: String,                   // new | zeroed | done | failed
    val completedAt: String? = null,
    val results: List<MobilityResult>? = null,
    val summary: MobilitySummary? = null,
    @SerialName("protocol") val steps: List<MobilityProtocolStep>? = null,   // only on POST /sessions
    val timing: MobilityTiming? = null,
    val exercise: MobilityPose? = null,
)

@Serializable
data class MobilityResult(
    val movement: String,
    val label: String,
    val angle: Double? = null,
    val status: String? = null,           // normal | slightly_under | under
    val percentOfTypical: Double? = null,
    val error: String? = null,
    val normal: Normal? = null,
) {
    @Serializable data class Normal(val typical: Double, val lower: Double)
}

@Serializable data class MobilitySummary(val status: String, val text: String)
@Serializable data class MobilityStart(val side: String, val source: String)

/** Accelerometer readings: t in ms; x/y/z in m/s² with gravity (the server accepts any unit). */
@Serializable
data class MotionReadings(val t: List<Double>, val x: List<Double>, val y: List<Double>, val z: List<Double>)

@Serializable data class MobilityStep(val movement: String, val start: Double, val end: Double)
@Serializable data class MobilityExercise(val readings: MotionReadings, val steps: List<MobilityStep>)

// ------------------------------------------------------------------ buzzes for the band (/api/band/commands)

/** How the band's motor should buzz: the SDK's hapticMotor only takes whole seconds. */
@Serializable data class BandBuzz(val pulse: Boolean = false, val seconds: Int = 1)

@Serializable
data class BandCommand(
    val id: Int,
    val kind: String,
    val pattern: String,                  // zeroed | hold_done | complete
    val vibrateMs: List<Long> = emptyList(),
    val band: BandBuzz = BandBuzz(),
)

@Serializable data class BandCommands(val commands: List<BandCommand>, val pollMs: Long = 5000)
