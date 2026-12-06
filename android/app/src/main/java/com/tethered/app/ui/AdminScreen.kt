package com.tethered.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import com.tethered.app.data.AdminLinkBody
import com.tethered.app.data.ApiException
import com.tethered.app.data.DateText
import com.tethered.app.data.LinkRequests
import com.tethered.app.data.OkResponse
import com.tethered.app.data.OrgUser
import com.tethered.app.data.OrgUsers
import kotlinx.coroutines.launch

/**
 * For admins: people who asked to be linked through the organization, the organization's Sensor Bio
 * members, and who is linked to which band. An admin confirms which member a person is.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AdminScreen(onBack: () -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var requests by remember { mutableStateOf<LinkRequests?>(null) }
    var members by remember { mutableStateOf<List<OrgUser>?>(null) }
    var query by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var refreshing by remember { mutableStateOf(false) }
    var linking by remember { mutableStateOf<LinkRequests.Request?>(null) }

    suspend fun loadMembers() {
        try {
            members = app.api.get<OrgUsers>("/api/admin/org-users", if (query.isBlank()) emptyMap() else mapOf("q" to query.trim())).users
        } catch (e: ApiException) {
            error = e.message
        }
    }

    suspend fun load() {
        refreshing = true
        try {
            requests = app.api.get<LinkRequests>("/api/admin/link-requests")
            error = null
        } catch (e: ApiException) {
            error = e.message
        }
        loadMembers()
        refreshing = false
    }
    LaunchedEffect(Unit) { load() }

    fun link(userId: Int, member: OrgUser, name: String) {
        scope.launch {
            try {
                app.api.post<AdminLinkBody, OkResponse>("/api/admin/links", AdminLinkBody(userId, member.idString))
                notice = "Linked $name to ${member.name ?: member.email ?: member.idString}"
                load()
            } catch (e: ApiException) {
                error = e.message
            }
        }
    }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Organization bands") }, navigationIcon = {
            IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
        })
        PullToRefreshBox(refreshing, onRefresh = { scope.launch { load() } }, Modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize()) {
                error?.let { item { ErrorBanner(it) } }
                notice?.let { item { Notice(it) } }
                val r = requests
                item {
                    SectionCard("Waiting to be linked") {
                        if (r == null) Muted("Loading…")
                        else if (r.requests.isEmpty()) Muted("No requests right now.")
                        r?.requests?.forEach { req ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Column(Modifier.weight(1f)) {
                                    Text(req.name, fontWeight = FontWeight.Medium)
                                    Muted("${req.email ?: ""} · asked ${DateText.ago(req.requestedAt)}")
                                }
                                OutlinedButton({ linking = req }) { Text("Link") }
                            }
                        }
                    }
                }
                item {
                    SectionCard("Linked through the organization") {
                        if (r != null && r.linked.isEmpty()) Muted("Nobody yet.")
                        r?.linked?.forEach { l ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Column(Modifier.weight(1f)) {
                                    Text(l.name, fontWeight = FontWeight.Medium)
                                    Muted(listOfNotNull(l.email, l.externalId?.let { "member $it" },
                                        l.linkedAt?.let { "linked ${DateText.ago(it)}" },
                                        if (l.status == "needs_relink") "needs relinking" else null).joinToString(" · "))
                                }
                                TextButton({
                                    scope.launch {
                                        try {
                                            app.api.delete<OkResponse>("/api/admin/links/${l.userId}")
                                            notice = "Unlinked ${l.name}"
                                            load()
                                        } catch (e: ApiException) {
                                            error = e.message
                                        }
                                    }
                                }) { Text("Unlink", color = MaterialTheme.colorScheme.error) }
                            }
                        }
                    }
                }
                item {
                    SectionCard("Organization members") {
                        SearchField(query, { query = it }) { scope.launch { loadMembers() } }
                    }
                }
                val list = members
                if (list != null) {
                    if (list.isEmpty()) item { Muted("No members found.", Modifier.padding(20.dp)) }
                    items(list, key = { it.idString }) { m ->
                        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp)) {
                            Text(m.name ?: m.email ?: m.idString, fontWeight = FontWeight.Medium)
                            Muted(listOfNotNull(m.email, "id ${m.idString}", m.linkedTo?.let { "linked to ${it.name}" }).joinToString(" · "))
                        }
                        HorizontalDivider()
                    }
                }
            }
        }
    }

    linking?.let { req ->
        LinkDialog(req, members.orEmpty(), onDismiss = { linking = null }) { member ->
            linking = null
            link(req.userId, member, req.name)
        }
    }
}

@Composable
private fun SearchField(value: String, onChange: (String) -> Unit, onSearch: () -> Unit) {
    OutlinedTextField(value, onChange, Modifier.fillMaxWidth(), placeholder = { Text("Search by name or email") }, singleLine = true,
        trailingIcon = { IconButton(onSearch) { Icon(Icons.Filled.Search, "Search") } },
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
        keyboardActions = KeyboardActions(onSearch = { onSearch() }))
}

/** Pick which organization member this person is. Members whose email matches are listed first. */
@Composable
private fun LinkDialog(req: LinkRequests.Request, members: List<OrgUser>, onDismiss: () -> Unit, onPick: (OrgUser) -> Unit) {
    var filter by remember { mutableStateOf("") }
    val sorted = members
        .filter { filter.isBlank() || listOfNotNull(it.name, it.email, it.idString).any { s -> s.contains(filter.trim(), ignoreCase = true) } }
        .sortedByDescending { req.email != null && it.email.equals(req.email, ignoreCase = true) }
    var confirm by remember { mutableStateOf<OrgUser?>(null) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Which member is ${req.name}?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Muted("They signed up as ${req.email ?: "an unknown email"}. Check before linking: they'll see this band's data.")
                OutlinedTextField(filter, { filter = it }, Modifier.fillMaxWidth(), placeholder = { Text("Filter") }, singleLine = true)
                LazyColumn(Modifier.fillMaxWidth().heightIn(max = 360.dp).padding(top = 4.dp)) {
                    items(sorted.take(50), key = { it.idString }) { m ->
                        val taken = m.linkedTo != null && m.linkedTo.userId != req.userId
                        Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(m.name ?: m.email ?: m.idString)
                                Muted(if (taken) "already linked to ${m.linkedTo?.name}" else m.email ?: "id ${m.idString}")
                            }
                            TextButton({ confirm = m }, enabled = !taken) { Text("Pick") }
                        }
                    }
                }
            }
        },
        confirmButton = {},
        dismissButton = { TextButton(onDismiss) { Text("Cancel") } },
    )
    confirm?.let { m ->
        AlertDialog(
            onDismissRequest = { confirm = null },
            title = { Text("Link ${req.name}?") },
            text = { Text("${req.name} (${req.email ?: "no email"}) will be linked to ${m.name ?: m.email ?: m.idString}'s band.") },
            confirmButton = { TextButton({ onPick(m) }) { Text("Link") } },
            dismissButton = { TextButton({ confirm = null }) { Text("Cancel") } },
        )
    }
}
