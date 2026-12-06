@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.tethered.app.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.PersonAdd
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.PrimaryTabRow
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.tethered.app.data.ApiException
import com.tethered.app.data.CreatedId
import com.tethered.app.data.DateText
import com.tethered.app.data.GroupDetail
import com.tethered.app.data.GroupMessage
import com.tethered.app.data.Invite
import com.tethered.app.data.MemberCard
import com.tethered.app.data.MessageBody
import com.tethered.app.data.NudgeBody
import com.tethered.app.data.OkResponse
import com.tethered.app.data.PauseBody
import com.tethered.app.data.PauseResponse
import com.tethered.app.data.Sharing
import com.tethered.app.data.SharingUpdate
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private enum class Sheet { NONE, INVITE, SHARING }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GroupDetailScreen(groupId: Int, onBack: () -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var detail by remember { mutableStateOf<GroupDetail?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var refreshing by remember { mutableStateOf(false) }
    var tab by rememberSaveable { mutableStateOf(0) }
    var sheet by remember { mutableStateOf(Sheet.NONE) }
    var menu by remember { mutableStateOf(false) }
    var confirmLeave by remember { mutableStateOf(false) }
    var nudgeFor by remember { mutableStateOf<Pair<MemberCard, String>?>(null) }   // member, kind
    var notice by remember { mutableStateOf<String?>(null) }

    suspend fun load() {
        refreshing = true
        try {
            detail = app.api.get<GroupDetail>("/api/groups/$groupId")
            error = null
        } catch (e: ApiException) {
            error = e.message
        } finally {
            refreshing = false
        }
    }
    LaunchedEffect(groupId) { load() }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text(detail?.group?.name ?: "Group") },
            navigationIcon = { IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } },
            actions = {
                if (detail?.me?.canInvite == true) IconButton({ sheet = Sheet.INVITE }) { Icon(Icons.Filled.PersonAdd, "Invite") }
                IconButton({ sheet = Sheet.SHARING }) { Icon(Icons.Filled.Tune, "What I share") }
                IconButton({ menu = true }) { Icon(Icons.Filled.MoreVert, "More") }
                DropdownMenu(menu, { menu = false }) {
                    DropdownMenuItem(text = { Text("Leave group") }, onClick = { menu = false; confirmLeave = true })
                }
            },
        )
        PrimaryTabRow(selectedTabIndex = tab) {
            Tab(tab == 0, { tab = 0 }, text = { Text("People") })
            Tab(tab == 1, { tab = 1 }, text = { Text("Chat") })
        }
        error?.let { ErrorBanner(it) }
        notice?.let { Notice(it) }
        if (tab == 0) {
            PullToRefreshBox(refreshing, onRefresh = { scope.launch { load() } }, Modifier.fillMaxSize()) {
                LazyColumn(Modifier.fillMaxSize()) {
                    val d = detail
                    if (d == null) {
                        if (refreshing) item { Loading() }
                    } else {
                        item {
                            Muted(
                                if (d.group.kind == "care") "A care group: everyone here looks out for the person it's about."
                                else "A peer group: everyone looks out for everyone.",
                                Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                            )
                        }
                        items(d.members, key = { it.userId }) { m ->
                            MemberCardView(m, onNudge = { kind -> nudgeFor = m to kind })
                        }
                    }
                }
            }
        } else {
            ChatPane(groupId)
        }
    }

    when (sheet) {
        Sheet.INVITE -> InviteSheet(groupId, detail?.group?.name.orEmpty()) { sheet = Sheet.NONE }
        Sheet.SHARING -> SharingSheet(groupId, onDismiss = { sheet = Sheet.NONE; scope.launch { load() } })
        Sheet.NONE -> {}
    }

    nudgeFor?.let { (member, kind) ->
        NudgeDialog(groupId, member, kind, onDismiss = { nudgeFor = null }, onSent = {
            nudgeFor = null
            notice = "Nudge sent to ${member.name.substringBefore(' ')}"
            scope.launch { load() }
        })
    }

    if (confirmLeave) {
        AlertDialog(
            onDismissRequest = { confirmLeave = false },
            title = { Text("Leave ${detail?.group?.name ?: "this group"}?") },
            text = { Text("You'll stop sharing with this group and stop seeing how the others are doing. If you're the last one, the group is removed.") },
            confirmButton = {
                TextButton({
                    confirmLeave = false
                    scope.launch {
                        try {
                            app.api.delete<OkResponse>("/api/groups/$groupId/members/me")
                            onBack()
                        } catch (e: ApiException) {
                            error = e.message
                        }
                    }
                }) { Text("Leave", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton({ confirmLeave = false }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun MemberCardView(m: MemberCard, onNudge: (String) -> Unit) {
    SectionCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Dot(StateStyle.color(m.overall?.state), 12)
            Spacer(Modifier.width(8.dp))
            Text(if (m.isSelf) "${m.name} (you)" else m.name, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            if (m.role == "focus") Pill("Focus")
        }
        when {
            m.paused == true -> Muted("Sharing is paused for now.")
            !m.hasBand -> Muted("No band linked, so there's nothing to show. They can still look out for others.")
            !m.tracked -> Muted("Not shared with this group.")
            else -> {
                m.overall?.let { Text(it.text) }
                m.presence?.let { p -> Text("${p.emoji ?: "🟢"}  ${p.label}${p.detail?.let { " · $it" } ?: ""}") }
                m.bedtime?.let { b ->
                    Muted("🌙 Usual bedtime ${DateText.clock(b.usualTime)}${if (b.inWindow == true) " · around now" else if (b.past == true) " · past it" else ""}")
                }
                m.signals.forEach { s ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        androidx.compose.material3.Icon(StateStyle.categoryIcon(s.category), null,
                            Modifier.padding(end = 6.dp), tint = if ((s.severity ?: 1) >= 2) Warn else MaterialTheme.colorScheme.onSurfaceVariant)
                        Text(s.text, style = MaterialTheme.typography.bodyMedium)
                    }
                }
                m.lastSynced?.let { Muted("Band synced ${DateText.ago(it)}${if (m.stale == true) " · may be out of date" else ""}") }
            }
        }
        if (!m.isSelf) {
            m.lastNudgeAt?.let { Muted("You last nudged ${DateText.ago(it)}") }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton({ onNudge("general") }) { Text("Nudge") }
                val bn = m.bedtimeNudge
                if (bn != null) {
                    if (bn.available) OutlinedButton({ onNudge("bedtime") }) { Text("Bedtime nudge") }
                    else bn.reason?.let { Muted(it, Modifier.align(Alignment.CenterVertically)) }
                }
            }
        }
    }
}

@Composable
private fun NudgeDialog(groupId: Int, m: MemberCard, kind: String, onDismiss: () -> Unit, onSent: () -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    val ideas = if (kind == "bedtime") m.bedtimeNudge?.ideas.orEmpty() else m.nudgeIdeas
    var text by remember { mutableStateOf(ideas.firstOrNull().orEmpty()) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val first = m.name.substringBefore(' ')
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(if (kind == "bedtime") "Bedtime nudge for $first" else "Nudge $first") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (ideas.isNotEmpty()) {
                    Muted("Ideas")
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        ideas.forEach { idea -> AssistChip(onClick = { text = idea }, label = { Text(idea) }) }
                    }
                }
                OutlinedTextField(text, { text = it.take(280) }, Modifier.fillMaxWidth(), label = { Text("Message") }, minLines = 2)
                Muted("$first gets a notification, and it shows in the group chat.")
                error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            TextButton(enabled = text.isNotBlank() && !busy, onClick = {
                busy = true
                scope.launch {
                    try {
                        app.api.post<NudgeBody, CreatedId>("/api/groups/$groupId/nudges", NudgeBody(m.userId, text.trim(), kind))
                        onSent()
                    } catch (e: ApiException) {
                        error = e.message
                    } finally {
                        busy = false
                    }
                }
            }) { Text("Send") }
        },
        dismissButton = { TextButton(onDismiss) { Text("Cancel") } },
    )
}

/** Group chat: polls for new messages every 4 seconds while open. */
@Composable
private fun ChatPane(groupId: Int) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    val messages = remember { mutableStateListOf<GroupMessage>() }
    var draft by rememberSaveable { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    val listState = rememberLazyListState()

    suspend fun poll() {
        try {
            val after = messages.lastOrNull()?.id ?: 0
            val fresh = app.api.get<List<GroupMessage>>("/api/groups/$groupId/messages", mapOf("after" to "$after"))
            if (fresh.isNotEmpty()) {
                messages += fresh.filter { f -> messages.none { it.id == f.id } }
                listState.animateScrollToItem((messages.size - 1).coerceAtLeast(0))
            }
            error = null
        } catch (e: ApiException) {
            error = e.message
        }
    }
    LaunchedEffect(groupId) {
        while (true) {
            poll()
            delay(4_000)
        }
    }

    Column(Modifier.fillMaxSize().imePadding()) {
        error?.let { ErrorBanner(it) }
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = listState) {
            if (messages.isEmpty()) item { Muted("No messages yet. Say hi!", Modifier.padding(20.dp)) }
            items(messages, key = { it.id }) { MessageRow(it, app.me?.id) }
        }
        HorizontalDivider()
        Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(draft, { draft = it.take(2000) }, Modifier.weight(1f), placeholder = { Text("Message") }, maxLines = 4)
            IconButton(enabled = draft.isNotBlank(), onClick = {
                val body = draft.trim()
                draft = ""
                scope.launch {
                    try {
                        app.api.post<MessageBody, CreatedId>("/api/groups/$groupId/messages", MessageBody(body))
                        poll()
                    } catch (e: ApiException) {
                        draft = body
                        error = e.message
                    }
                }
            }) { Icon(Icons.AutoMirrored.Filled.Send, "Send") }
        }
    }
}

@Composable
private fun MessageRow(msg: GroupMessage, myId: Int?) {
    when (msg.kind) {
        "system" -> Muted("${msg.body.orEmpty()} · ${DateText.time(msg.at)}",
            Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp))
        else -> {
            val mine = msg.fromUser == myId
            Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp),
                horizontalAlignment = if (mine) Alignment.End else Alignment.Start) {
                val who = if (mine) "You" else msg.fromName ?: "Someone"
                val header = if (msg.kind == "nudge") {
                    "$who nudged ${if (msg.toUser == myId) "you" else msg.toName ?: "someone"}${if (msg.nudgeType == "bedtime") " 🌙" else " 👋"}"
                } else who
                Muted("$header · ${DateText.time(msg.at)}")
                Text(msg.body ?: "(private nudge)", Modifier
                    .widthIn(max = 300.dp)
                    .background(
                        if (mine) MaterialTheme.colorScheme.primaryContainer
                        else if (msg.kind == "nudge") MaterialTheme.colorScheme.tertiaryContainer
                        else MaterialTheme.colorScheme.surfaceVariant,
                        RoundedCornerShape(14.dp),
                    )
                    .padding(horizontal = 12.dp, vertical = 8.dp))
            }
        }
    }
}

/** Invite people: reuse a live invite or make one, then copy or share its link. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun InviteSheet(groupId: Int, groupName: String, onDismiss: () -> Unit) {
    val app = LocalApp.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var invites by remember { mutableStateOf<List<Invite>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }

    suspend fun load() {
        try {
            var list = app.api.get<List<Invite>>("/api/groups/$groupId/invites")
            if (list.isEmpty()) list = listOf(app.api.post<Invite>("/api/groups/$groupId/invites"))
            invites = list
        } catch (e: ApiException) {
            error = e.message
        }
    }
    LaunchedEffect(groupId) { load() }

    ModalBottomSheet(onDismissRequest = onDismiss) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp).navigationBarsPadding().verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("Invite to $groupName", style = MaterialTheme.typography.titleLarge)
            Muted("Send this link. It opens Tethered (or asks them to install it) and lets them join after signing in.")
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            val list = invites
            if (list == null && error == null) Loading()
            list?.forEach { inv ->
                SectionCard {
                    Text(inv.code, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Muted(inv.url)
                    Muted("Expires ${DateText.ago(inv.expiresAt)}${inv.maxUses?.let { " · used ${inv.uses ?: 0} of $it" } ?: ""}")
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button({ share(context, groupName, inv) }) { Text("Share") }
                        OutlinedButton({ copy(context, inv.url) }) { Text("Copy link") }
                        TextButton({
                            scope.launch {
                                try {
                                    app.api.delete<OkResponse>("/api/groups/$groupId/invites/${inv.code}")
                                    invites = invites?.filterNot { it.code == inv.code }
                                } catch (e: ApiException) {
                                    error = e.message
                                }
                            }
                        }) { Text("Revoke", color = MaterialTheme.colorScheme.error) }
                    }
                }
            }
            TextButton({
                scope.launch {
                    try {
                        invites = listOf(app.api.post<Invite>("/api/groups/$groupId/invites")) + invites.orEmpty()
                    } catch (e: ApiException) {
                        error = e.message
                    }
                }
            }) { Text("Make a new invite") }
            Spacer(Modifier.padding(8.dp))
        }
    }
}

private fun share(context: Context, groupName: String, inv: Invite) {
    val text = "Join my group \"$groupName\" on Tethered: ${inv.url} (code ${inv.code})"
    val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text)
    context.startActivity(Intent.createChooser(send, "Share invite"))
}

private fun copy(context: Context, text: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    clipboard.setPrimaryClip(ClipData.newPlainText("Invite link", text))
    Toast.makeText(context, "Link copied", Toast.LENGTH_SHORT).show()
}

private val categories = listOf(
    "overall" to "How I'm doing overall",
    "presence" to "Whether I'm up, active or asleep",
    "sleep" to "Sleep",
    "recovery" to "Recovery",
    "activity" to "Activity",
    "stress" to "Stress",
)
private val levels = listOf("off" to "Off", "summary" to "Summary", "trend" to "More detail")

/** What I share with this group, plus pausing all sharing for a day. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SharingSheet(groupId: Int, onDismiss: () -> Unit) {
    val app = LocalApp.current
    val scope = rememberCoroutineScope()
    var sharing by remember { mutableStateOf<Sharing?>(null) }
    var error by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(groupId) {
        try { sharing = app.api.get<Sharing>("/api/groups/$groupId/sharing") } catch (e: ApiException) { error = e.message }
    }

    fun set(cat: String, level: String) {
        val before = sharing ?: return
        sharing = before.copy(levels = before.levels + (cat to level))
        scope.launch {
            try {
                val saved = app.api.put<SharingUpdate, Sharing>("/api/groups/$groupId/sharing", SharingUpdate(mapOf(cat to level)))
                sharing = sharing?.copy(levels = saved.levels)
            } catch (e: ApiException) {
                sharing = before
                error = e.message
            }
        }
    }

    fun pause(hours: Double) {
        scope.launch {
            try {
                val r = app.api.post<PauseBody, PauseResponse>("/me/pause", PauseBody(hours))
                sharing = sharing?.copy(pausedUntil = r.pausedUntil)
            } catch (e: ApiException) {
                error = e.message
            }
        }
    }

    ModalBottomSheet(onDismissRequest = onDismiss) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp).navigationBarsPadding().verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("What I share here", style = MaterialTheme.typography.titleLarge)
            Muted("Summary shows a few gentle words. More detail adds which way things are heading. Your raw numbers are never shared.")
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            val s = sharing
            if (s == null && error == null) Loading()
            if (s != null) {
                if (s.tracked == false) Muted("Others in this group don't see your status right now (in a care group, only the person it's about is shown).")
                categories.forEach { (cat, label) ->
                    Text(label, fontWeight = FontWeight.Medium)
                    val current = s.levels[cat] ?: "off"
                    SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                        levels.forEachIndexed { i, (value, name) ->
                            SegmentedButton(current == value, { set(cat, value) }, SegmentedButtonDefaults.itemShape(i, levels.size)) { Text(name) }
                        }
                    }
                }
                HorizontalDivider()
                val until = s.pausedUntil
                if (until != null) {
                    Text("Sharing is paused with all your groups until ${DateText.dateTime(until)}.")
                    Button({ pause(0.0) }) { Text("Resume sharing") }
                } else {
                    Muted("Need some space? Pause stops sharing anything with all your groups for 24 hours.")
                    OutlinedButton({ pause(24.0) }) { Text("Pause sharing for 24 hours") }
                }
            }
            Spacer(Modifier.padding(8.dp))
        }
    }
}
