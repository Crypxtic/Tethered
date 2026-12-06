import { api } from "../lib/api.js";
import { h, mount, icons, pendingInvite } from "../lib/ui.js";

function hero() {
  return h("section.auth-hero",
    h("h1", "Stay close to the people who keep you going."),
    h("p", "Tethered connects to your Sensor Bio band and shows you how you're sleeping, recovering and moving, in plain words. Share just as much as you want with friends and family, nudge each other when someone seems off, and keep in touch."),
    h("div.rings", { html: icons.logo.replace('viewBox="0 0 32 32"', 'viewBox="0 0 32 32" width="220" height="140"') }));
}

function form({ title, sub, fields, submit, onSubmit, footer }) {
  const err = h("p.field-error", { role: "alert" });
  const btn = h("button.btn.block", { type: "submit" }, submit);
  const f = h("form", { novalidate: true }, fields, err, btn);
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.textContent = "";
    if (!f.reportValidity()) return;
    btn.disabled = true;
    try { await onSubmit(new FormData(f)); }
    catch (ex) { err.textContent = ex.message; }
    finally { btn.disabled = false; }
  });
  const invited = pendingInvite.get()
    ? h("div.banner", "You've been invited to a group. Sign up or sign in and we'll take you there.") : null;
  return h("section.card.auth-card", invited, h("h2", { style: { fontSize: "22px" } }, title), h("p.muted", sub), f, footer);
}

const field = (label, attrs) => {
  const id = "f-" + attrs.name;
  return h("div.field", h("label", { for: id }, label), h("input", { id, required: true, ...attrs }));
};

export async function signinPage(el, { session, go }) {
  mount(el, h("div.auth-wrap", hero(), form({
    title: "Welcome back",
    sub: "Sign in to see your dashboard.",
    submit: "Sign in",
    fields: [
      field("Email", { name: "email", type: "email", autocomplete: "email" }),
      field("Password", { name: "password", type: "password", autocomplete: "current-password" }),
    ],
    onSubmit: async (fd) => {
      session.me = await api.post("/api/auth/login", { email: fd.get("email"), password: fd.get("password") });
      go(session.me.onboarded ? "/dashboard" : "/setup/band");
    },
    footer: h("p.auth-switch", "New here? ", h("a", { href: "#/signup" }, "Create an account")),
  })));
}

export async function signupPage(el, { session, go }) {
  mount(el, h("div.auth-wrap", hero(), form({
    title: "Create your account",
    sub: "Takes a minute. Next you'll link your band.",
    submit: "Create account",
    fields: [
      field("Your name", { name: "name", autocomplete: "name", maxlength: 80 }),
      field("Email", { name: "email", type: "email", autocomplete: "email" }),
      h("div.field",
        h("label", { for: "f-password" }, "Password"),
        h("input", { id: "f-password", name: "password", type: "password", autocomplete: "new-password", minlength: 8, required: true }),
        h("span.hint", "At least 8 characters.")),
    ],
    onSubmit: async (fd) => {
      session.me = await api.post("/api/auth/signup", Object.fromEntries(fd));
      go("/setup/band");
    },
    footer: h("p.auth-switch", "Already have an account? ", h("a", { href: "#/signin" }, "Sign in")),
  })));
}
