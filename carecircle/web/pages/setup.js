import { api } from "../lib/api.js";
import { bandPanel } from "../lib/band-panel.js";
import { profileForm } from "../lib/profile-form.js";
import { h, mount, pendingInvite, toast } from "../lib/ui.js";

const STEPS = [
  { id: "band", label: "1. Link your band" },
  { id: "profile", label: "2. Health information" },
  { id: "done", label: "3. All set" },
];

export async function setupPage(el, { params, query, session, go }) {
  const step = STEPS.find((s) => s.id === params.step) ? params.step : "band";
  const me = await session.refresh();
  const idx = STEPS.findIndex((s) => s.id === step);

  const steps = h("ol.steps", STEPS.map((s, i) =>
    h("li", { "data-state": i < idx ? "done" : i === idx ? "current" : "todo", "aria-current": i === idx ? "step" : null }, s.label)));
  const wrap = h("div.setup", steps);
  mount(el, wrap);

  if (step === "band") {
    if (query.get("linked")) toast("Sensor Bio band linked");
    wrap.append(
      h("div.page-head", h("div",
        h("h1", `Hi ${me.name.split(" ")[0]}, let's link your band`),
        h("p.muted", "Your dashboard fills in from your Sensor Bio band."))),
      bandPanel({ me, query, onChange: () => setupPage(el, { params, query: new URLSearchParams(), session, go }) }),
      h("div.row", { style: { marginTop: "24px" } },
        me.band ? null : h("button.btn.ghost", { onclick: () => go("/setup/profile") }, "I don't have a band"),
        h("span.spacer"),
        h("button.btn", { disabled: !me.band, onclick: () => go("/setup/profile") }, "Continue")),
      me.band ? null : h("p.small.muted", { style: { textAlign: "right", marginTop: "8px" } },
        "No band? You can still join groups to look out for friends and family, and link one later."));
  }

  if (step === "profile") {
    wrap.append(
      h("div.page-head", h("div",
        h("h1", "A little about you"),
        h("p.muted", "This helps us read your numbers in context. All optional, private to you, and editable later."))),
      await profileForm({
        submitLabel: "Save and continue",
        onSaved: () => go("/setup/done"),
      }),
      h("div.row", { style: { marginTop: "8px" } },
        h("button.btn.ghost", { onclick: () => go("/setup/band") }, "← Back"),
        h("span.spacer"),
        h("button.btn.ghost", { onclick: () => go("/setup/done") }, "Skip for now")));
  }

  if (step === "done") {
    wrap.append(h("div.card.empty",
      h("h1", "You're all set"),
      h("p", !me.band
        ? "You can join or start a group now, and link a band later from Health & band."
        : me.band.provider === "demo"
          ? "Your dashboard is showing the demo band. Connect your own Sensor Bio band from Health & band whenever you're ready."
          : "Your dashboard will keep itself up to date as your band syncs."),
      h("button.btn", {
        onclick: async () => {
          session.me = await api.post("/api/onboarding/complete");
          const code = pendingInvite.get();
          go(code ? `/join/${encodeURIComponent(code)}` : me.band ? "/dashboard" : "/groups");
        },
      }, pendingInvite.get() ? "Continue to your invite" : me.band ? "Go to my dashboard" : "Go to groups")));
  }
}
