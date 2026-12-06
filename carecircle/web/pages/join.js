import { api } from "../lib/api.js";
import { h, icons, mount, pendingInvite, toast } from "../lib/ui.js";

export async function joinPage(el, { params, go }) {
  const code = params.code;
  let inv;
  try {
    inv = await api.get(`/api/invites/${encodeURIComponent(code)}`);
  } catch (e) {
    pendingInvite.clear();
    mount(el, h("div.card.empty", h("h1", "Invite not found"), h("p", e.message), h("a.btn", { href: "#/groups" }, "Go to groups")));
    return;
  }
  pendingInvite.clear();
  if (inv.already_member) return go(`/groups/${inv.group.id}`);

  const care = inv.group.kind === "care";
  mount(el, h("div.setup", h("div.card.empty",
    h("span", { html: icons.people, style: { color: "var(--accent)" } }),
    h("h1", `Join ${inv.group.name}?`),
    h("p", `${inv.invited_by} invited you. ${inv.group.member_count} ${inv.group.member_count === 1 ? "person is" : "people are"} in it.`),
    h("p.small", care
      ? `This group is about ${inv.invited_by}. You'll see what they choose to share and can check in on them. Your own data isn't shared here.`
      : "To start, the group only sees a one-word summary of how you're doing (no numbers). You can change what you share or pause it any time."),
    h("div.row", { style: { justifyContent: "center" } },
      h("a.btn.ghost", { href: "#/groups" }, "Not now"),
      h("button.btn", {
        onclick: async (e) => {
          e.currentTarget.disabled = true;
          const r = await api.post(`/api/invites/${encodeURIComponent(code)}/accept`);
          toast(`You joined ${inv.group.name}`);
          go(`/groups/${r.group_id}`);
        },
      }, "Join group")))));
}
