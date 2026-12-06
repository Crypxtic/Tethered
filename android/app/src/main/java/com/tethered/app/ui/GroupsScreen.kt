package com.tethered.app.ui

import androidx.compose.foundation.clickable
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.GroupAdd
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.tethered.app.data.AcceptedInvite
import com.tethered.app.data.ApiException
import com.tethered.app.data.CreatedId
import com.tethered.app.data.GroupSummary
import com.tethered.app.data.InvitePreview
import com.tethered.app.data.NewGroupBody
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GroupsScreen(onOpen: (Int) -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var groups by remember { mutableStateOf<List<GroupSummary>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var refreshing by remember { mutableStateOf(false) }
    var creating by remember { mutableStateOf(false) }
    var joining by remember { mutableStateOf(false) }

    suspend fun load() {
        refreshing = true
        try {
            groups = app.api.get<List<GroupSummary>>("/api/groups")
            error = null
        } catch (e: ApiException) {
            error = e.message
        } finally {
            refreshing = false
        }
    }
    LaunchedEffect(Unit) { load() }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text("Groups") },
            actions = {
                IconButton({ joining = true }) { Icon(Icons.Filled.GroupAdd, "Join with a code") }
                IconButton({ creating = true }) { Icon(Icons.Filled.Add, "New group") }
            },
        )
        PullToRefreshBox(refreshing, onRefresh = { scope.launch { load() } }, Modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize()) {
                error?.let { item { ErrorBanner(it) } }
                val list = groups
                if (list == null) {
                    if (refreshing) item { Loading() }
                } else if (list.isEmpty()) {
                    item {
                        SectionCard {
                            Text("No groups yet", style = MaterialTheme.typography.titleMedium)
                            Muted("A group is the few people who look out for each other: family, close friends, or a care group around one person. Start one and invite them, or join with a code someone sent you.")
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                TextButton({ creating = true }) { Text("Start a group") }
                                TextButton({ joining = true }) { Text("Join with a code") }
                            }
                        }
                    }
                } else {
                    items(list, key = { it.id }) { g ->
                        GroupRow(g) { onOpen(g.id) }
                        HorizontalDivider()
                    }
                }
            }
        }
    }

    if (creating) NewGroupDialog(onDismiss = { creating = false }, onCreated = { id ->
        creating = false
        scope.launch { load() }
        onOpen(id)
    })
    if (joining) JoinGroupDialog(initialCode = "", onDismiss = { joining = false }, onJoined = { id ->
        joining = false
        scope.launch { load() }
        onOpen(id)
    })
}

@Composable
private fun GroupRow(g: GroupSummary, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 20.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(g.name, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.width(8.dp))
                Pill(if (g.kind == "care") "Care group" else "Peer group")
            }
            val names = g.members.joinToString(", ") { it.name.substringBefore(' ') }
            Muted("${g.memberCount} member${if (g.memberCount == 1) "" else "s"}${if (names.isNotBlank()) " · $names" else ""}")
            g.attention.forEach { Text("• $it", color = Warn, style = MaterialTheme.typography.bodySmall) }
        }
        if (g.unread > 0) Badge { Text("${g.unread}") }
    }
}

@Composable
private fun NewGroupDialog(onDismiss: () -> Unit, onCreated: (Int) -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var name by remember { mutableStateOf("") }
    var kind by remember { mutableStateOf("peer") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("New group") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(name, { name = it.take(60) }, Modifier.fillMaxWidth(), label = { Text("Name") }, singleLine = true)
                KindOption("peer", kind, "Peer group", "Everyone looks out for everyone, e.g. friends or siblings.") { kind = it }
                KindOption("care", kind, "Care group", "Built around you: the others look out for you, and only you can invite.") { kind = it }
                error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            TextButton(enabled = name.isNotBlank() && !busy, onClick = {
                busy = true
                scope.launch {
                    try {
                        onCreated(app.api.post<NewGroupBody, CreatedId>("/api/groups", NewGroupBody(name.trim(), kind)).id)
                    } catch (e: ApiException) {
                        error = e.message
                    } finally {
                        busy = false
                    }
                }
            }) { Text("Create") }
        },
        dismissButton = { TextButton(onDismiss) { Text("Cancel") } },
    )
}

@Composable
private fun KindOption(value: String, selected: String, title: String, detail: String, onPick: (String) -> Unit) {
    Row(Modifier.fillMaxWidth().clickable { onPick(value) }, verticalAlignment = Alignment.Top) {
        RadioButton(selected == value, { onPick(value) })
        Column(Modifier.padding(top = 12.dp)) {
            Text(title, fontWeight = FontWeight.Medium)
            Muted(detail)
        }
    }
}

/** Join by code or invite link. Looks the invite up first so people see what they're joining. */
@Composable
fun JoinGroupDialog(initialCode: String, onDismiss: () -> Unit, onJoined: (Int) -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var code by remember { mutableStateOf(initialCode) }
    var preview by remember { mutableStateOf<InvitePreview?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    fun normalized() = code.trim().substringAfterLast('/').trim()

    suspend fun lookUp() {
        busy = true
        error = null
        try {
            preview = app.api.get<InvitePreview>("/api/invites/${normalized()}")
        } catch (e: ApiException) {
            preview = null
            error = e.message
        } finally {
            busy = false
        }
    }
    LaunchedEffect(initialCode) { if (initialCode.isNotBlank()) lookUp() }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Join a group") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                val p = preview
                if (p == null) {
                    OutlinedTextField(code, { code = it }, Modifier.fillMaxWidth(), label = { Text("Invite code or link") },
                        singleLine = true, placeholder = { Text("ABCD-EFGH") })
                } else {
                    Text(p.group.name, style = MaterialTheme.typography.titleMedium)
                    Muted("${if (p.group.kind == "care") "Care group" else "Peer group"} · ${p.group.memberCount} member${if (p.group.memberCount == 1) "" else "s"} · invited by ${p.invitedBy}")
                    if (p.alreadyMember) Muted("You're already in this group.")
                    else Muted("When you join, the group sees a simple summary of how you're doing. You choose exactly what to share in the group's settings.")
                }
                error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            val p = preview
            TextButton(enabled = !busy && normalized().isNotBlank(), onClick = {
                scope.launch {
                    if (p == null) { lookUp(); return@launch }
                    busy = true
                    try {
                        onJoined(app.api.post<AcceptedInvite>("/api/invites/${p.code}/accept").groupId)
                    } catch (e: ApiException) {
                        error = e.message
                    } finally {
                        busy = false
                    }
                }
            }) { Text(when { p == null -> "Look up"; p.alreadyMember -> "Open group"; else -> "Join" }) }
        },
        dismissButton = { TextButton(onDismiss) { Text("Not now") } },
    )
}
