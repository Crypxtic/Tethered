// Small DOM helpers. `h("div.card", {onclick}, child, ...)` builds elements;
// strings become text nodes, so user data is never parsed as HTML.

export function h(tag, attrs, ...children) {
  const [name, ...classes] = tag.split(".");
  const el = document.createElement(name || "div");
  if (classes.length) el.className = classes.join(" ");
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
    children.unshift(attrs);
    attrs = null;
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className += (el.className ? " " : "") + v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k === "html") el.innerHTML = v; // only for trusted, static markup (icons)
    else el.setAttribute(k, v === true ? "" : v);
  }
  append(el, children);
  return el;
}

export function append(el, ...rest) {
  const children = rest.length === 1 && Array.isArray(rest[0]) ? rest[0] : rest;
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
}

export function mount(target, ...children) {
  target.replaceChildren();
  append(target, children);
}

export function toast(msg, kind = "") {
  const t = h("div.toast", { class: kind, role: kind === "error" ? "alert" : "status" }, msg);
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), 4200);
}

// ---------- formatting
export const fmt = {
  int: (n) => (n == null ? "–" : Math.round(n).toLocaleString()),
  hm: (min) => {
    if (min == null) return "–";
    const h = Math.floor(min / 60), m = Math.round(min % 60);
    return `${h}h ${String(m).padStart(2, "0")}m`;
  },
  // "23:30" (someone's local clock time) → "11:30 PM" in the viewer's style
  clock: (hhmm) => {
    if (!hhmm) return "–";
    const [hh, mm] = hhmm.split(":").map(Number);
    return new Date(2000, 0, 1, hh, mm).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  },
  hours: (min) => (min == null ? "–" : (min / 60).toFixed(1)),
  day: (iso) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }),
  shortDay: (iso) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, { month: "numeric", day: "numeric" }),
  weekday: (iso) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, { weekday: "narrow" }),
  time: (iso) => (iso ? new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : "–"),
  dateTime: (iso) => (iso ? new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "–"),
  dayKey: (iso) => new Date(iso).toLocaleDateString("en-CA"),
  dayLabel: (iso) => {
    const d = new Date(iso), today = new Date(), y = new Date(Date.now() - 864e5);
    if (d.toDateString() === today.toDateString()) return "Today";
    if (d.toDateString() === y.toDateString()) return "Yesterday";
    return d.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });
  },
  ago: (iso) => {
    if (!iso) return "never";
    const s = (Date.now() - new Date(iso).getTime()) / 1000;
    if (s < 90) return "just now";
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    return `${Math.round(s / 86400)} days ago`;
  },
};

// ---------- time zones
export const tzTools = {
  detect: () => Intl.DateTimeFormat().resolvedOptions().timeZone,
  all: () => {
    const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
    return zones.includes("UTC") ? zones : ["UTC", ...zones];
  },
  // their wall-clock time right now, e.g. "9:41 PM"
  clock: (tz) => {
    try { return new Date().toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZone: tz }); }
    catch { return null; }
  },
  offsetMin: (tz, at = new Date()) => {
    const wall = (z) => { const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: z, hourCycle: "h23",
      year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" }).formatToParts(at).map((x) => [x.type, x.value]));
      return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute); };
    return Math.round((wall(tz) - wall(tzTools.detect())) / 60000);
  },
  // "3 h ahead of you" / "same time as you"
  vsYou: (tz) => {
    try {
      const d = tzTools.offsetMin(tz);
      if (!d) return "same time as you";
      const a = Math.abs(d), hh = Math.floor(a / 60), mm = a % 60;
      return `${hh ? `${hh} h` : ""}${hh && mm ? " " : ""}${mm ? `${mm} min` : ""} ${d > 0 ? "ahead of" : "behind"} you`;
    } catch { return null; }
  },
};

// When the band last uploaded, with a freshness colour: ≤1 h fresh, ≤6 h ok, older stale.
export function syncChip(iso, { tz, who } = {}) {
  const prefix = who ? `${who}'s band` : "Band";
  if (!iso) return h("span.sync-chip.stale", { title: "No upload time reported yet" }, `${prefix}: no sync yet`);
  const hrs = (Date.now() - new Date(iso).getTime()) / 36e5;
  const level = hrs <= 1 ? "fresh" : hrs <= 6 ? "ok" : "stale";
  let exact;
  try { exact = new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: tz || undefined, timeZoneName: "short" }); }
  catch { exact = new Date(iso).toLocaleString(); }
  return h("span.sync-chip", { class: level, title: `Last upload ${exact}` },
    h("i", { "aria-hidden": "true" }), `${prefix} updated ${fmt.ago(iso)}`, h("span.sync-exact", ` · ${exact}`));
}

export function initials(name = "") {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";
}

// How each baseline metric reads to a person.
export const METRIC = {
  sleep_min: { label: "Sleep", show: (v) => fmt.hm(v) },
  resting_hr: { label: "Resting heart rate", show: (v) => `${Math.round(v)} bpm` },
  resting_hrv: { label: "HRV", show: (v) => `${Math.round(v)} ms` },
  steps: { label: "Steps", show: (v) => fmt.int(v) },
  bed_hour: {
    label: "Bedtime",
    show: (v) => {
      const h = ((v % 24) + 24) % 24, hh = Math.floor(h), mm = Math.round((h - hh) * 60);
      const d = new Date(2000, 0, 1, hh, mm);
      return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
    },
  },
};

// An invite opened while signed out is remembered until setup is done.
export const pendingInvite = {
  get: () => sessionStorage.getItem("pendingInvite"),
  set: (c) => sessionStorage.setItem("pendingInvite", c),
  clear: () => sessionStorage.removeItem("pendingInvite"),
};

export const icons = {
  bell: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20a2 2 0 0 0 4 0"/></svg>`,
  people: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.5 3.4-5.5 6.5-5.5s5.7 2 6.5 5.5"/><circle cx="17" cy="9" r="2.5"/><path d="M17 14.5c2.3 0 4 1.5 4.6 4"/></svg>`,
  logo: `<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="11" cy="16" r="7" fill="none" stroke="var(--accent)" stroke-width="3"/><circle cx="21" cy="16" r="7" fill="none" stroke="var(--series-1)" stroke-width="3"/></svg>`,
  band: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="4"/><path d="M9 6V2h6v4M9 18v4h6v-4M12 9.5v3l1.8 1.2"/></svg>`,
  play: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="M8 5.5v13l10-6.5z"/></svg>`,
  check: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="var(--good)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>`,
};
