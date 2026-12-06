package com.tethered.app.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Groups
import androidx.compose.material.icons.filled.MonitorHeart
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Watch
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import com.tethered.app.AppTab
import com.tethered.app.Phase
import com.tethered.app.data.NotificationsResponse
import kotlinx.coroutines.delay

@Composable
fun Root() {
    val app = LocalApp.current
    when (app.phase) {
        Phase.LAUNCHING -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        Phase.SIGNED_OUT -> SignInScreen()
        Phase.ONBOARDING -> OnboardingScreen()
        Phase.READY -> MainTabs()
    }
}

private data class TabItem(val tab: AppTab, val label: String, val icon: ImageVector)

private val tabs = listOf(
    TabItem(AppTab.TODAY, "Today", Icons.Filled.MonitorHeart),
    TabItem(AppTab.GROUPS, "Groups", Icons.Filled.Groups),
    TabItem(AppTab.BAND, "Band", Icons.Filled.Watch),
    TabItem(AppTab.ACTIVITY, "Activity", Icons.Filled.Notifications),
    TabItem(AppTab.YOU, "You", Icons.Filled.AccountCircle),
)

@Composable
fun MainTabs() {
    val app = LocalApp.current
    val nav = rememberNavController()
    var unread by remember { mutableIntStateOf(0) }

    // Screens ask for a destination through AppModel (notifications, invites, buttons on other tabs).
    LaunchedEffect(app.pendingRoute) {
        val route = app.pendingRoute ?: return@LaunchedEffect
        app.pendingRoute = null
        if (route.startsWith("group/")) {
            nav.selectTab(AppTab.GROUPS)
            nav.navigate(route)
        } else {
            AppTab.entries.firstOrNull { it.route == route }?.let { nav.selectTab(it) } ?: nav.navigate(route)
        }
    }

    // The server has no push yet, so check for new notifications every minute.
    LaunchedEffect(Unit) {
        while (true) {
            runCatching { app.api.get<NotificationsResponse>("/api/notifications", mapOf("limit" to "1")) }
                .onSuccess { unread = it.unread }
            delay(60_000)
        }
    }

    Scaffold(
        bottomBar = {
            NavigationBar {
                tabs.forEach { item ->
                    NavigationBarItem(
                        selected = app.tab == item.tab,
                        onClick = { app.tab = item.tab; nav.selectTab(item.tab) },
                        icon = {
                            if (item.tab == AppTab.ACTIVITY && unread > 0) {
                                BadgedBox(badge = { Badge { Text("$unread") } }) { Icon(item.icon, null) }
                            } else Icon(item.icon, null)
                        },
                        label = { Text(item.label) },
                    )
                }
            }
        },
    ) { padding ->
        NavHost(nav, startDestination = AppTab.TODAY.route, modifier = Modifier.padding(padding)) {
            composable(AppTab.TODAY.route) { DashboardScreen(onAllDays = { nav.navigate("alldays") }) }
            composable("alldays") { AllDaysScreen(onBack = { nav.popBackStack() }) }
            composable(AppTab.GROUPS.route) { GroupsScreen(onOpen = { nav.navigate("group/$it") }) }
            composable("group/{id}", arguments = listOf(navArgument("id") { type = NavType.IntType })) { entry ->
                GroupDetailScreen(groupId = entry.arguments?.getInt("id") ?: 0, onBack = { nav.popBackStack() })
            }
            composable(AppTab.BAND.route) { BandScreen() }
            composable(AppTab.ACTIVITY.route) { ActivityScreen(onUnread = { unread = it }) }
            composable(AppTab.YOU.route) {
                YouScreen(
                    onHealth = { nav.navigate("health") },
                    onAdmin = { nav.navigate("admin") },
                    onMobility = { nav.navigate("mobility") },
                )
            }
            composable("health") { HealthProfileScreen(onBack = { nav.popBackStack() }) }
            composable("admin") { AdminScreen(onBack = { nav.popBackStack() }) }
            composable("mobility") { MobilityScreen(onBack = { nav.popBackStack() }) }
        }
    }

    // Invite links (tethered://join/CODE, https://<server>/join/CODE) or one kept through sign-up.
    app.pendingInvite?.let { code ->
        JoinGroupDialog(initialCode = code, onDismiss = { app.setInvite(null) }, onJoined = { gid ->
            app.setInvite(null)
            app.openGroup(gid)
        })
    }
}

private fun NavHostController.selectTab(tab: AppTab) {
    navigate(tab.route) {
        popUpTo(graph.findStartDestination().id) { saveState = true }
        launchSingleTop = true
        restoreState = true
    }
}
