package com.tethered.app.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.PrimaryTabRow
import androidx.compose.material3.Tab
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
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.tethered.app.data.ActivityItem
import com.tethered.app.data.ApiException
import com.tethered.app.data.AppNotification
import com.tethered.app.data.BaselineMetric
import com.tethered.app.data.DateText
import com.tethered.app.data.NotificationsResponse
import com.tethered.app.data.OkResponse
import com.tethered.app.data.ReadBody
import kotlinx.coroutines.launch
import java.time.LocalDate

/** Notifications (what needs you) and the full history of what happened, grouped by day. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ActivityScreen(onUnread: (Int) -> Unit) {
    var tab by rememberSaveable { mutableStateOf(0) }
    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Activity") })
        PrimaryTabRow(selectedTabIndex = tab) {
            Tab(tab == 0, { tab = 0 }, text = { Text("Notifications") })
            Tab(tab == 1, { tab = 1 }, text = { Text("History") })
        }
        if (tab == 0) NotificationsPane(onUnread) else HistoryPane()
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun NotificationsPane(onUnread: (Int) -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<NotificationsResponse?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var refreshing by remember { mutableStateOf(false) }

    suspend fun load() {
        refreshing = true
        try {
            val r = app.api.get<NotificationsResponse>("/api/notifications", mapOf("limit" to "100"))
            data = r
            onUnread(r.unread)
            error = null
        } catch (e: ApiException) {
            error = e.message
        } finally {
            refreshing = false
        }
    }
    LaunchedEffect(Unit) { load() }

    fun markRead(ids: List<Int>?) {
        scope.launch {
            try {
                app.api.post<ReadBody, OkResponse>("/api/notifications/read", ReadBody(ids))
                load()
            } catch (e: ApiException) {
                error = e.message
            }
        }
    }

    PullToRefreshBox(refreshing, onRefresh = { scope.launch { load() } }, Modifier.fillMaxSize()) {
        LazyColumn(Modifier.fillMaxSize()) {
            error?.let { item { ErrorBanner(it) } }
            val d = data
            if (d == null) {
                if (refreshing) item { Loading() }
            } else {
                if (d.unread > 0) item {
                    Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), horizontalArrangement = Arrangement.End) {
                        TextButton({ markRead(null) }) { Text("Mark all read") }
                    }
                }
                if (d.items.isEmpty()) item { Muted("Nothing yet. Nudges, new members and changes in how people are doing show up here.", Modifier.padding(20.dp)) }
                items(d.items, key = { it.id }) { n ->
                    NotificationRow(n) {
                        if (n.readAt == null) markRead(listOf(n.id))
                        app.open(n.link)
                    }
                    HorizontalDivider()
                }
            }
        }
    }
}

@Composable
private fun NotificationRow(n: AppNotification, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 20.dp, vertical = 12.dp), verticalAlignment = Alignment.Top) {
        Column(Modifier.padding(top = 6.dp).width(14.dp)) { if (n.readAt == null) Dot(MaterialTheme.colorScheme.primary, 8) }
        Column(Modifier.weight(1f)) {
            Text(n.title, fontWeight = if (n.readAt == null) FontWeight.SemiBold else FontWeight.Normal)
            n.body?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            Muted(DateText.ago(n.createdAt))
        }
    }
}

private val filters = listOf("all" to "All", "status" to "How I was", "nudges" to "Nudges", "groups" to "Groups", "views" to "Who looked")

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun HistoryPane() {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var filter by rememberSaveable { mutableStateOf("all") }
    var history by remember { mutableStateOf<List<ActivityItem>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var refreshing by remember { mutableStateOf(false) }
    var loadingMore by remember { mutableStateOf(false) }
    var exhausted by remember { mutableStateOf(false) }
    var expanded by remember { mutableStateOf(setOf<String>()) }

    suspend fun load(more: Boolean = false) {
        if (more) loadingMore = true else refreshing = true
        try {
            val q = buildMap {
                put("kind", filter)
                put("limit", "100")
                if (more) history?.lastOrNull()?.at?.let { put("before", it) }
            }
            val page = app.api.get<List<ActivityItem>>("/api/activity", q)
            history = if (more) history.orEmpty() + page.filter { p -> history.orEmpty().none { it.id == p.id } } else page
            exhausted = page.size < 100
            error = null
        } catch (e: ApiException) {
            error = e.message
        } finally {
            refreshing = false
            loadingMore = false
        }
    }
    LaunchedEffect(filter) { load() }

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            filters.forEach { (value, label) ->
                FilterChip(filter == value, { filter = value }, label = { Text(label) })
            }
        }
        PullToRefreshBox(refreshing, onRefresh = { scope.launch { load() } }, Modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize()) {
                error?.let { item { ErrorBanner(it) } }
                val list = history
                if (list == null) {
                    if (refreshing) item { Loading() }
                } else {
                    if (list.isEmpty()) item { Muted("Nothing here yet.", Modifier.padding(20.dp)) }
                    list.groupBy { DateText.localDay(it.at) }.forEach { (day, dayItems) ->
                        item(key = "day-$day") {
                            Text(day?.let { DateText.dayLabel(it) } ?: "Earlier", style = MaterialTheme.typography.labelLarge,
                                color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(start = 20.dp, top = 14.dp, bottom = 4.dp))
                        }
                        items(dayItems, key = { it.id }) { a ->
                            HistoryRow(a, a.id in expanded) {
                                expanded = if (a.id in expanded) expanded - a.id else expanded + a.id
                            }
                        }
                    }
                    if (!exhausted && list.isNotEmpty()) item {
                        TextButton({ scope.launch { load(more = true) } }, Modifier.fillMaxWidth(), enabled = !loadingMore) {
                            Text(if (loadingMore) "Loading…" else "Show older")
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HistoryRow(a: ActivityItem, expanded: Boolean, onToggle: () -> Unit) {
    val app = LocalApp.current
    val detail = a.statusDetail
    Column(Modifier.fillMaxWidth()
        .clickable {
            when {
                detail != null -> onToggle()
                a.groupId != null && a.kind != "group_left" -> app.openGroup(a.groupId)
            }
        }
        .padding(horizontal = 20.dp, vertical = 10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (detail != null) {
                Dot(StateStyle.color(detail.state), 10)
                Spacer(Modifier.width(8.dp))
            }
            Text(a.summary, Modifier.weight(1f))
            Muted(DateText.time(a.at))
        }
        a.group?.let { Muted(it) }
        if (detail != null) {
            if (!expanded) Muted("Why?")
            else Column(Modifier.padding(top = 6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                detail.previous?.let { Muted("Before: ${StateStyle.label(it)}") }
                detail.day?.let { d -> DateText.day(d)?.let { Muted("Based on ${DateText.dayLabel(it, LocalDate.now())}") } }
                if (detail.notes.isEmpty()) Muted("Nothing stood out compared with your usual.")
                detail.notes.forEach { Text("• $it", style = MaterialTheme.typography.bodyMedium) }
                val base = BaselineMetric.entries.mapNotNull { m -> detail.baseline[m.key]?.value?.let { "${m.label} ${m.format(it)}" } }
                if (base.isNotEmpty()) Muted("Your usual then: ${base.joinToString(" · ")}")
            }
        }
    }
}
