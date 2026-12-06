package com.tethered.app

import android.content.Context
import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.tethered.app.data.Api
import com.tethered.app.data.ApiException
import com.tethered.app.data.CompleteBody
import com.tethered.app.data.Dashboard
import com.tethered.app.data.LoginBody
import com.tethered.app.data.Me
import com.tethered.app.data.OkResponse
import com.tethered.app.data.PersistentCookieJar
import com.tethered.app.data.SettingsUpdate
import com.tethered.app.data.SignupBody
import com.tethered.app.data.TimezoneBody
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import java.time.ZoneId

enum class Phase { LAUNCHING, SIGNED_OUT, ONBOARDING, READY }

enum class AppTab(val route: String) { TODAY("today"), GROUPS("groups"), BAND("band"), ACTIVITY("activity"), YOU("you") }

/** App-wide state: which server we talk to, who is signed in, and where the app is showing. */
class AppModel(context: Context) {
    private val prefs = context.getSharedPreferences("tethered", Context.MODE_PRIVATE)
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    var serverUrl by mutableStateOf(prefs.getString(KEY_SERVER, null) ?: BuildConfig.DEFAULT_SERVER)
    val api = Api(PersistentCookieJar(context), serverUrl)

    var phase by mutableStateOf(Phase.LAUNCHING)
        private set
    var me by mutableStateOf<Me?>(null)
        private set

    // navigation: screens ask for a route; the nav host performs it
    var tab by mutableStateOf(AppTab.TODAY)
    var pendingRoute by mutableStateOf<String?>(null)
    /** The last dashboard loaded, for the "All days" screen. */
    var lastDashboard by mutableStateOf<Dashboard?>(null)

    /** An invite opened from a link, kept through sign-up and setup (like the website did). */
    var pendingInvite by mutableStateOf(prefs.getString(KEY_INVITE, null))
        private set

    /** Result of a Sensor Bio sign-in that came back through tethered://band/callback. */
    var bandLinkMessage by mutableStateOf<String?>(null)
    var bandLinkError by mutableStateOf<String?>(null)

    fun setInvite(code: String?) {
        pendingInvite = code?.trim()?.ifBlank { null }
        prefs.edit().putString(KEY_INVITE, pendingInvite).apply()
    }

    // ------------------------------------------------------------------ links

    /**
     * tethered://join/CODE, https://<server>/join/CODE (App Link), and
     * tethered://band/callback?code&state (Sensor Bio sign-in hand-back).
     */
    fun handle(uri: Uri) {
        val segments = uri.pathSegments
        when {
            uri.scheme == URL_SCHEME && uri.host == "join" -> segments.firstOrNull()?.let(::setInvite)
            uri.scheme == URL_SCHEME && uri.host == "band" && segments.firstOrNull() == "callback" -> finishSensorBioLink(uri)
            (uri.scheme == "https" || uri.scheme == "http") && segments.size == 2 && segments[0] == "join" -> setInvite(segments[1])
        }
    }

    fun openGroup(id: Int) {
        tab = AppTab.GROUPS
        pendingRoute = "group/$id"
    }

    fun go(tab: AppTab) {
        this.tab = tab
        pendingRoute = tab.route
    }

    /** Notification links are server paths: "/groups/5", "/dashboard", "/history", "/profile". */
    fun open(link: String?) {
        val parts = link?.split("/")?.filter { it.isNotBlank() } ?: return
        when (parts.firstOrNull()) {
            "groups" -> parts.getOrNull(1)?.toIntOrNull()?.let(::openGroup) ?: go(AppTab.GROUPS)
            "dashboard" -> go(AppTab.TODAY)
            "history" -> go(AppTab.ACTIVITY)
            "profile", "setup" -> go(AppTab.YOU)
            "join" -> parts.getOrNull(1)?.let(::setInvite)
        }
    }

    private fun finishSensorBioLink(uri: Uri) {
        val error = uri.getQueryParameter("error")
        val code = uri.getQueryParameter("code")
        val state = uri.getQueryParameter("state")
        bandLinkMessage = null
        bandLinkError = null
        if (error != null) {
            bandLinkError = "Sensor Bio access wasn't approved, so nothing was linked."
            return
        }
        if (code.isNullOrBlank() || state.isNullOrBlank()) {
            bandLinkError = "That link attempt expired. Please try again."
            return
        }
        scope.launch {
            try {
                val updated: Me = api.post<CompleteBody, Me>("/api/band/complete", CompleteBody(code, state))
                apply(updated)
                bandLinkMessage = "Sensor Bio band linked"
            } catch (e: ApiException) {
                bandLinkError = e.message
            }
        }
    }

    // ------------------------------------------------------------------ session

    fun bootstrap() {
        scope.launch {
            try {
                reloadMe()
                sendTimezone()
            } catch (e: ApiException) {
                phase = Phase.SIGNED_OUT
            }
        }
    }

    suspend fun reloadMe() {
        apply(api.get<Me>("/api/me"))
    }

    suspend fun signIn(email: String, password: String) {
        applyServerUrl()
        apply(api.post<LoginBody, Me>("/api/auth/login", LoginBody(email.trim(), password)))
        sendTimezone()
    }

    suspend fun signUp(name: String, email: String, password: String) {
        applyServerUrl()
        apply(api.post<SignupBody, Me>("/api/auth/signup", SignupBody(name.trim(), email.trim(), password)))
        sendTimezone()
    }

    suspend fun finishOnboarding() {
        apply(api.post<Me>("/api/onboarding/complete"))
    }

    suspend fun signOut() {
        runCatching { api.post<OkResponse>("/api/auth/logout") }
        api.clearCookies()
        me = null
        tab = AppTab.TODAY
        pendingRoute = null
        lastDashboard = null
        phase = Phase.SIGNED_OUT
    }

    suspend fun updateReminders(update: SettingsUpdate) {
        apply(api.put<SettingsUpdate, Me>("/api/me/settings", update))
    }

    /** Bedtime and reminders use the person's own evening, so tell the server our time zone. */
    private suspend fun sendTimezone() {
        runCatching { api.post<TimezoneBody, TimezoneBody>("/api/me/timezone", TimezoneBody(ZoneId.systemDefault().id)) }
    }

    private fun apply(me: Me) {
        this.me = me
        phase = if (me.onboarded) Phase.READY else Phase.ONBOARDING
    }

    private fun applyServerUrl() {
        val trimmed = serverUrl.trim().trimEnd('/')
        val url = trimmed.toHttpUrlOrNull()
            ?: throw ApiException(0, "Enter a server address like http://192.168.1.20:8000")
        serverUrl = trimmed
        prefs.edit().putString(KEY_SERVER, trimmed).apply()
        api.setBaseUrl(url)
    }

    companion object {
        const val URL_SCHEME = "tethered"
        private const val KEY_SERVER = "serverUrl"
        private const val KEY_INVITE = "pendingInvite"
    }
}
