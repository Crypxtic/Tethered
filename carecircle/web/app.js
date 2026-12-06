// App shell: session, routing, top bar. Pages live in features (see features.js);
// this file doesn't need to change to add one.
import { api, ApiError } from "./lib/api.js";
import { fmt, h, mount, icons, initials, pendingInvite, toast } from "./lib/ui.js";
import { features } from "./features.js";

export const session = {
  me: null,
  async refresh() {
    try { this.me = await api.get("/api/me"); }
    catch (e) { if (e instanceof ApiError && e.status === 401) this.me = null; else throw e; }
    syncTimezone(this.me);
    return this.me;
  },
};

// "Bedtime" should mean the person's own evening, so tell the server where they are.
function syncTimezone(me) {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (me && tz && !me.settings?.tz_manual && me.settings?.tz !== tz) {
    me.settings = { ...me.settings, tz };
    api.post("/api/me/timezone", { tz }).catch(() => {});
  }
}

export function go(path) {
  if (location.hash === "#" + path) render();
  else location.hash = path;
}

// Collect routes from every feature. Patterns: "/setup/:step".
const routes = features.flatMap((f) =>
  Object.entries(f.routes).map(([pattern, page]) => ({ feature: f, pattern, page, ...compile(pattern) })));

function compile(pattern) {
  const keys = [];
  const re = new RegExp("^" + pattern.replace(/:(\w+)/g, (_, k) => (keys.push(k), "([^/]+)")) + "$");
  return { re, keys };
}

function match(path) {
  for (const r of routes) {
    const m = r.re.exec(path);
    if (m) return { route: r, params: Object.fromEntries(r.keys.map((k, i) => [k, decodeURIComponent(m[i + 1])])) };
  }
  return null;
}

function parseHash() {
  const raw = location.hash.replace(/^#/, "") || "/";
  const [path, qs] = raw.split("?");
  return { path, query: new URLSearchParams(qs || "") };
}

let renderSeq = 0;
async function render() {
  const seq = ++renderSeq;
  document.querySelector(".tooltip")?.setAttribute("hidden", ""); // a chart may vanish mid-hover
  const { path, query } = parseHash();
  const me = session.me;
  const main = document.getElementById("main");

  // an invite link opened before signing up is kept until setup is done
  const joinMatch = /^\/join\/([^/]+)$/.exec(path);
  if (joinMatch && (!me || !me.onboarded)) {
    pendingInvite.set(decodeURIComponent(joinMatch[1]));
    return go(me ? "/setup/band" : "/signup");
  }
  if (me && me.onboarded && pendingInvite.get() && !joinMatch) {
    return go(`/join/${encodeURIComponent(pendingInvite.get())}`);
  }

  // guards: signed out → sign in; signed in but not set up → setup
  const isPublic = path === "/signin" || path === "/signup";
  if (!me && !isPublic) return go("/signin");
  if (me && isPublic) return go(me.onboarded ? "/dashboard" : "/setup/band");
  if (me && !me.onboarded && !path.startsWith("/setup")) return go("/setup/band");
  if (me && me.onboarded && me.profile_missing?.length && path !== "/profile" && !joinMatch) {
    return go("/profile?needed=1");
  }
  if (path === "/") return go(me ? "/dashboard" : "/signin");

  const found = match(path);
  renderTopbar(me, found && found.route.feature);
  if (!found) {
    mount(main, h("div.card.empty", h("h1", "Page not found"), h("p", "That page doesn't exist."),
      h("a.btn", { href: "#/dashboard" }, "Back to dashboard")));
    return;
  }
  const view = h("div.view");
  mount(main, view);
  try {
    await found.route.page(view, { params: found.params, query, session, go });
  } catch (e) {
    if (seq !== renderSeq) return;
    if (e instanceof ApiError && e.status === 401) { session.me = null; return go("/signin"); }
    console.error(e);
    mount(view, h("div.card.empty", h("h1", "Something went wrong"), h("p", e.message),
      h("button.btn", { onclick: () => render() }, "Try again")));
  }
  if (seq === renderSeq && document.activeElement === document.body) main.focus({ preventScroll: true });
}

function renderTopbar(me, feature) {
  const bar = document.getElementById("topbar");
  bar.hidden = !me;
  if (!me) return;
  const navItems = me.onboarded ? features.filter((f) => f.nav && (!f.nav.show || f.nav.show(me))).sort((a, b) => a.nav.order - b.nav.order) : [];
  mount(bar,
    h("a.brand", { href: "#/dashboard", "aria-label": "Tethered home" }, h("span", { html: icons.logo }), "Tethered"),
    h("nav.nav", { "aria-label": "Main" }, navItems.map((f) =>
      h("a", { href: "#" + f.nav.href, "aria-current": f === feature ? "page" : null }, f.nav.label))),
    h("div.user-menu",
      me.onboarded ? bell() : null,
      h("span.name.muted.small", me.name),
      h("span.avatar", { "aria-hidden": "true" }, initials(me.name)),
      h("button.btn.ghost", {
        onclick: async () => {
          await api.post("/api/auth/logout");
          session.me = null;
          clearInterval(bellTimer);
          bellEl = null;
          toast("Signed out");
          go("/signin");
        },
      }, "Sign out")),
  );
}

// ---------- notifications bell (polls; push can replace this later)
let bellEl = null, bellTimer = null;
function bell() {
  if (bellEl) { refreshBell(); return bellEl; }
  const count = h("span.badge", { hidden: true });
  const btn = h("button", { "aria-label": "Notifications", "aria-expanded": "false", "aria-haspopup": "true" },
    h("span", { html: icons.bell }), count);
  const panel = h("div.panel", { hidden: true, role: "dialog", "aria-label": "Notifications" });
  bellEl = h("div.bell", btn, panel);
  bellEl._count = count;
  bellEl._panel = panel;

  btn.addEventListener("click", async () => {
    const open = panel.hidden;
    panel.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    if (open) await fillPanel();
  });
  document.addEventListener("click", (e) => {
    if (!bellEl.contains(e.target) && !panel.hidden) { panel.hidden = true; btn.setAttribute("aria-expanded", "false"); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !panel.hidden) { panel.hidden = true; btn.setAttribute("aria-expanded", "false"); btn.focus(); }
  });
  refreshBell();
  bellTimer = setInterval(refreshBell, 30000);
  return bellEl;
}

async function refreshBell() {
  if (!bellEl || !session.me) return;
  try {
    const { unread } = await api.get("/api/notifications?limit=1");
    bellEl._count.hidden = !unread;
    bellEl._count.textContent = unread > 9 ? "9+" : unread;
  } catch { /* offline or signed out: try later */ }
}

async function fillPanel() {
  const panel = bellEl._panel;
  const { items } = await api.get("/api/notifications?limit=30");
  mount(panel,
    h("div.panel-head", h("strong", "Notifications"),
      h("button.link-btn", { onclick: async () => { await api.post("/api/notifications/read", {}); await fillPanel(); refreshBell(); } }, "Mark all read")),
    items.length
      ? items.map((n) => h("button.notif", {
          class: n.read_at ? "" : "unread",
          onclick: async () => {
            await api.post("/api/notifications/read", { ids: [n.id] });
            panel.hidden = true;
            refreshBell();
            if (n.link) go(n.link);
          },
        }, h("strong", n.title), n.body ? h("span", n.body) : null, h("time", { datetime: n.created_at }, fmt.ago(n.created_at))))
      : h("p.muted.small", { style: { padding: "14px" } }, "You're all caught up."));
}

window.addEventListener("hashchange", render);
window.addEventListener("themechange", render); // design picker (themes.js)
(async () => {
  await session.refresh();
  render();
})();
