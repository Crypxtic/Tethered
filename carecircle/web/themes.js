// Design themes for comparing UI directions on the real app.
// Each theme is a stylesheet in /static/themes/ layered over styles.css, plus its own
// logo and sign-in illustration. Pick one with ?theme=<id> in the URL or the floating
// "Design" picker (hide the picker with ?picker=0). The choice is remembered per browser.
// Once a direction is chosen, fold it into styles.css and delete this file.

// Brand mark: two interlocked rings (you and your people). Standalone files live in /static/brand/.
const ORIGINAL_LOGO = `<svg viewBox="0 0 32 32" aria-hidden="true"><g fill="none" stroke-width="3"><path d="M17.757 9.797A7 7 0 1 1 14.730 12.888" stroke="var(--series-1)"/><path d="M14.243 22.203A7 7 0 1 1 17.270 19.112" stroke="var(--accent)"/></g></svg>`;

export const THEMES = [
  {
    id: "original",
    name: "Original",
    blurb: "The current warm terracotta look, for reference.",
    logo: ORIGINAL_LOGO,
    hero: ORIGINAL_LOGO.replace('viewBox="0 0 32 32"', 'viewBox="0 0 32 32" width="220" height="140"'),
  },
  {
    id: "lifeline",
    name: "Lifeline",
    blurb: "Dark and live. The tether is a heartbeat line that runs between you and your people, pulsing with band data.",
    logo: `<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="4.5" cy="16" r="3" fill="var(--accent)"/><circle cx="27.5" cy="16" r="3" fill="var(--series-2)"/><path d="M7.5 16H11.5L13.8 9.5L17 22.5L19.2 12.5L20.8 16H24.5" fill="none" stroke="var(--accent)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
    hero: `<svg class="ll-hero" viewBox="0 0 440 200" role="img" aria-label="Two people joined by a heartbeat line">
      <defs><linearGradient id="llg" x1="0" x2="1"><stop offset="0" stop-color="var(--accent)"/><stop offset="1" stop-color="var(--series-2)"/></linearGradient>
      <filter id="llglow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="4"/></filter></defs>
      <path class="ll-base" d="M74 100H160L175 58L196 148L211 78L223 100H366"/>
      <path class="ll-pulse" d="M74 100H160L175 58L196 148L211 78L223 100H366" filter="url(#llglow)"/>
      <path class="ll-pulse" d="M74 100H160L175 58L196 148L211 78L223 100H366"/>
      <circle class="ll-ring" cx="60" cy="100" r="14" stroke="var(--accent)"/><circle cx="60" cy="100" r="6" fill="var(--accent)"/>
      <circle class="ll-ring r2" cx="380" cy="100" r="14" stroke="var(--series-2)"/><circle cx="380" cy="100" r="6" fill="var(--series-2)"/>
      <text x="60" y="140" text-anchor="middle">you</text><text x="380" y="140" text-anchor="middle">your people</text></svg>`,
  },
  {
    id: "constellation",
    name: "Constellation",
    blurb: "Night sky. Each person is a star and the tethers are the lines that make you a constellation. Calm, made for bedtimes and sleep.",
    logo: `<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M6 22L14 9L26 14L22 26L6 22" fill="none" stroke="var(--text-3)" stroke-width="1.2"/><path d="M14 9L22 26" fill="none" stroke="var(--text-3)" stroke-width="1.2"/><circle cx="6" cy="22" r="2.2" fill="var(--series-1)"/><circle cx="14" cy="9" r="3" fill="var(--accent)"/><circle cx="26" cy="14" r="2.2" fill="var(--series-3)"/><circle cx="22" cy="26" r="2.2" fill="var(--series-4)"/></svg>`,
    hero: `<svg class="cs-hero" viewBox="0 0 440 260" role="img" aria-label="A constellation of people around you">
      <g class="cs-dust">${[[30,30],[400,24],[250,20],[420,140],[20,150],[160,250],[300,245],[130,120],[320,140],[60,250],[210,60],[380,250]].map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="${i%3?1:1.5}" style="animation-delay:${i*0.37}s"/>`).join("")}</g>
      <g class="cs-lines"><path d="M220 130L92 70M220 130L340 58M220 130L360 196M220 130L104 208M92 70L104 208M340 58L360 196"/></g>
      <g class="cs-stars">
        <circle class="me" cx="220" cy="130" r="9"/><circle cx="92" cy="70" r="5" style="animation-delay:.6s"/><circle cx="340" cy="58" r="5" style="animation-delay:1.3s"/><circle cx="360" cy="196" r="5" style="animation-delay:2s"/><circle cx="104" cy="208" r="5" style="animation-delay:2.6s"/></g>
      <g class="cs-labels"><text x="220" y="158" text-anchor="middle">you</text><text x="92" y="54" text-anchor="middle">Mom</text><text x="340" y="42" text-anchor="middle">Sam</text><text x="360" y="222" text-anchor="middle">Priya</text><text x="104" y="234" text-anchor="middle">Alex</text></g></svg>`,
  },
  {
    id: "mooring",
    name: "Mooring",
    blurb: "Warm and handmade. Twisted rope, stitched cards and brass details: a tether you can hold. Steady and safe.",
    logo: `<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="11" cy="16" r="7" fill="none" stroke="var(--accent)" stroke-width="3.2"/><circle cx="21" cy="16" r="7" fill="none" stroke="var(--series-2)" stroke-width="3.2"/><path d="M15.6 10.6A7 7 0 0 1 18 16" fill="none" stroke="var(--accent)" stroke-width="3.2"/></svg>`,
    hero: `<svg class="mo-hero" viewBox="0 0 440 220" role="img" aria-label="Two rings tied together with rope">
      <path class="mo-rope" d="M96 118C170 200 270 30 344 118"/><path class="mo-twist" d="M96 118C170 200 270 30 344 118"/>
      <circle class="mo-ring" cx="70" cy="118" r="30"/><circle class="mo-ring b" cx="370" cy="118" r="30"/>
      <text x="70" y="178" text-anchor="middle">YOU</text><text x="370" y="178" text-anchor="middle">YOUR PEOPLE</text></svg>`,
  },
  {
    id: "orbit",
    name: "Orbit",
    blurb: "Light, airy glass. You're at the centre and the people you share with stay in orbit around you. Modern and friendly.",
    logo: `<svg viewBox="0 0 32 32" aria-hidden="true"><defs><linearGradient id="og" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stop-color="var(--accent)"/><stop offset="1" stop-color="var(--series-2)"/></linearGradient></defs><ellipse cx="16" cy="16" rx="13" ry="7" fill="none" stroke="url(#og)" stroke-width="2" transform="rotate(-25 16 16)"/><circle cx="16" cy="16" r="5" fill="url(#og)"/><circle cx="27" cy="10.5" r="2.6" fill="var(--series-3)"/></svg>`,
    hero: `<svg class="or-hero" viewBox="0 0 360 360" role="img" aria-label="People orbiting around you">
      <defs><linearGradient id="org" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stop-color="var(--accent)"/><stop offset="1" stop-color="var(--series-2)"/></linearGradient></defs>
      <circle class="or-path" cx="180" cy="180" r="78"/><circle class="or-path" cx="180" cy="180" r="122"/><circle class="or-path" cx="180" cy="180" r="166"/>
      <g class="or-spin s1"><line class="or-tether" x1="180" y1="180" x2="258" y2="180"/><circle cx="258" cy="180" r="12" fill="var(--series-3)"/></g>
      <g class="or-spin s2"><line class="or-tether" x1="180" y1="180" x2="180" y2="58"/><circle cx="180" cy="58" r="14" fill="var(--series-4)"/></g>
      <g class="or-spin s3"><line class="or-tether" x1="180" y1="180" x2="63" y2="297"/><circle cx="63" cy="297" r="12" fill="var(--series-2)"/></g>
      <g class="or-spin s4"><line class="or-tether" x1="180" y1="180" x2="346" y2="180"/><circle cx="346" cy="180" r="9" fill="var(--accent)"/></g>
      <circle cx="180" cy="180" r="34" fill="url(#org)"/><text x="180" y="186" text-anchor="middle">you</text></svg>`,
  },
  {
    id: "thread",
    name: "Red Thread",
    blurb: "Editorial and bold. One red thread runs down every page, connecting your sections and your people. Big serif headlines.",
    logo: `<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="6" cy="21" r="3.2" fill="none" stroke="var(--text)" stroke-width="2"/><circle cx="26" cy="11" r="3.2" fill="none" stroke="var(--text)" stroke-width="2"/><path d="M9 20C14 27 11 6 16.5 12.5S21 14 23 12" fill="none" stroke="var(--accent)" stroke-width="2.2" stroke-linecap="round"/></svg>`,
    hero: `<svg class="rt-hero" viewBox="0 0 440 220" role="img" aria-label="A red thread connecting people">
      <path class="rt-line" d="M0 150C70 150 90 64 150 70S226 172 290 122S382 40 440 68"/>
      <g class="rt-pins"><circle cx="40" cy="146" r="5"/><circle cx="150" cy="70" r="5"/><circle cx="252" cy="145" r="5"/><circle cx="372" cy="54" r="5"/></g>
      <g class="rt-labels"><text x="40" y="176" text-anchor="middle">YOU</text><text x="150" y="50" text-anchor="middle">MOM</text><text x="252" y="175" text-anchor="middle">SAM</text><text x="372" y="34" text-anchor="middle">PRIYA</text></g></svg>`,
  },
];

const KEY = "tethered-theme";
const byId = Object.fromEntries(THEMES.map((t) => [t.id, t]));

function initialId() {
  const q = new URLSearchParams(location.search).get("theme");
  if (q && byId[q]) { try { localStorage.setItem(KEY, q); } catch {} return q; }
  try { const s = localStorage.getItem(KEY); if (s && byId[s]) return s; } catch {}
  return "original";
}

let current = initialId();
export const currentTheme = () => byId[current];

function applyStylesheet(id) {
  document.documentElement.dataset.theme = id;
  let link = document.getElementById("theme-css");
  if (id === "original") { link?.remove(); return; }
  if (!link) {
    link = document.createElement("link");
    link.rel = "stylesheet";
    link.id = "theme-css";
    document.head.append(link);
  }
  link.href = `/static/themes/${id}.css`;
}

export function setTheme(id) {
  if (!byId[id] || id === current) return;
  current = id;
  try { localStorage.setItem(KEY, id); } catch {}
  applyStylesheet(id);
  const url = new URL(location.href);
  url.searchParams.set("theme", id);
  history.replaceState(null, "", url);
  window.dispatchEvent(new CustomEvent("themechange", { detail: id }));
}

applyStylesheet(current);

// ---------- floating picker (neutral styling so it reads the same on every theme)
function picker() {
  if (new URLSearchParams(location.search).get("picker") === "0") return;
  const css = `
  .tp{position:fixed;left:16px;bottom:16px;z-index:50;font:13px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;color:#f4f4f5}
  .tp-bar{display:flex;align-items:center;gap:2px;background:#18181b;border:1px solid #3f3f46;border-radius:999px;padding:4px;box-shadow:0 8px 30px rgba(0,0,0,.35)}
  .tp button{font:inherit;color:inherit;background:none;border:0;cursor:pointer;border-radius:999px;padding:6px 10px}
  .tp button:hover{background:#27272a}.tp button:focus-visible{outline:2px solid #60a5fa;outline-offset:1px}
  .tp-name{font-weight:600;min-width:118px;text-align:left}.tp-name small{display:block;font-weight:400;color:#a1a1aa;font-size:11px;line-height:1}
  .tp-list{position:absolute;bottom:calc(100% + 8px);left:0;width:min(340px,calc(100vw - 32px));background:#18181b;border:1px solid #3f3f46;border-radius:14px;padding:6px;box-shadow:0 12px 40px rgba(0,0,0,.4)}
  .tp-list button{display:block;width:100%;text-align:left;border-radius:10px;padding:10px 12px}
  .tp-list button[aria-current="true"]{background:#27272a}
  .tp-list b{display:block}.tp-list span{color:#a1a1aa;font-size:12px}`;
  document.head.append(Object.assign(document.createElement("style"), { textContent: css }));

  const root = document.createElement("div");
  root.className = "tp";
  root.setAttribute("aria-label", "Design picker");
  const list = document.createElement("div");
  list.className = "tp-list";
  list.hidden = true;
  const bar = document.createElement("div");
  bar.className = "tp-bar";
  const prev = Object.assign(document.createElement("button"), { textContent: "‹", title: "Previous design ([)" });
  const next = Object.assign(document.createElement("button"), { textContent: "›", title: "Next design (])" });
  const name = document.createElement("button");
  name.className = "tp-name";
  name.setAttribute("aria-haspopup", "true");
  bar.append(prev, name, next);
  root.append(list, bar);

  const step = (d) => {
    const i = THEMES.findIndex((t) => t.id === current);
    setTheme(THEMES[(i + d + THEMES.length) % THEMES.length].id);
  };
  const draw = () => {
    const i = THEMES.findIndex((t) => t.id === current);
    name.innerHTML = `<small>Design ${i + 1} of ${THEMES.length}</small>`;
    name.append(currentTheme().name);
    list.replaceChildren(...THEMES.map((t) => {
      const b = document.createElement("button");
      b.setAttribute("aria-current", String(t.id === current));
      const bn = document.createElement("b"); bn.textContent = t.name;
      const bs = document.createElement("span"); bs.textContent = t.blurb;
      b.append(bn, bs);
      b.onclick = () => { setTheme(t.id); list.hidden = true; };
      return b;
    }));
  };
  prev.onclick = () => step(-1);
  next.onclick = () => step(1);
  name.onclick = () => { list.hidden = !list.hidden; name.setAttribute("aria-expanded", String(!list.hidden)); };
  document.addEventListener("click", (e) => { if (!root.contains(e.target)) list.hidden = true; });
  document.addEventListener("keydown", (e) => {
    if (e.target.closest?.("input, textarea, select, [contenteditable]")) return;
    if (e.key === "[") step(-1);
    if (e.key === "]") step(1);
    if (e.key === "Escape") list.hidden = true;
  });
  window.addEventListener("themechange", draw);
  draw();
  document.body.append(root);
}
if (document.body) picker(); else document.addEventListener("DOMContentLoaded", picker);
