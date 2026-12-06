import { bandPanel } from "../lib/band-panel.js";
import { profileForm } from "../lib/profile-form.js";
import { api } from "../lib/api.js";
import { h, mount, toast } from "../lib/ui.js";

export async function profilePage(el, ctx) {
  const me = await ctx.session.refresh();
  if (ctx.query.get("linked")) toast("Sensor Bio band linked");
  const rerender = () => profilePage(el, { ...ctx, query: new URLSearchParams() });
  mount(el,
    me.profile_missing?.length ? h("div.banner", `Please fill in your ${me.profile_missing.join(", ")} to keep using Tethered. It's what makes your sleep and heart-rate targets fit you.`) : null,
    h("div.page-head", h("div", h("h1", "Health & band"), h("p.muted", `Signed in as ${me.email}`))),
    h("div.stack",
      h("section.card.stack", h("div.card-head", h("h2", "Your band")), bandPanel({ me, query: ctx.query, onChange: rerender })),
      me.band ? remindersCard(me) : null,
      await profileForm({ submitLabel: "Save changes", onSaved: async () => { toast("Saved"); await ctx.session.refresh(); if (!ctx.session.me.profile_missing?.length && ctx.query.get("needed")) ctx.go("/dashboard"); } })));
}

const REMINDERS = [
  ["bedtime_reminder", "Wind-down reminder", "About 30 minutes before your usual bedtime."],
  ["move_reminder", "Move reminder", "When your band's syncs show no new steps for 30 minutes, a nudge to get up and move. Again every hour you stay put."],
  ["water_reminder", "Water reminder", "Every hour you're usually awake."],
  ["battery_reminder", "Battery reminders", "When your band is down to 20%, a reminder to charge it. When it's back at 100% on the charger, a note that it's ready to wear."],
];

function remindersCard(me) {
  return h("section.card.stack",
    h("div.card-head", h("h2", "Reminders"), h("span.sub", "Private: only you get these")),
    REMINDERS.map(([key, title, text]) => h("label.toggle-row",
      h("input", { type: "checkbox", checked: me.settings[key],
        onchange: async (e) => {
          const on = e.target.checked;
          try {
            await api.put("/api/me/settings", { [key]: on });
            me.settings[key] = on;
            toast(`${title} ${on ? "on" : "off"}`);
          } catch (ex) { e.target.checked = !on; toast(ex.message, "error"); }
        } }),
      h("span", h("strong", title), h("span.small.muted.block", text)))),
    h("p.small.muted", "None of these are sent during your usual sleep hours."));
}
