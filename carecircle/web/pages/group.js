import { api, ApiError } from "../lib/api.js";
import { fmt, h, initials, mount, syncChip, toast, tzTools } from "../lib/ui.js";

const STATE = {
  steady: { cls: "good", icon: "✓", label: "Doing steady" },
  off: { cls: "warning", icon: "!", label: "A bit off" },
  rough: { cls: "serious", icon: "!", label: "Rough stretch" },
};
const CATEGORY = { sleep: "Sleep", recovery: "Recovery", activity: "Activity", stress: "Stress", presence: "Presence" };
const SHARE_ROWS = [
  ["overall", "How I'm doing overall", "One gentle word: steady, a bit off, or a rough stretch."],
  ["sleep", "Sleep", "Shorter or later nights than your usual, and your usual bedtime (so people can say goodnight)."],
  ["recovery", "Recovery", "When your body seems run-down."],
  ["activity", "Activity", "Moving less than usual for a few days."],
  ["mobility", "Shoulder recovery", "Whether your shoulder checks are improving. More detail adds your mobility score and how far it has come. Practice runs are never shared."],
  ["presence", "Right now", "Asleep, working out or around, and when your band last synced. More detail says which workout (“Out for a run”)."],
];
const LEVELS = [["off", "Off"], ["summary", "Summary"], ["trend", "More detail"]];
const CHAT_POLL_MS = 4000 /* fallback only, while the socket is down */, CARDS_POLL_MS = 60000;

const statusPill = (s) => h("span.status", { class: s.cls }, h("span.dot", { "aria-hidden": "true" }, s.icon), s.label);

export async function groupPage(el, ctx) {
  const gid = Number(ctx.params.id);
  let view;
  try {
    view = await api.get(`/api/groups/${gid}`);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) {
      mount(el, h("div.card.empty", h("h1", "Group not found"), h("p", "It may have been removed, or you're not in it."),
        h("a.btn", { href: "#/groups" }, "Back to groups")));
      return;
    }
    throw e;
  }
  const me = ctx.session.me;
  const g = view.group;

  const membersCol = h("div.stack");
  const chat = chatPanel(gid, me);
  const inviteDlg = inviteDialog(gid, g);
  const shareDlg = sharingDialog(gid, g, () => refreshCards());

  async function refreshCards() {
    try { view = await api.get(`/api/groups/${gid}`); } catch { return; }
    renderCards();
  }
  function renderCards() {
    mount(membersCol, view.members.map((m) => memberCard(m, gid, () => { chat.poll(); refreshCards(); })));
  }
  renderCards();

  mount(el,
    h("div.page-head",
      h("div",
        h("p.small.muted", h("a", { href: "#/groups" }, "Groups"), " / "),
        h("h1", g.name),
        h("p.muted", `${g.kind === "care" ? "Looking out for one person" : "Friends & family"} · ${view.members.length} ${view.members.length === 1 ? "person" : "people"}`)),
      h("div.row",
        view.me.can_invite ? h("button.btn", { onclick: () => inviteDlg.open() }, "Invite people") : null,
        h("button.btn.secondary", { onclick: () => shareDlg.open() }, "What I share"),
        h("button.btn.ghost", {
          onclick: async () => {
            if (!confirm(`Leave ${g.name}? You'll need a new invite to come back.`)) return;
            await api.del(`/api/groups/${gid}/members/me`);
            toast(`You left ${g.name}`);
            ctx.go("/groups");
          },
        }, "Leave"))),
    h("div.group-layout", membersCol, chat.el),
    inviteDlg.el, shareDlg.el);

  if (ctx.query.get("invite")) inviteDlg.open();

  // keep things fresh while the page is open; stop when it's gone
  const timers = [setInterval(() => chat.poll(), CHAT_POLL_MS), setInterval(refreshCards, CARDS_POLL_MS)];
  const stop = setInterval(() => { if (!el.isConnected) { timers.forEach(clearInterval); clearInterval(stop); chat.stop(); } }, 1000);
}

// ------------------------------------------------------------------ member card
function memberCard(m, gid, onNudged) {
  const card = h("section.card.member");
  const sub = [];
  if (m.role === "focus") sub.push("This group is about them");
  else if (!m.tracked && m.role === "supporter") sub.push("Supporter");
  if (m.is_self) sub.push("You: this is what others see");
  const clock = m.tz && tzTools.clock(m.tz);
  if (clock) sub.push(m.is_self ? `${clock} your time` : `${clock} their time (${tzTools.vsYou(m.tz)})`);

  let pill;
  if (!m.tracked) pill = null;
  else if (m.paused) pill = statusPill({ cls: "neutral", icon: "‖", label: "Sharing paused" });
  else if (!m.has_band) pill = statusPill({ cls: "neutral", icon: "–", label: "No band linked" });
  else if (m.overall) pill = statusPill(STATE[m.overall.state] || STATE.steady);
  else pill = statusPill({ cls: "neutral", icon: "–", label: "Not sharing status" });

  card.append(h("div.member-head",
    h("span.avatar", { "aria-hidden": "true" }, initials(m.name)),
    h("div.who", h("strong", m.name), h("span.small.muted", sub.join(" · "))),
    pill));

  if (m.presence) {
    const p = m.presence;
    card.append(h("p.presence", { class: p.status },
      h("span.emoji", { "aria-hidden": "true" }, p.emoji),
      h("strong", p.label),
      p.detail ? h("span.muted", ` · ${p.detail}`) : null,
      p.inferred ? h("span.small.muted", { title: "Based on their usual sleep hours and no recent movement. Band data arrives when their phone syncs." }, " · estimated") : null));
  }
  for (const r of m.mobility?.sides || []) {
    card.append(h("div.recovery", { class: r.verdict || "" },
      h("span.emoji", { "aria-hidden": "true" }, r.verdict === "improving" ? "💪" : "🩹"),
      h("div", h("strong", r.text),
        r.detail ? h("span.small.muted.block", r.detail) : null,
        h("span.small.muted.block", `${r.checks} check${r.checks === 1 ? "" : "s"} · last ${fmt.ago(r.last_check)}`))));
  }
  if (m.overall && m.overall.state !== "steady") card.append(h("p", m.overall.text));
  if (m.signals?.length) {
    card.append(h("ul.notes", m.signals.map((s) => h("li",
      h("span.pill", CATEGORY[s.category] || s.category), h("p", s.text)))));
  }
  const meta = [];
  if (m.stale) meta.push("Couldn't refresh just now");
  if (m.last_nudge_at) meta.push(`You nudged them ${fmt.ago(m.last_nudge_at)}`);
  if (m.has_band && m.tracked) card.append(h("p", syncChip(m.last_synced, { tz: m.tz })));
  if (meta.length) card.append(h("p.small.muted", meta.join(" · ")));

  if (!m.is_self) {
    const first = m.name.split(" ")[0];
    const off = m.overall && m.overall.state !== "steady";
    const bed = m.bedtime_nudge;
    let kind = "general";
    const box = h("div.nudge-box", { hidden: true });
    const ideas = h("div.ideas");
    const input = h("input", { maxlength: 280, "aria-label": `Nudge message for ${m.name}` });
    const err = h("p.field-error", { role: "alert" });
    const send = async () => {
      err.textContent = "";
      if (!input.value.trim()) { input.focus(); return; }
      try {
        await api.post(`/api/groups/${gid}/nudges`, { to_user: m.user_id, body: input.value.trim(), kind });
        toast(kind === "bedtime" ? `Goodnight sent to ${first} 🌙` : `Nudge sent to ${m.name}`);
        onNudged();
      } catch (ex) { err.textContent = ex.message; }
    };
    box.append(ideas, h("div.copy-row", input, h("button.btn", { onclick: send }, "Send")), err);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });

    const buttons = [];
    const opener = (label, cls, k, list, placeholder) => {
      const b = h(cls, {
        "aria-expanded": "false",
        onclick: () => {
          const same = kind === k && !box.hidden;
          buttons.forEach((x) => x.setAttribute("aria-expanded", "false"));
          if (same) { box.hidden = true; return; }
          if (k !== kind) input.value = "";   // switching between goodnight and a regular nudge
          kind = k;
          input.placeholder = placeholder;
          mount(ideas, list.map((t) => h("button", { type: "button", onclick: () => { input.value = t; input.focus(); } }, t)));
          box.hidden = false;
          b.setAttribute("aria-expanded", "true");
          input.focus();
        },
      }, label);
      buttons.push(b);
      return b;
    };
    const row = h("div.row");
    if (bed?.available) {
      row.append(opener("🌙 Time for bed", "button.btn.bedtime", "bedtime", bed.ideas,
        `Say goodnight to ${first}`));
    }
    row.append(opener(off ? `Nudge ${first}` : "Send a nudge", off && !bed?.available ? "button.btn" : "button.btn.secondary",
      "general", m.nudge_ideas || [], `A few kind words for ${first}`));
    card.append(row, box);
    if (bed && !bed.available) {
      const at = fmt.clock(bed.usual_time);
      const note = {
        asleep: `💤 ${first} seems to be asleep, so no bedtime nudge needed.`,
        sent: `🌙 You said goodnight ${fmt.ago(bed.sent_at)}.`,
        not_yet: `🌙 A bedtime nudge opens near ${first}'s usual bedtime (around ${at} their time).`,
      }[bed.reason];
      if (note) card.append(h("p.small.muted", note));
    } else if (bed?.available) {
      card.append(h("p.small.muted", `🌙 It's around ${first}'s usual bedtime (${fmt.clock(bed.usual_time)} their time).`));
    }
  }
  return card;
}

// ------------------------------------------------------------------ chat
function chatPanel(gid, me) {
  const log = h("div.chat-log", { role: "log", "aria-live": "polite", "aria-label": "Group chat" });
  const ta = h("textarea", { placeholder: "Message the group", maxlength: 2000, "aria-label": "Message", rows: 1 });
  const btn = h("button.btn", { type: "submit" }, "Send");
  let lastId = 0, lastDay = null, busy = false;

  const nearBottom = () => log.scrollHeight - log.scrollTop - log.clientHeight < 80;

  function add(msgs) {
    const stick = nearBottom() || lastId === 0;
    for (const m of msgs) {
      lastId = Math.max(lastId, m.id);
      const day = fmt.dayKey(m.at);
      if (day !== lastDay) { log.append(h("div.day-sep", fmt.dayLabel(m.at))); lastDay = day; }
      if (m.kind === "system") { log.append(h("div.sys", `${m.body} · ${fmt.time(m.at)}`)); continue; }
      const mine = m.from_user === me.id;
      if (m.kind === "nudge") {
        const toMe = m.to_user === me.id;
        const night = m.nudge_type === "bedtime";
        const who = night
          ? (mine ? `🌙 You said goodnight to ${m.to_name}` : toMe ? `🌙 ${m.from_name} says it's time for bed` : `🌙 ${m.from_name} said goodnight to ${m.to_name}`)
          : (mine ? `You nudged ${m.to_name}` : toMe ? `${m.from_name} nudged you` : `${m.from_name} nudged ${m.to_name}`);
        log.append(m.body
          ? h("div.msg.nudge", { class: mine ? "mine" : "" }, h("span.meta", `${who} · ${fmt.time(m.at)}`), h("div.bubble", m.body))
          : h("div.sys", `${who} · ${fmt.time(m.at)}`));
        continue;
      }
      log.append(h("div.msg", { class: mine ? "mine" : "" },
        h("span.meta", `${mine ? "You" : m.from_name} · ${fmt.time(m.at)}`), h("div.bubble", m.body)));
    }
    if (stick) log.scrollTop = log.scrollHeight;
  }

  // Live updates over a WebSocket; if it drops we poll every few seconds until it reconnects.
  let socket = null, retry = 0, started = false;
  const live = () => socket && socket.readyState === WebSocket.OPEN;
  function connect() {
    if (started && !el.isConnected) return;   // page is gone: stop reconnecting
    started = true;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    socket = new WebSocket(`${proto}://${location.host}/api/groups/${gid}/ws?after=${lastId}`);
    socket.onopen = () => { retry = 0; };
    socket.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      if (data.type === "messages") add(data.messages);
    };
    socket.onclose = (ev) => {
      socket = null;
      if (ev.code === 4401 || ev.code === 4403) return;       // signed out or no longer a member
      setTimeout(connect, Math.min(30000, 1000 * 2 ** retry++));
    };
  }

  async function poll() {
    if (busy) return;
    busy = true;
    try { add(await api.get(`/api/groups/${gid}/messages?after=${lastId}`)); }
    catch { /* try again next tick */ }
    finally { busy = false; }
  }

  async function send(e) {
    e?.preventDefault();
    const body = ta.value.trim();
    if (!body) return;
    btn.disabled = true;
    try {
      await api.post(`/api/groups/${gid}/messages`, { body });
      ta.value = "";
      if (!live()) await poll();       // when the socket is up, the server pushes it back to us
      log.scrollTop = log.scrollHeight;
    } catch (ex) { toast(ex.message, "error"); }
    finally { btn.disabled = false; ta.focus(); }
  }
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) send(e); });

  const el = h("section.card.chat",
    h("div.chat-head", h("h2", "Chat"), h("span.small.muted", "Only people in this group can read it")),
    log,
    h("form.composer", { onsubmit: send }, ta, btn));
  poll().then(connect);
  return { el, poll: () => (live() ? null : poll()), stop: () => socket?.close() };
}

// ------------------------------------------------------------------ invite dialog
function inviteDialog(gid, g) {
  const body = h("div.stack");
  const dlg = h("dialog", { "aria-labelledby": "inv-title" },
    h("div.stack",
      h("div.card-head", h("h2", { id: "inv-title", style: { fontSize: "18px" } }, `Invite people to ${g.name}`),
        h("button.btn.ghost", { onclick: () => dlg.close(), "aria-label": "Close" }, "✕")),
      body));

  async function open() {
    mount(body, h("div.skeleton", { style: { minHeight: "160px" } }));
    dlg.showModal();
    // reuse your active invite rather than minting a new code every time
    const active = await api.get(`/api/groups/${gid}/invites`);
    const inv = active.length ? active[0] : await api.post(`/api/groups/${gid}/invites`);
    const link = h("input.mono", { value: inv.url, readonly: true, "aria-label": "Invite link", onfocus: (e) => e.target.select() });
    const copy = async (text, what) => {
      try { await navigator.clipboard.writeText(text); toast(`${what} copied`); }
      catch { link.select(); toast("Press Ctrl+C to copy"); }
    };
    mount(body,
      h("p.muted", "Send this link to friends or family. They'll create an account (or sign in) and join."),
      h("div.copy-row", link, h("button.btn", { onclick: () => copy(inv.url, "Link") }, "Copy link")),
      h("p.muted.small", "Or they can enter this code under Groups → Got an invite?"),
      h("div.code", { "aria-label": `Invite code ${inv.code}` }, inv.code),
      h("div.row", h("span.small.muted", `Works until ${fmt.dateTime(inv.expires_at)}${inv.uses ? `, used ${inv.uses} time${inv.uses === 1 ? "" : "s"}` : ""}.`), h("span.spacer"),
        h("button.btn.ghost", { onclick: () => copy(inv.code, "Code") }, "Copy code"),
        h("button.btn.danger", {
          onclick: async () => {
            await api.del(`/api/groups/${gid}/invites/${inv.code}`);
            toast("Invite turned off");
            dlg.close();
          },
        }, "Turn off this invite")));
  }
  return { el: dlg, open };
}

// ------------------------------------------------------------------ sharing dialog
function sharingDialog(gid, g, onSaved) {
  const body = h("div.stack");
  const dlg = h("dialog", { "aria-labelledby": "share-title" },
    h("div.stack",
      h("div.card-head", h("h2", { id: "share-title", style: { fontSize: "18px" } }, `What ${g.name} can see`),
        h("button.btn.ghost", { onclick: () => dlg.close(), "aria-label": "Close" }, "✕")),
      body));

  async function open() {
    const s = await api.get(`/api/groups/${gid}/sharing`);
    const levels = { ...s.levels };
    const rows = SHARE_ROWS.map(([cat, label, hint]) => {
      const btns = LEVELS.map(([lv, l]) => h("button", {
        type: "button", "aria-pressed": String(levels[cat] === lv),
        onclick: () => { levels[cat] = lv; btns.forEach((b, i) => b.setAttribute("aria-pressed", String(LEVELS[i][0] === lv))); },
      }, l));
      return [h("div", h("strong", label), h("span.hint", hint)), h("div.seg", { role: "group", "aria-label": label }, btns)];
    });
    const paused = !!s.paused_until;
    mount(body,
      s.tracked
        ? [
            h("p.muted.small", "Nobody here ever sees your numbers, only words like “sleeping less than usual”. “More detail” adds which area and how strong."),
            h("div.share-grid", rows),
            h("div.row", { style: { marginTop: "8px" } },
              h("button.btn.secondary", {
                onclick: async () => {
                  await api.post("/me/pause", { hours: paused ? 0 : 24 });
                  toast(paused ? "Sharing is back on" : "Sharing paused for 24 hours in all groups");
                  dlg.close();
                  onSaved();
                },
              }, paused ? "Resume sharing" : "Pause all sharing for 24 h"),
              h("span.spacer"),
              h("button.btn", {
                onclick: async () => {
                  await api.put(`/api/groups/${gid}/sharing`, { levels });
                  toast("Sharing updated");
                  dlg.close();
                  onSaved();
                },
              }, "Save")),
            paused ? h("p.small.muted", `Paused until ${fmt.dateTime(s.paused_until)}.`) : null,
          ]
        : h("p.muted", "This group is about someone else, so your own data isn't shared here."));
    dlg.showModal();
  }
  return { el: dlg, open };
}
