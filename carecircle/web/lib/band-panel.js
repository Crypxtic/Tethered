// Link / relink / unlink the band. Used in setup and on the profile page.
import { api } from "./api.js";
import { h, icons, fmt, toast } from "./ui.js";

const ERRORS = {
  denied: "Sensor Bio access wasn't approved, so nothing was linked.",
  state: "That link attempt expired. Please try again.",
  exchange: "Sensor Bio didn't accept the sign-in. Please try again.",
};

export function bandPanel({ me, query, onChange }) {
  const link = me.band;
  const box = h("div.stack");
  if (query?.get("error")) box.append(h("p.field-error", { role: "alert" }, ERRORS[query.get("error")] || "Linking failed."));

  if (link) {
    const live = link.provider === "sensorbio";
    box.append(h("div.linked-banner",
      h("span", { html: icons.check }),
      h("div",
        h("strong", live ? (link.auth_mode === "org" ? "Sensor Bio band linked through your organization" : "Sensor Bio band linked") : "Demo band linked"),
        h("p.small.muted", live
          ? `Last synced ${fmt.ago(link.last_synced_at)}.`
          : "Using a recorded Sensor Bio week so you can explore. Switch to your own band any time.")),
      h("span.spacer"),
      unlinkControl()));
    if (link.status === "needs_relink" && link.auth_mode !== "org") {
      box.append(h("div.banner", "Your Sensor Bio connection expired.", h("button.btn", { onclick: connect }, "Reconnect")));
    }
  }

  // Two-step inline confirm: native confirm() is blocked in some embedded browsers.
  function unlinkControl() {
    const wrap = h("span.row", { style: { gap: "8px", flexWrap: "nowrap" } });
    const idle = () => wrap.replaceChildren(h("button.btn.danger", { type: "button", onclick: ask }, "Unlink"));
    const ask = () => wrap.replaceChildren(
      h("span.small.muted", "Unlink this band?"),
      h("button.btn.danger", { type: "button", onclick: doIt }, "Yes, unlink"),
      h("button.btn.ghost", { type: "button", onclick: idle }, "Cancel"));
    async function doIt(e) {
      e.currentTarget.disabled = true;
      try {
        await api.del("/api/band");
        toast("Band unlinked");
        onChange?.();
      } catch (ex) {
        toast(ex.message, "error");
        idle();
      }
    }
    idle();
    return wrap;
  }

  async function connect(e) {
    e.currentTarget.disabled = true;
    try {
      const { url } = await api.post("/api/band/connect");
      location.assign(url);
    } catch (ex) {
      toast(ex.message, "error");
      e.currentTarget.disabled = false;
    }
  }

  if (!link || link.provider === "demo") {
    box.append(h("div.option",
      h("span.icon", { html: icons.band }),
      h("div",
        h("h3", "Connect your Sensor Bio band"),
        h("p", me.sensorbio_available
          ? "You'll sign in to Sensor Bio and approve access. We read your sleep, heart, activity and recovery data. Sensor Bio shares everything or nothing, so we only ever show your data to you."
          : "Not available yet: this server still needs its Sensor Bio developer credentials (see the README).")),
      h("button.btn.act", { onclick: connect, disabled: !me.sensorbio_available }, "Connect")));
  }
  if (me.org_available && (!link || link.provider === "demo")) {
    const requested = me.org_request;
    box.append(h("div.option",
      h("span.icon", { html: icons.people }),
      h("div",
        h("h3", "Link through your organization"),
        h("p", requested
          ? "Request sent. An admin will match your account to your band, and you'll get a notification when it's linked."
          : "If your band was set up by your care team or workplace, an admin can link it for you. No Sensor Bio sign-in needed.")),
      requested
        ? h("button.btn.secondary.act", { onclick: async () => { await api.del("/api/band/org-request"); onChange?.(); } }, "Cancel request")
        : h("button.btn.secondary.act", {
          onclick: async (e) => {
            e.currentTarget.disabled = true;
            try { await api.post("/api/band/org-request"); toast("Request sent to an admin"); onChange?.(); }
            catch (ex) { toast(ex.message, "error"); e.currentTarget.disabled = false; }
          },
        }, "Ask an admin")));
  }
  if (!link || link.provider === "demo") {
    // recorded datasets: the original demo week plus any imported under data/private
    const pick = h("select", { "aria-label": "Recorded data to use" });
    const current = link?.external_id || "default";
    const row = h("div.option",
      h("span.icon", { html: icons.play }),
      h("div",
        h("h3", link ? "Recorded data" : "Try it with a demo band"),
        h("p", link
          ? "Which recorded band data your demo shows. Switching starts your history fresh."
          : "No band handy? Use a real recorded week from a Sensor Bio band to look around. You can switch later."),
        pick),
      h("button.btn.secondary.act", {
        onclick: async (e) => {
          const dataset = pick.value || "default";
          if (link && dataset === current) return toast("Already using that data");
          e.currentTarget.disabled = true;
          try {
            await api.post("/api/band/demo", { dataset });
            toast(link ? "Switched recorded data" : "Demo band linked");
            onChange?.();
          } catch (ex) { toast(ex.message, "error"); e.currentTarget.disabled = false; }
        },
      }, link ? "Switch" : "Use demo"));
    pick.hidden = true;
    box.append(row);
    api.get("/api/band").then(({ datasets = [] }) => {
      if (datasets.length < 2) { if (link) row.remove(); return; }
      pick.replaceChildren(...datasets.map((d) => h("option", { value: d.name, selected: d.name === current },
        d.days ? `${d.label} (${d.days} days)` : d.label)));
      pick.hidden = false;
    }).catch(() => { if (link) row.remove(); });
  }
  return box;
}
