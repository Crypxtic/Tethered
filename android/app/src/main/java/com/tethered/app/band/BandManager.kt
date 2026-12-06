package com.tethered.app.band

import android.content.Context
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.util.Log
import androidx.compose.runtime.snapshotFlow
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.ProcessLifecycleOwner
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.sensorbio.sensorbiosdk.datatypes.SB_DiscoveredDevice
import com.sensorbio.sensorbiosdk.datatypes.SB_Environment
import com.sensorbio.sensorbiosdk.datatypes.SB_LogLevel
import com.sensorbio.sensorbiosdk.datatypes.SB_PairingFailure
import com.sensorbio.sensorbiosdk.datatypes.SB_PairingState
import com.sensorbio.sensorbiosdk.datatypes.SB_RegisterUserOutcome
import com.sensorbio.sensorbiosdk.datatypes.SB_SDKCredentials
import com.sensorbio.sensorbiosdk.SensorBioSDK
import com.tethered.app.AppModel
import com.tethered.app.BuildConfig
import com.tethered.app.Phase
import com.tethered.app.data.ApiException
import com.tethered.app.data.BandBuzz
import com.tethered.app.data.BandCommands
import com.tethered.app.data.SdkToken
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** What the pairing screen shows, mapped from the SDK's SB_PairingState. */
sealed interface PairingUi {
    data class Scanning(val devices: List<BandChoice>) : PairingUi
    data class Connecting(val device: BandChoice) : PairingUi
    data class AwaitingConfirmation(val device: BandChoice) : PairingUi
    data object Paired : PairingUi
    data class Failed(val message: String) : PairingUi
}

/** A band found while scanning. The docs only document `macAddress`, which is also the id selectDevice takes. */
data class BandChoice(val id: String) {
    val label get() = "Sensor Bio band · ${id.takeLast(5)}"
}

data class HrSample(val atMillis: Long, val bpm: Int)

/**
 * The app's one bridge to the Sensor Bio Android SDK (v4.3.1): sign-in, Bluetooth pairing,
 * device state, sync progress and the live heart-rate stream. SensorBioSDK is a singleton object
 * whose state is StateFlows; this class mirrors what the UI needs into Compose state.
 */
class BandManager(private val app: AppModel, context: Context) {
    private val vibrator: Vibrator? = (context.getSystemService(VibratorManager::class.java))?.defaultVibrator

    // account
    var isSignedIn by mutableStateOf(false); private set
    var isRegistering by mutableStateOf(false); private set

    // device
    var connected by mutableStateOf(false); private set
    var hasDevice by mutableStateOf(false); private set
    var bluetoothAvailable by mutableStateOf(true); private set
    var batteryLevel by mutableStateOf<Int?>(null); private set
    var charging by mutableStateOf(false); private set
    var worn by mutableStateOf<Boolean?>(null); private set

    // pairing
    var pairing by mutableStateOf<PairingUi?>(null); private set

    // sync
    var syncing by mutableStateOf(false); private set
    var percentSynced by mutableStateOf(100); private set
    var lastSyncMillis by mutableStateOf<Long?>(null); private set

    // live
    var liveHr by mutableStateOf<Int?>(null); private set
    var liveHrv by mutableStateOf<Int?>(null); private set
    val hrSamples = mutableStateListOf<HrSample>()

    var lastError by mutableStateOf<String?>(null)

    init {
        val scope = app.scope
        fun <T> Flow<T>.into(set: (T) -> Unit) = onEach { set(it) }.launchIn(scope)

        SensorBioSDK.session.into { isSignedIn = it != null }
        SensorBioSDK.connected.into { connected = it }
        SensorBioSDK.haveDevice.into { hasDevice = it }
        SensorBioSDK.bluetoothAvailable.into { bluetoothAvailable = it }
        SensorBioSDK.batteryLevel.into { batteryLevel = it }
        SensorBioSDK.charging.into { charging = it }
        SensorBioSDK.worn.into { worn = it }
        SensorBioSDK.deviceSyncing.into { syncing = it }
        SensorBioSDK.percentSynced.into { percentSynced = it }
        SensorBioSDK.lastSyncd.into { lastSyncMillis = it }
        SensorBioSDK.pairingState.into { pairing = it?.toUi() }

        // Live streams only emit while the band is connected and streaming.
        SensorBioSDK.hr.into { record(SdkFields.bpm(it)) }
        SensorBioSDK.hrv.into { liveHrv = SdkFields.hrvMs(it) }

        // Docs: the SDK never signs out on its own; on these, sign out and clear its prefs.
        SensorBioSDK.reauthenticationRequired.into { scope.launch { signOut(); lastError = "Your Sensor Bio sign-in ended. Connect again." } }
        SensorBioSDK.subscriptionLost.into { scope.launch { signOut(); lastError = "Your Sensor Bio subscription ended." } }

        // Pass the website's buzzes on to the band while the app is open, signed in and connected.
        val foreground = ProcessLifecycleOwner.get().lifecycle.currentStateFlow.map { it.isAtLeast(Lifecycle.State.STARTED) }
        scope.launch {
            combine(snapshotFlow { app.phase == Phase.READY }, SensorBioSDK.connected, foreground) { ready, linked, open -> ready && linked && open }
                .distinctUntilChanged()
                .collectLatest { on -> if (on) relayBuzzes() }
        }
    }

    // ------------------------------------------------------------------ buzzes

    /**
     * A mobility-check cue: buzzes the band if it's connected, and the phone too (it's in the
     * person's hand during the app's own check). [pattern] is zeroed | hold_done | complete.
     */
    fun buzz(pattern: String) {
        val cue = Buzz.of(pattern)
        vibratePhone(cue.phoneMs)
        app.scope.launch { buzzBand(cue.band) }
    }

    /** Runs the band's motor. False if no band is connected or the command failed. */
    suspend fun buzzBand(buzz: BandBuzz): Boolean {
        if (!connected) return false
        return try {
            SdkFields.haptic(pulse = buzz.pulse, seconds = buzz.seconds)
            true
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w("Tethered", "Band buzz failed: ${e.message}")
            false
        }
    }

    private fun vibratePhone(ms: List<Long>) {
        val v = vibrator ?: return
        if (ms.isEmpty() || !v.hasVibrator()) return
        v.vibrate(VibrationEffect.createWaveform((listOf(0L) + ms).toLongArray(), -1))
    }

    /**
     * The website's mobility check can't reach the band, so it queues buzzes on our server; this
     * collects them and runs the band's motor. The server says how soon to ask again: every second
     * while a check is running, every few seconds otherwise.
     */
    private suspend fun relayBuzzes() {
        while (true) {
            var wait = IDLE_POLL_MS
            try {
                val got = app.api.get<BandCommands>("/api/band/commands")
                for ((i, c) in got.commands.withIndex()) {
                    if (i > 0) delay(c.band.seconds * 1000L + 300)      // let the last one finish
                    buzzBand(c.band)
                }
                wait = got.pollMs.coerceIn(500, 30_000)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // offline or signed out for a moment: try again later
            }
            delay(wait)
        }
    }

    // ------------------------------------------------------------------ sign-in

    /**
     * Signs this phone in to Sensor Bio as the current Tethered account. Our server mints a
     * single-use SDK token (the SDK key stays server-side) and picks the user id, so the app can't
     * register as anyone else. A fresh token is minted for every attempt, as the docs require.
     */
    fun signIn(email: String?) {
        if (isRegistering) return
        isRegistering = true
        lastError = null
        app.scope.launch {
            try {
                val minted = app.api.post<SdkToken>("/api/band/sdk-token")
                SensorBioSDK.sdkCredentials = SB_SDKCredentials(organizationId = minted.organizationId, sdkToken = minted.sdkToken)
                val outcome = withContext(Dispatchers.IO) { SensorBioSDK.registerUser(userId = minted.userId, email = email) }
                if (outcome is SB_RegisterUserOutcome.Success) {
                    isSignedIn = true
                } else {
                    lastError = "Sensor Bio sign-in failed (${outcome::class.simpleName ?: outcome})."
                }
            } catch (e: ApiException) {
                lastError = e.message
            } catch (e: Exception) {
                lastError = e.message ?: "Sensor Bio sign-in failed."
            } finally {
                isRegistering = false
            }
        }
    }

    /** Unlinks the band, disconnects Bluetooth and wipes the SDK's local data. */
    suspend fun signOut() {
        try {
            withContext(Dispatchers.IO) {
                SensorBioSDK.signOut()
                SensorBioSDK.clearPrefsOnLogout()
            }
        } catch (e: Exception) {
            lastError = e.message
        }
        isSignedIn = false
        hrSamples.clear()
        liveHr = null
        liveHrv = null
    }

    // ------------------------------------------------------------------ pairing (one SDK-owned transaction)

    fun startPairing() {
        lastError = null
        SensorBioSDK.beginPairing()
    }

    fun choose(device: BandChoice) = SensorBioSDK.selectDevice(device.id)

    /** Cancels an open transaction, or dismisses a terminal Paired / Failed state. */
    fun finishPairing() = SensorBioSDK.endPairing()

    /** Docs: close the transaction before retrying, or collectors won't see the repeated state. */
    fun retryPairing() {
        SensorBioSDK.endPairing()
        SensorBioSDK.beginPairing()
    }

    // ------------------------------------------------------------------ device

    /** Blinks the band's LED so the person can tell which one is theirs. */
    fun findMyBand() {
        app.scope.launch {
            try { SdkFields.blinkGreen(seconds = 5) } catch (e: Exception) { lastError = e.message }
        }
    }

    fun reconnect() {
        SdkFields.pairedMac()?.let { SensorBioSDK.connect(it) }
    }

    fun syncNow() {
        app.scope.launch {
            try { withContext(Dispatchers.IO) { SensorBioSDK.syncDeviceData(force = true) } } catch (e: Exception) { lastError = e.message }
        }
    }

    private fun record(bpm: Int?) {
        if (bpm == null || bpm <= 0) return
        liveHr = bpm
        hrSamples += HrSample(System.currentTimeMillis(), bpm)
        while (hrSamples.size > MAX_SAMPLES) hrSamples.removeAt(0)
    }

    private fun SB_PairingState.toUi(): PairingUi = when (this) {
        is SB_PairingState.Scanning -> PairingUi.Scanning(devices.map { it.choice() })
        is SB_PairingState.Connecting -> PairingUi.Connecting(device.choice())
        is SB_PairingState.AwaitingConfirmation -> PairingUi.AwaitingConfirmation(device.choice())
        is SB_PairingState.Paired -> PairingUi.Paired
        is SB_PairingState.Failed -> PairingUi.Failed(describe(reason))
        else -> PairingUi.Failed("Pairing didn't work. Try again.")
    }

    private fun SB_DiscoveredDevice.choice() = BandChoice(macAddress)

    companion object {
        private const val MAX_SAMPLES = 120
        private const val IDLE_POLL_MS = 5_000L

        /** Docs: once, at the top of Application.onCreate; the environment is chosen before initialize. */
        fun initializeSdk(context: Context) {
            if (BuildConfig.SENSORBIO_STAGING) SensorBioSDK.environment = SB_Environment.DEVELOPMENT
            SensorBioSDK.initialize(context)
            if (BuildConfig.DEBUG) {
                SensorBioSDK.logHandler = { level: SB_LogLevel, message: String?, _: Array<out Any?> ->
                    Log.println(if (level == SB_LogLevel.E) Log.ERROR else Log.DEBUG, "SensorBio", message.orEmpty())
                }
            }
        }

        fun describe(failure: SB_PairingFailure): String = when (failure) {
            SB_PairingFailure.BluetoothOff -> "Bluetooth is off. Turn it on in Quick Settings, then try again."
            SB_PairingFailure.ScanTimeout -> "No band found nearby. Make sure it's charged and close to your phone."
            SB_PairingFailure.ConnectTimeout -> "Couldn't connect to the band. Try again."
            SB_PairingFailure.ConnectionLost -> "The connection dropped. Keep the band close and try again."
            SB_PairingFailure.NotConfirmed -> "The band's button wasn't pressed in time."
            SB_PairingFailure.DeviceUnavailable -> "That band isn't available. It may be paired to another phone."
            else -> "Pairing didn't work. Try again."
        }
    }
}

/**
 * SDK details the 4.3.1 docs don't spell out (sample field names, LED parameter types, the paired
 * device's fields). They're kept here so that if the compiler disagrees on first build, this is the
 * only place to change.
 */
internal object SdkFields {
    fun bpm(sample: com.sensorbio.sensorbiosdk.datatypes.SB_HeartRateSample): Int? = sample.bpm
    fun hrvMs(sample: com.sensorbio.sensorbiosdk.datatypes.SB_HrvSample): Int? = sample.rmssdMs
    suspend fun blinkGreen(seconds: Int) = SensorBioSDK.userLED(red = false, green = true, blue = false, blink = true, seconds = seconds)
    fun pairedMac(): String? = SensorBioSDK.pairedDevice.value?.macAddress

    /**
     * hapticMotor(pulse, intensity, seconds). The 4.3.1 docs don't give the intensity range; it's
     * sent to the band as one byte. Turn BUZZ_INTENSITY down if the buzz is too strong.
     */
    suspend fun haptic(pulse: Boolean, seconds: Int) =
        SensorBioSDK.hapticMotor(pulse = pulse, intensity = BUZZ_INTENSITY, seconds = seconds.coerceIn(1, 10))
    private const val BUZZ_INTENSITY = 100
}

/** The mobility check's cues, the same as the website's (server: app/band_haptics.py). */
internal data class Buzz(val phoneMs: List<Long>, val band: BandBuzz) {
    companion object {
        fun of(pattern: String) = when (pattern) {
            "zeroed" -> Buzz(listOf(150), BandBuzz(pulse = false, seconds = 1))
            "hold_done" -> Buzz(listOf(300), BandBuzz(pulse = false, seconds = 1))
            else -> Buzz(listOf(400, 150, 400, 150, 400), BandBuzz(pulse = true, seconds = 2))   // complete
        }
    }
}
