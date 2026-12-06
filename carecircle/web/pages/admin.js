// Admin: link people's bands through our Sensor Bio organization (API key).
// The admin matches an account here to an org member there.
import { api } from "../lib/api.js";
import { fmt, h, mount, toast } from "../lib/ui.js";

export async function adminPage(el, ctx) {
  if (!ctx.session.me.is_admin) {
    mount(el, h("div.card.empty", h("h1", "Admins only"), h("p", "You don't have access to this page.")));
    return;
  }
  const reqCard = h("section.card.stack");
  const linkedCard = h("section.card.stack");
  const orgCard = h("section.card.stack");
  mount(el,
    h("div.page-head", h("div", h("h1", "Organization bands"),
      h("p.muted", "Link people's Sensor Bio bands using the organization API key. Check the person and the band match: anyone can sign up with any email."))),
    h("div.stack", reqCard, orgCard, linkedCard));

  let members = [];
  async function loadOrg(q = "") {
    mount(orgCard, h("div.card-head", h("h2", "Organization members")), h("p.muted", "Loading…"));
    try {
      const r = await api.get(`/api/admin/org-users${q ? `?q=${encodeURIComponent(q)}` : ""}`);
      members = r.users;
    } catch (e) {
      mount(orgCard, h("div.card-head", h("h2", "Organization members")), h("p.field-error", e.message));
      members = [];
      loadRequests();
      return;
    }
    const search = h("input", { placeholder: "Search name or email", value: q, "aria-label": "Search organization members" });
    search.addEventListener("keydown", (e) => { if (e.key === "Enter") loadOrg(search.value.trim()); });
    mount(orgCard,
      h("div.card-head", h("h2", "Organization members"), h("span.sub", `${members.length} shown`)),
      h("div.copy-row", search, h("button.btn.secondary", { onclick: () => loadOrg(search.value.trim()) }, "Search")),
      members.length
        ? h("table.admin-table", h("thead", h("tr", h("th", "Name"), h("th", "Email"), h("th", "Linked to"))),
          h("tbody", members.map((u) => h("tr", h("td", u.name || "–"), h("td", u.email || "–"),
            h("td", u.linked_to ? u.linked_to.name : h("span.muted", "Not linked"))))))
        : h("p.muted", "No members found."));
    loadRequests();
  }

  function memberSelect(email) {
    const free = members.filter((u) => !u.linked_to);
    const sel = h("select", { "aria-label": "Organization member" },
      h("option", { value: "" }, "Choose their band…"),
      free.map((u) => h("option", { value: u.id, selected: email && u.email?.toLowerCase() === email.toLowerCase() },
        `${u.name || "Unnamed"} · ${u.email || u.id}`)));
    return sel;
  }

  async function link(userId, externalId, btn) {
    if (!externalId) { toast("Choose which band is theirs", "error"); return; }
    btn.disabled = true;
    try {
      await api.post("/api/admin/links", { user_id: userId, external_id: externalId });
      toast("Band linked");
      loadOrg();
    } catch (e) { toast(e.message, "error"); btn.disabled = false; }
  }

  async function loadRequests() {
    const r = await api.get("/api/admin/link-requests");
    mount(reqCard, h("div.card-head", h("h2", "Waiting to be linked"), h("span.sub", `${r.requests.length}`)),
      r.requests.length
        ? h("table.admin-table", h("thead", h("tr", h("th", "Person"), h("th", "Asked"), h("th", "Band"), h("th", ""))),
          h("tbody", r.requests.map((q) => {
            const sel = memberSelect(q.email);
            const btn = h("button.btn", { onclick: () => link(q.user_id, sel.value, btn) }, "Link");
            return h("tr", h("td", h("strong", q.name), h("span.small.muted.block", q.email)),
              h("td", fmt.ago(q.requested_at)), h("td", sel), h("td", btn));
          })))
        : h("p.muted", "No requests right now. People ask from Health & band → “Link through your organization”."));
    mount(linkedCard, h("div.card-head", h("h2", "Linked through the organization"), h("span.sub", `${r.linked.length}`)),
      r.linked.length
        ? h("table.admin-table", h("thead", h("tr", h("th", "Person"), h("th", "Band id"), h("th", "Linked"), h("th", ""))),
          h("tbody", r.linked.map((l) => h("tr",
            h("td", h("strong", l.name), h("span.small.muted.block", l.email || "")),
            h("td.small.muted", l.external_id), h("td", fmt.ago(l.linked_at)),
            h("td", h("button.btn.ghost", {
              onclick: async () => {
                if (!confirm(`Unlink ${l.name}'s band?`)) return;
                await api.del(`/api/admin/links/${l.user_id}`);
                toast("Unlinked");
                loadOrg();
              },
            }, "Unlink"))))))
        : h("p.muted", "Nobody yet."));
  }

  await loadOrg();
}
