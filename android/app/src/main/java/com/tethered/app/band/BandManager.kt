package com.tethered.app.band

import android.content.Context
import android.util.Log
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
import com.tethered.app.data.ApiException
import com.tethered.app.data.SdkToken
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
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
class BandManager(private val app: AppModel) {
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
}
