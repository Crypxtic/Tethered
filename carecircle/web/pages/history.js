import { api } from "../lib/api.js";
import { fmt, h, METRIC, mount } from "../lib/ui.js";

const FILTERS = [["all", "Everything"], ["status", "Status updates"], ["nudges", "Nudges"], ["groups", "Groups"], ["views", "Who looked"]];
const ICON = {
  status: "◐", member_status: "◑", nudge_sent: "↗", nudge_received: "↙", group_created: "＋", group_joined: "→",
  member_joined: "＋", group_left: "←", invite_created: "✉", sharing_changed: "⚙", viewed: "👁",
};
const STATE_LABEL = { steady: "Doing steady", off: "A bit off", rough: "Rough stretch" };

export async function historyPage(el, { query, go }) {
  const kind = FILTERS.some(([k]) => k === query.get("kind")) ? query.get("kind") : "all";
  const items = await api.get(`/api/activity?kind=${kind}&limit=200`);

  const seg = h("div.seg", { role: "group", "aria-label": "Show" }, FILTERS.map(([k, l]) =>
    h("button", { type: "button", "aria-pressed": String(k === kind), onclick: () => go(k === "all" ? "/history" : `/history?kind=${k}`) }, l)));

  const body = h("section.card");
  if (!items.length) {
    body.append(h("p.muted", "Nothing here yet. Status changes, nudges and group activity will show up as they happen."));
  } else {
    let day = null, list = null;
    for (const it of items) {
      const d = fmt.dayKey(it.at);
      if (d !== day) {
        day = d;
        body.append(h("h3.day-head", fmt.dayLabel(it.at)));
        list = h("ol.timeline");
        body.append(list);
      }
      list.append(row(it));
    }
  }

  mount(el,
    h("div.page-head",
      h("div", h("h1", "History"), h("p.muted", "Every status update, nudge and group event, so you can look back. Only you can see this page.")),
      seg),
    body);
}

function row(it) {
  const ctx = [];
  if (it.group) ctx.push(it.group);
  const main = h("div",
    h("div.sum", it.kind === "status" ? h("strong", `Your status: ${STATE_LABEL[it.detail?.state] || it.summary}`) : it.summary),
    ctx.length ? h("div.ctx", it.group_id ? h("a", { href: `#/groups/${it.group_id}` }, it.group) : it.group) : null);

  if (it.kind === "status" && it.detail) {
    const d = it.detail;
    const base = d.baseline || {};
    main.append(h("details",
      h("summary", "Why"),
      d.notes?.length ? h("ul", d.notes.map((n) => h("li", n))) : h("p.muted", "Nothing stood out compared with your usual."),
      d.previous ? h("p.small.muted", `Before this: ${STATE_LABEL[d.previous] || d.previous}.`) : null,
      h("p.small", h("strong", `Your usual at the time (${fmt.day(d.day)})`)),
      h("table.base-table", h("tbody", Object.entries(METRIC).map(([k, m]) => {
        const b = base[k];
        return h("tr", h("td", m.label), h("td", b?.value != null ? m.show(b.value) : "–"), h("td", b?.why || ""));
      })))));
  }
  return h("li",
    h("time", { datetime: it.at }, fmt.time(it.at)),
    h("span.k", { "aria-hidden": "true" }, ICON[it.kind] || "•"),
    main);
}
