import { api, ApiError } from "../lib/api.js";
import { barChart, esc, lineChart, segmentBar, sparkline } from "../lib/charts.js";
import { fmt, h, METRIC, mount, syncChip } from "../lib/ui.js";

const STATE = {
  steady: { cls: "good", icon: "✓", label: "Steady" },
  off: { cls: "warning", icon: "!", label: "A bit off" },
  rough: { cls: "serious", icon: "!", label: "Rough stretch" },
};
const SEV = { 1: { cls: "warning", icon: "!", label: "Worth noticing" }, 2: { cls: "serious", icon: "!", label: "Take it easy" } };

const status = (s) => h("span.status", { class: s.cls }, h("span.dot", { "aria-hidden": "true" }, s.icon), s.label);

function tile(label, value, unit, sub, series, color) {
  return h("div.card.tile",
    h("span.label", label),
    h("span.value.tnum", value ?? "–", value != null && unit ? h("span.unit", unit) : null),
    h("span.delta", sub || " "),
    series ? sparkline(series, { color }) : null);
}

// compare with the server's baseline (history + health profile)
function vsUsual(today, b, unit) {
  if (today == null || !b || b.value == null) return null;
  const d = Math.round(today - b.value);
  if (b.source === "profile") return `Expected ~${Math.round(b.value)}${unit}`;
  if (Math.abs(d) < 1) return "Same as usual";
  const word = d > 0 ? "above" : "below";
  return `${Math.abs(d).toLocaleString()}${unit} ${word} your usual`;
}

export async function dashboardPage(el, { session, go }) {
  mount(el, h("div.page-head", h("div", h("h1", "Loading your dashboard…"))), h("div.kpis", [1, 2, 3, 4].map(() => h("div.skeleton"))));
  let d;
  try {
    d = await api.get("/api/dashboard");
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      mount(el, h("div.card.empty", h("h1", "Reconnect your band"), h("p", e.message),
        h("a.btn", { href: "#/profile" }, "Go to Health & band")));
      return;
    }
    throw e;
  }
  if (!d.linked) {
    mount(el, h("div.card.empty", h("h1", "No band linked"),
      h("p", "Link a Sensor Bio band to see your own sleep, heart and activity here. Without one you can still be part of groups and look out for others."),
      h("div.row", { style: { justifyContent: "center" } },
        h("a.btn.secondary", { href: "#/groups" }, "Go to groups"),
        h("a.btn", { href: "#/profile" }, "Link a band"))));
    return;
  }

  const days = d.days;
  const col = (k) => days.map((r) => r[k]);
  const name = session.me.name.split(" ")[0];
  const overall = STATE[d.overall.state] || STATE.steady;

  // ---------- header + overall
  const head = h("div.page-head",
    h("div",
      h("h1", `Hi, ${name}!`),
      h("p.muted", `${fmt.day(d.as_of)} · ${d.device.type}${d.device.battery != null ? ` · battery ${d.device.battery}%` : ""}`),
      h("p", syncChip(d.device.last_upload, { tz: session.me.settings?.tz }), d.source === "demo" ? h("span.small.muted", " (recorded demo data)") : null)),
    h("button.btn.secondary", { onclick: () => dashboardPage(el, { session, go }) }, "Refresh"));

  const banner = d.note ? h("div.banner", d.note, h("a.link-btn", { href: "#/profile" }, "Connect my band →")) : null;

  // ---------- KPI row
  const sleep = d.sleep;
  const kpis = h("div.kpis",
    tile("Sleep score", d.scores.sleep, null, sleep ? `${fmt.hm(sleep.asleep_min)} asleep` : "No sleep recorded", col("sleep_score")),
    tile("Recovery", d.scores.recovery, null, null, col("recovery_score")),
    tile("Resting heart rate", d.vitals.resting_hr, "bpm", vsUsual(d.vitals.resting_hr, d.baseline.resting_hr, " bpm"), col("resting_hr")),
    tile("HRV", d.vitals.hrv, "ms", vsUsual(d.vitals.hrv, d.baseline.resting_hrv, " ms"), col("resting_hrv")),
  );

  // ---------- how you're doing (signals)
  const notes = d.signals.length
    ? h("ul.notes", d.signals.map((s) => h("li", status(SEV[s.severity] || SEV[1]), h("p", s.text))))
    : h("p.muted", "Nothing stands out compared with your usual. Nice and steady.");
  const overallCard = h("section.card.stack",
    h("div.card-head", h("h2", "How you're doing"), status(overall)),
    h("p.hero-state", d.overall.text),
    notes,
    h("p.small.muted", "Compared with your usual (below). These are wellness patterns, not medical advice."));

  // ---------- baseline: what "usual" means for this person
  const SRC = { personal: "Yours", blended: "Learning", profile: "Expected", learning: "Not yet" };
  const baseCard = h("section.card.stack",
    h("div.card-head", h("h2", "Your usual"), h("a.small", { href: "#/history?kind=status" }, "Status history")),
    h("table.base-table", h("tbody", Object.entries(METRIC).map(([k, m]) => {
      const b = d.baseline[k];
      return h("tr",
        h("td", m.label),
        h("td", b?.value != null ? m.show(b.value) : "–"),
        h("td", h("span.pill", { title: b?.why || "" }, SRC[b?.source] || "–"), " ", b?.why || ""));
    }))),
    d.bio && (d.bio.bmi || d.bio.max_hr) ? h("p.small", `For your body: ${[
      d.bio.sleep_need && `sleep target ${fmt.hm(d.bio.sleep_need.value)} (${d.bio.sleep_need.why})`,
      d.bio.resting_hr && `expected resting heart rate ~${Math.round(d.bio.resting_hr.value)} bpm (${d.bio.resting_hr.why})`,
      d.bio.max_hr && `estimated max heart rate ${d.bio.max_hr} bpm`].filter(Boolean).join("; ")}.`) : null,
    h("p.small.muted", `Built from ${d.history_days} day${d.history_days === 1 ? "" : "s"} of your data, plus your health information while there isn't much history yet. `,
      h("a", { href: "#/profile" }, "Update health information")));

  // ---------- today: steps + vitals
  const isToday = d.as_of === new Date().toLocaleDateString("en-CA");
  const stepsToday = d.today.steps;
  const pct = stepsToday != null ? Math.min(100, Math.round((stepsToday / d.goals.steps) * 100)) : 0;
  const todayCard = h("section.card.stack",
    h("div.card-head", h("h2", isToday ? "Today so far" : fmt.day(d.as_of))),
    h("div",
      h("span.label", "Steps"),
      h("div.tile", { style: { padding: 0 } }, h("span.value.tnum", fmt.int(stepsToday), h("span.unit", `/ ${fmt.int(d.goals.steps)}`))),
      h("div.progress", { role: "progressbar", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100, "aria-label": "Steps toward goal" }, h("span", { style: { width: pct + "%" } }))),
    h("dl.facts",
      h("dt", "Heart rate"), h("dd", d.vitals.heart_rate != null ? `${d.vitals.heart_rate} bpm · ${fmt.time(d.vitals.heart_rate_at)}` : "–"),
      h("dt", "Activity score"), h("dd", d.scores.activity ?? "–"),
      d.vitals.spo2 != null && [h("dt", "Blood oxygen (night)"), h("dd", `${d.vitals.spo2}%`)],
      d.vitals.resp_rate != null && [h("dt", "Breathing rate (night)"), h("dd", `${d.vitals.resp_rate} /min`)]));

  // ---------- last night
  const nightCard = h("section.card");
  if (sleep) {
    nightCard.append(
      h("div.card-head", h("h2", "Last night"), h("span.sub", `${fmt.time(sleep.start)} – ${fmt.time(sleep.end)}`)),
      h("div.tile", { style: { padding: "0 0 12px" } },
        h("span.value.tnum", fmt.hm(sleep.asleep_min)),
        h("span.delta", `Goal ${fmt.hm(d.goals.sleep_min)}${sleep.efficiency ? ` · ${sleep.efficiency}% efficiency` : ""}`)));
    const segs = [
      { label: "Deep", value: sleep.deep_min, color: "var(--series-1)" },
      { label: "REM", value: sleep.rem_min, color: "var(--series-2)" },
      { label: "Light", value: sleep.light_min, color: "var(--series-3)" },
      { label: "Awake", value: sleep.awake_min, color: "var(--series-4)" },
    ];
    segmentBar(nightCard, segs, { format: fmt.hm, ariaLabel: "Sleep stages last night" });
    nightCard.append(h("div.legend", segs.map((s) => h("span", h("i", { style: { background: s.color } }), `${s.label} ${fmt.hm(s.value)}`))));
  } else {
    nightCard.append(h("div.card-head", h("h2", "Last night")), h("p.muted", "No sleep recorded last night."));
  }

  // ---------- trends
  const label = (r) => fmt.shortDay(r.date);
  const trendHead = (title, sub) => h("div.card-head", h("h2", title), h("span.sub", sub));
  const sleepCard = h("section.card", trendHead("Sleep", `Last ${days.length} nights, hours asleep`));
  barChart(sleepCard, days.map((r) => ({
    label: label(r), value: r.sleep_min != null ? r.sleep_min / 60 : null,
    tip: `<b>${esc(fmt.day(r.date))}</b><br>${r.sleep_min != null ? esc(fmt.hm(r.sleep_min)) + " asleep" : "No data"}${r.sleep_score != null ? `<br>Score ${r.sleep_score}` : ""}`,
  })), { goal: d.goals.sleep_min / 60, goalLabel: `Goal ${fmt.hm(d.goals.sleep_min)}`, format: (v) => v.toFixed(1) + " h", axisFormat: (v) => Math.round(v) + "h", ariaLabel: "Hours of sleep per night" });

  const stepsCard = h("section.card", trendHead("Steps", `Last ${days.length} days`));
  barChart(stepsCard, days.map((r) => ({
    label: label(r), value: r.steps,
    tip: `<b>${esc(fmt.day(r.date))}</b><br>${r.steps != null ? esc(fmt.int(r.steps)) + " steps" : "No data"}${r.date === d.as_of ? " (so far)" : ""}`,
  })), { goal: d.goals.steps, goalLabel: `Goal ${fmt.int(d.goals.steps)}`, format: fmt.int, axisFormat: (v) => (v >= 1000 ? +(v / 1000).toFixed(1) + "k" : v), ariaLabel: "Steps per day" });

  const rhrCard = h("section.card", trendHead("Resting heart rate", "bpm, overnight"));
  lineChart(rhrCard, days.map((r) => ({ label: label(r), tipLabel: fmt.day(r.date), value: r.resting_hr })), { format: (v) => `${v} bpm`, ariaLabel: "Resting heart rate per night" });
  const hrvCard = h("section.card", trendHead("Heart rate variability", "ms, overnight"));
  lineChart(hrvCard, days.map((r) => ({ label: label(r), tipLabel: fmt.day(r.date), value: r.resting_hrv })), { format: (v) => `${v} ms`, ariaLabel: "Overnight HRV per night" });

  // ---------- table view of the same data
  const table = h("div.table-wrap", { hidden: true }, h("table.data",
    h("thead", h("tr", ["Day", "Steps", "Sleep", "Sleep score", "Recovery", "Resting HR", "HRV"].map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", [...days].reverse().map((r) => h("tr",
      h("td", fmt.day(r.date)), h("td", fmt.int(r.steps)), h("td", fmt.hm(r.sleep_min)), h("td", r.sleep_score ?? "–"),
      h("td", r.recovery_score ?? "–"), h("td", r.resting_hr ?? "–"), h("td", r.resting_hrv ?? "–"))))));
  const toggle = h("button.btn.ghost", {
    "aria-expanded": "false",
    onclick: () => {
      table.hidden = !table.hidden;
      toggle.setAttribute("aria-expanded", String(!table.hidden));
      toggle.textContent = table.hidden ? "Show as table" : "Hide table";
    },
  }, "Show as table");

  // ---------- right now (live status + bedtime), filled in when it arrives
  const nowCard = h("section.card.stack", h("div.card-head", h("h2", "Right now")), h("p.muted", "Checking…"));
  api.get("/api/me/now").then((n) => mount(nowCard, ...rightNow(n))).catch(() => nowCard.remove());

  mount(el,
    head, banner, kpis,
    h("div.grid.cols-3", { style: { marginBottom: "16px" } }, h("div.stack", overallCard, baseCard), h("div.stack", nowCard, todayCard)),
    h("div.grid.cols-2", { style: { marginBottom: "16px" } }, nightCard, sleepCard),
    h("div.grid.cols-2", { style: { marginBottom: "16px" } }, rhrCard, hrvCard),
    h("div.grid", { style: { marginBottom: "16px" } }, stepsCard),
    h("section.card", h("div.card-head", h("h2", "All days"), toggle), table));
}

function rightNow(n) {
  const out = [h("div.card-head", h("h2", "Right now"), h("a.small", { href: "#/groups" }, "What groups see"))];
  const p = n.presence;
  if (p) {
    out.push(h("p.presence", { class: p.status },
      h("span.emoji", { "aria-hidden": "true" }, p.emoji), h("strong", p.label),
      p.detail ? h("span.muted", ` · ${p.detail}`) : null));
    if (p.inferred) out.push(h("p.small.muted", "Estimated from your usual sleep hours and no recent movement. Your band's data arrives when your phone syncs."));
    if (p.replayed_at) out.push(h("p.small.muted", "Demo band: replaying the recording at this time of day."));
  }
  const b = n.bedtime;
  if (b) {
    const mins = b.minutes_from_bedtime;
    const when = mins < 0 ? `in ${fmt.hm(-mins)}` : mins <= 180 ? `${fmt.hm(mins)} ago` : null;
    out.push(h("p", "🌙 Usual bedtime ", h("strong", fmt.clock(b.usual_time)), when ? h("span.muted", ` · ${when}`) : null));
    out.push(h("p.small.muted", b.source === "personal"
      ? "From your recent nights."
      : "A default until your band has a few nights of sleep."));
  }
  const bat = n.battery;
  if (bat) {
    const how = { band: "reported by your band", battery: "from the battery level rising between syncs",
      steps: "from the battery level", sensors: "estimated: the band was still and cold, like on a charger" }[bat.how] || "";
    out.push(bat.charging
      ? h("p", "🔌 ", h("strong", `Charging · ${bat.level}%${bat.estimated ? " (est.)" : ""}`),
        h("span.muted", bat.since ? ` · started ${fmt.ago(bat.since)}` : null))
      : h("p", bat.low ? "🪫 " : "🔋 ", h("strong", `Battery ${bat.level}%${bat.estimated ? " (est.)" : ""}`),
        bat.low ? h("span.muted", " · time to charge") : null));
    out.push(h("p.small.muted", bat.charging
      ? `Charging ${how}. Time on the charger isn't counted as sitting or as data.`
      : bat.estimated ? "Estimated from when the band looked like it was charging." : `As of ${fmt.ago(bat.at)}.`));
  }
  const mv = n.movement;
  if (mv && p?.status !== "asleep" && !bat?.charging) {
    const synced = `last sync ${fmt.ago(mv.last_sync)}`;
    out.push(mv.sitting
      ? h("p", "🪑 ", h("strong", `Sitting for ${fmt.hm(mv.still_min)}`), h("span.muted", ` · no new steps across syncs`))
      : h("p", "👟 ", h("strong", `${fmt.int(mv.steps_today)} steps today`),
        h("span.muted", mv.still_min > 0 ? ` · no new steps in ${mv.still_min} min` : null)));
    out.push(h("p.small.muted", `Checked from your band's syncs (${synced}).`));
  }
  const r = n.reminders || {};
  const on = [["bedtime_reminder", "wind-down"], ["move_reminder", "move"], ["water_reminder", "water"], ["battery_reminder", "battery"]]
    .filter(([k]) => r[k]).map(([, l]) => l);
  out.push(h("p.small.muted", on.length ? `Reminders on: ${on.join(", ")}. ` : "Reminders are off. ",
    h("a", { href: "#/profile" }, "Change")));
  return out;
}
