import { api } from "../lib/api.js";
import { h, icons, initials, mount, toast } from "../lib/ui.js";

const KIND = {
  peer: { label: "Friends & family", hint: "Everyone can see what each person chooses to share." },
  care: { label: "Looking out for me", hint: "About you: others in it support you and don't share their own data." },
};

export async function groupsPage(el, { go }) {
  const groups = await api.get("/api/groups");

  // ---------- create
  let kind = "peer";
  const kindBtns = Object.entries(KIND).map(([k, v]) =>
    h("button", { type: "button", "aria-pressed": String(k === kind), onclick: () => {
      kind = k;
      kindBtns.forEach((b, i) => b.setAttribute("aria-pressed", String(Object.keys(KIND)[i] === k)));
      kindHint.textContent = KIND[k].hint;
    } }, v.label));
  const kindHint = h("span.hint", KIND[kind].hint);
  const nameIn = h("input", { id: "g-name", required: true, maxlength: 60, placeholder: "e.g. Family, Walk buddies" });
  const createErr = h("p.field-error", { role: "alert" });
  const createForm = h("form.stack", {
    onsubmit: async (e) => {
      e.preventDefault();
      createErr.textContent = "";
      if (!nameIn.value.trim()) { createErr.textContent = "Give your group a name."; return; }
      try {
        const { id } = await api.post("/api/groups", { name: nameIn.value.trim(), kind });
        toast("Group created. Invite people next.");
        go(`/groups/${id}?invite=1`);
      } catch (ex) { createErr.textContent = ex.message; }
    },
  },
    h("div.field", h("label", { for: "g-name" }, "Group name"), nameIn),
    h("div.field", h("span.label", "Kind of group"), h("div.seg", { role: "group", "aria-label": "Kind of group" }, kindBtns), kindHint),
    createErr,
    h("div.row", h("span.spacer"), h("button.btn", { type: "submit" }, "Create group")));

  // ---------- join with a code
  const codeIn = h("input", { id: "g-code", placeholder: "ABCD-2345", autocomplete: "off", style: { textTransform: "uppercase", fontFamily: "var(--mono)" } });
  const joinForm = h("form.stack", {
    onsubmit: (e) => {
      e.preventDefault();
      const c = codeIn.value.trim();
      if (c) go(`/join/${encodeURIComponent(c)}`);
    },
  },
    h("div.field", h("label", { for: "g-code" }, "Invite code"), codeIn, h("span.hint", "Or just open the invite link you were sent.")),
    h("div.row", h("span.spacer"), h("button.btn.secondary", { type: "submit" }, "Join")));

  const list = groups.length
    ? h("div.group-list", groups.map((g) => h("a.card.group-tile", { href: `#/groups/${g.id}` },
        h("div.row", h("h2", g.name), h("span.spacer"), g.unread ? h("span.pill.accent", `${g.unread} new`) : null),
        h("span.small.muted", `${KIND[g.kind]?.label || g.kind} · ${g.member_count} ${g.member_count === 1 ? "person" : "people"}`),
        h("div.avatars", g.members.slice(0, 8).map((m) => h("span.avatar", { title: m.name }, initials(m.name)))),
        g.attention.length
          ? h("span.status.warning", h("span.dot", { "aria-hidden": "true" }, "!"), `${g.attention.join(", ")} might need a check-in`)
          : null)))
    : h("div.card.empty",
        h("span", { html: icons.people, style: { color: "var(--accent)" } }),
        h("h1", { style: { fontSize: "24px" } }, "No groups yet"),
        h("p", "Make a group for the people you want to stay close to, then send them an invite link."));

  mount(el,
    h("div.page-head", h("div", h("h1", "Groups"), h("p.muted", "Check in on each other, send a nudge, and chat."))),
    list,
    h("div.grid.cols-2", { style: { marginTop: "24px" } },
      h("section.card", h("div.card-head", h("h2", "Start a group")), createForm),
      h("section.card", h("div.card-head", h("h2", "Got an invite?")), joinForm)));
}
