// Feature registry: each feature brings its routes and (optionally) a nav item.
// To add one (groups, messages…):
//   1. create pages/<feature>.js exporting a page function: (el, ctx) => {...}
//   2. add an entry below. Nothing else in the shell needs to change.
//   A nav item can carry `show: (me) => bool` to appear only for some people.
//
// ctx = { params, query, session, go }. Pages render into `el` and can be async.
import { signinPage, signupPage } from "./pages/auth.js";
import { setupPage } from "./pages/setup.js";
import { dashboardPage } from "./pages/dashboard.js";
import { profilePage } from "./pages/profile.js";
import { groupsPage } from "./pages/groups.js";
import { groupPage } from "./pages/group.js";
import { joinPage } from "./pages/join.js";
import { historyPage } from "./pages/history.js";
import { adminPage } from "./pages/admin.js";
import { mobilityPage } from "./pages/mobility.js";

export const features = [
  { id: "auth", routes: { "/signin": signinPage, "/signup": signupPage } },
  { id: "setup", routes: { "/setup/:step": setupPage } },
  { id: "dashboard", nav: { label: "Dashboard", href: "/dashboard", order: 10 }, routes: { "/dashboard": dashboardPage } },
  { id: "groups", nav: { label: "Groups", href: "/groups", order: 20 },
    routes: { "/groups": groupsPage, "/groups/:id": groupPage, "/join/:code": joinPage } },
  { id: "mobility", nav: { label: "Mobility", href: "/mobility", order: 25 }, routes: { "/mobility": mobilityPage } },
  { id: "history", nav: { label: "History", href: "/history", order: 30 }, routes: { "/history": historyPage } },
  { id: "admin", nav: { label: "Admin", href: "/admin", order: 95, show: (me) => me.is_admin },
    routes: { "/admin": adminPage } },
  { id: "profile", nav: { label: "Health & band", href: "/profile", order: 90 }, routes: { "/profile": profilePage } },
];
