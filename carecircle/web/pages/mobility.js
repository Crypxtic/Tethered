// Shoulder mobility check: zero the sensor, guided shoulder workout, upload, results.
// Angles are computed on the server (app/mobility_algo.py); the live number shown
// while moving is a quick client-side estimate for feedback only.
import { api } from "../lib/api.js";
import { lineChart } from "../lib/charts.js";
import { fmt, h, mount, toast } from "../lib/ui.js";

const STATUS = {
  normal: { cls: "good", icon: "✓", label: "Normal range" },
  slightly_under: { cls: "warning", icon: "!", label: "A little under" },
  under: { cls: "serious", icon: "!", label: "Under normal" },
  incomplete: { cls: "neutral", icon: "–", label: "Not measured" },
};
const pill = (s) => h("span.status", { class: s.cls }, h("span.dot", { "aria-hidden": "true" }, s.icon), s.label);
const ZERO_S = 3;

// ------------------------------------------------------------------ sensor sources
// Each source: start(onSample) → Promise, stop(). Samples: (tMs, x, y, z), acceleration incl. gravity.
function phoneSource() {
  let handler = null;
  return {
    async start(onSample) {
      if (!("DeviceMotionEvent" in window)) throw new Error("This browser can't read motion sensors. Open this page on your phone.");
      if (typeof DeviceMotionEvent.requestPermission === "function") {        // iOS asks first
        const ok = await DeviceMotionEvent.requestPermission();
        if (ok !== "granted") throw new Error("Motion sensor access wasn't allowed.");
      }
      let got = false;
      handler = (e) => {
        const a = e.accelerationIncludingGravity;
        if (!a || a.x == null) return;
        got = true;
        onSample(performance.now(), a.x, a.y, a.z);
      };
      window.addEventListener("devicemotion", handler);
      await new Promise((r) => setTimeout(r, 1200));
      if (!got) { this.stop(); throw new Error("No motion readings came in. Open this page on a phone (over https) to use its sensor."); }
    },
    stop() { if (handler) window.removeEventListener("devicemotion", handler); handler = null; },
  };
}

// Practice: made-up readings that follow the on-screen steps, for trying the flow on a computer.
// Sensor frame as in mobility_algo.simulate: arm hanging → gravity +x.
function practiceSource(profile, clock) {
  const target = profile === "limited"
    ? { flexion: 135, extension: 35, abduction: 120, external_rotation: 60, internal_rotation: 45 }
    : { flexion: 172, extension: 58, abduction: 170, external_rotation: 92, internal_rotation: 68 };
  const rot = (axis, deg, v) => {           // Rodrigues
    const a = (deg * Math.PI) / 180, [kx, ky, kz] = axis, c = Math.cos(a), s = Math.sin(a);
    const dot = kx * v[0] + ky * v[1] + kz * v[2];
    const cr = [ky * v[2] - kz * v[1], kz * v[0] - kx * v[2], kx * v[1] - ky * v[0]];
    return v.map((vi, i) => vi * c + cr[i] * s + [kx, ky, kz][i] * dot * (1 - c));
  };
  const plan = {
    flexion: [[1, 0, 0], [0, 0, 1]], extension: [[1, 0, 0], [0, 0, -1]], abduction: [[1, 0, 0], [0, -1, 0]],
    external_rotation: [[0, 0, -1], [0, 1, 0]], internal_rotation: [[0, 0, -1], [0, -1, 0]],
  };
  let timer = null;
  const noise = () => (Math.random() - 0.5) * 0.25;
  return {
    async start(onSample) {
      timer = setInterval(() => {
        const st = clock();                       // {movement, phase, progress}
        const [base, axis] = plan[st.movement] || plan.flexion;
        const full = target[st.movement] || 0;
        const ang = st.phase === "move" ? full * st.progress
          : st.phase === "hold" ? full
          : st.phase === "return" ? full * (1 - st.progress) : 0;
        const shake = st.phase === "move" || st.phase === "return" ? 0.8 : 0;
        const g = rot(axis, ang, base).map((v) => v * 9.81 + noise() + (Math.random() - 0.5) * shake);
        onSample(performance.now(), g[0], g[1], g[2]);
      }, 20);
    },
    stop() { clearInterval(timer); },
  };
}

// ------------------------------------------------------------------ live estimate
function liveAngle() {
  let ref = null, lp = null;
  const unit = (v) => { const n = Math.hypot(...v) || 1; return v.map((x) => x / n); };
  return {
    push(x, y, z) { lp = lp ? lp.map((p, i) => p * 0.85 + [x, y, z][i] * 0.15) : [x, y, z]; },
    setRef(v) { if (v || lp) ref = unit(v || lp); },
    current() { return lp; },
    angle() {
      if (!ref || !lp) return null;
      const u = unit(lp);
      return (Math.acos(Math.max(-1, Math.min(1, u[0] * ref[0] + u[1] * ref[1] + u[2] * ref[2]))) * 180) / Math.PI;
    },
  };
}

// ------------------------------------------------------------------ page
export async function mobilityPage(el, ctx) {
  const [proto, past] = await Promise.all([api.get("/api/mobility/protocol"), api.get("/api/mobility/sessions")]);
  if (ctx.query.get("id")) {
    const s = await api.get(`/api/mobility/sessions/${Number(ctx.query.get("id"))}`);
    return mount(el, header(), resultsView(s, proto), h("p", h("a.btn.secondary", { href: "#/mobility" }, "Back")));
  }
  intro();

  function header(sub) {
    return h("div.page-head", h("div", h("h1", "Shoulder mobility"),
      h("p.muted", sub || "A two-minute guided check of how far your shoulder moves, compared with healthy adult ranges.")));
  }

  function intro() {
    let side = "right", source = "phone", profile = "typical";
    const radios = (name, opts, get, set) => h("div.seg-choice", { role: "radiogroup", "aria-label": name },
      opts.map(([v, label, sub, disabled]) => h("label.choice", { class: disabled ? "disabled" : "" },
        h("input", { type: "radio", name, value: v, checked: get() === v, disabled,
          onchange: () => { set(v); practiceRow.hidden = source !== "practice"; } }),
        h("span", h("strong", label), sub ? h("span.small.muted.block", sub) : null))));
    const practiceRow = h("div.stack", { hidden: true },
      h("p.small.muted", "Practice uses made-up readings so you can see how it works. Results are marked as practice."),
      radios("profile", [["typical", "Simulate a healthy shoulder"], ["limited", "Simulate a stiff shoulder"]],
        () => profile, (v) => { profile = v; }));
    const err = h("p.field-error", { role: "alert" });
    const go = h("button.btn.big", {
      onclick: async () => {
        err.textContent = "";
        go.disabled = true;
        try { await startCheck(side, source, profile); } catch (e) { err.textContent = e.message; go.disabled = false; }
      },
    }, "Start mobility exercise");

    mount(el, header(),
      h("div.grid.cols-2", { style: { marginBottom: "16px" } },
        h("section.card.stack",
          h("div.card-head", h("h2", "Set up")),
          h("p.label-sm", "Which shoulder?"),
          radios("side", [["right", "Right"], ["left", "Left"]], () => side, (v) => { side = v; }),
          h("p.label-sm", "Sensor"),
          radios("source", [
            ["band", "Sensor Bio band", proto.band_recorded
              ? "The band records while you move; the Tethered phone app uploads it afterwards. Results take a few minutes."
              : "Needs the Tethered phone app (Sensor Bio SDK) to upload the band's recording. Not available yet.", !proto.band_recorded],
            ["phone", "Your phone", "Hold it flat against the outside of your forearm, near the wrist, screen facing out. A strap or sleeve helps."],
            ["practice", "Practice run", "No sensor: try the steps with made-up readings."],
          ], () => source, (v) => { source = v; }),
          practiceRow, go, err),
        h("section.card.stack",
          h("div.card-head", h("h2", "What happens")),
          h("ol.steps-list",
            h("li", h("strong", "Zero: "), "let your arm hang relaxed and still for 3 seconds. Those readings become the starting point everything is measured from."),
            h("li", h("strong", "Five moves: "), proto.steps.map((s) => s.title.toLowerCase()).join(", "), ". Each one: get into position, move slowly as far as is comfortable, hold 3 seconds, return."),
            h("li", h("strong", "Results: "), "the angle each move reached and where your arm ended up, compared with healthy adult ranges.")),
          h("p.small.muted", "Only go as far as is comfortable. Stop if anything hurts. This is a wellness check, not a diagnosis: talk to a clinician about pain or a sudden change."))),
      past.some((p) => p.source !== "practice") ? trackerCard(past) : null,
      past.length ? historyCard(past) : null);
  }

  function trackerCard(list) {
    const sides = [...new Set(list.filter((p) => p.source !== "practice").map((p) => p.side))];
    let side = sides[0];
    const body = h("div.stack");
    const tabs = h("div.row", sides.map((sd) => h("button.btn.secondary", {
      "aria-pressed": String(sd === side),
      onclick: (e) => { side = sd; tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); load(); },
    }, `${sd === "right" ? "Right" : "Left"} shoulder`)));
    async function load() {
      const t = await api.get(`/api/mobility/progress?side=${side}`);
      const lt = t.latest;
      const chart = h("div.chart");
      const pts = t.series.map((p) => ({ label: fmt.day(p.at.slice(0, 10)).replace(/^\w+, /, ""), value: p.score }));
      mount(body,
        h("div.rom-score", h("span.big-num", `${Math.round(lt.score)}%`),
          h("div", h("strong", "Mobility score"), h("p.small.muted", "Average of your five moves, as a share of a healthy range (100% = full range)."))),
        h("p", lt.text),
        t.series.length > 1 ? chart : null,
        lt.since_first ? h("ul.plain-list", Object.entries(lt.since_first.moves).map(([m, v]) =>
          h("li", h("span", proto.norms[m].label), h("span.small", { class: `chg ${v.verdict}` },
            `${v.change > 0 ? "+" : ""}${Math.round(v.change)}° since your first check`)))) : null,
        h("p.small.muted", `${lt.checks} check${lt.checks === 1 ? "" : "s"} · friends see this only in groups where you turn on \u201cShoulder recovery\u201d under What I share.`));
      if (t.series.length > 1) lineChart(chart, pts, { ariaLabel: "Mobility score over time", height: 160 });
    }
    load();
    return h("section.card.stack", { style: { marginBottom: "16px" } },
      h("div.card-head", h("h2", "Your recovery"), sides.length > 1 ? tabs : null), body);
  }

  function historyCard(list) {
    return h("section.card.stack", h("div.card-head", h("h2", "Past checks")),
      h("ul.plain-list", list.map((s) => h("li",
        h("a", { href: `#/mobility?id=${s.id}` }, `${fmt.dateTime(s.created_at)} · ${s.side} shoulder${s.source === "practice" ? " · practice" : ""}`),
        " ", pill(STATUS[s.summary?.status] || STATUS.incomplete)))));
  }

  // ---------------------------------------------------------------- band: record now, upload after
  async function bandCheck(session, side) {
    const stage = h("section.card.stack.stage");
    mount(el, header(`${side === "right" ? "Right" : "Left"} shoulder · Sensor Bio band`), stage);
    const T = proto.timing;
    const timed = async (title, phase, text, secs) => {
      const bar = h("div.progress", h("span"));
      mount(stage, h("h2", title), phase ? h("p.phase", { class: phase }, phase) : null, h("p", text), bar);
      const began = Date.now();
      while (Date.now() - began < secs * 1000 && el.isConnected) {
        bar.firstChild.style.width = `${((Date.now() - began) / (secs * 1000)) * 100}%`;
        await sleep(100);
      }
    };
    mount(stage, h("h2", "Wear your band on this arm"),
      h("p", "Put the band on your " + side + " wrist and keep your phone with the Tethered app nearby. The band records the whole time; nothing needs to stream."),
      h("button.btn.big", { onclick: () => go() }, "Start"));
    async function go() {
      const zs = Date.now();
      await timed("Zeroing", null, "Let your arm hang relaxed at your side, thumb forward. Keep still.", ZERO_S);
      const zero = { start: zs, end: Date.now() };
      const steps = [];
      for (const [i, s] of proto.steps.entries()) {
        const start = Date.now();
        await timed(`${i + 1}/${proto.steps.length} · ${s.title}`, "Get into position", s.setup, T.setup_s);
        await timed(`${i + 1}/${proto.steps.length} · ${s.title}`, "Move", s.do, T.move_s);
        await timed(`${i + 1}/${proto.steps.length} · ${s.title}`, "Hold", `${s.hold}. Keep still.`, T.hold_s);
        await timed(`${i + 1}/${proto.steps.length} · ${s.title}`, "Return", "Slowly come back to the start.", T.return_s);
        if (!el.isConnected) return;
        steps.push({ movement: s.movement, start, end: Date.now() });
      }
      await api.post(`/api/mobility/sessions/${session.id}/markers`, { zero, steps });
      waitForBand();
    }
    async function waitForBand() {
      mount(stage, h("h2", "All done. Waiting for your band's data"),
        h("p", "Open the Tethered app on your phone. It collects the band's recording and sends it here; that can take a few minutes."),
        h("p.small.muted", "Upload code (the app normally fills this in):"), h("p.big-code", session.upload_code),
        h("p.small.muted", "You can leave this page; the result will be under Past checks."));
      while (el.isConnected) {
        await sleep(5000);
        const s = await api.get(`/api/mobility/sessions/${session.id}`).catch(() => null);
        if (s && (s.status === "done" || s.status === "failed")) {
          mount(el, header(), resultsView(s, proto),
            h("div.row", h("button.btn", { onclick: () => mobilityPage(el, { ...ctx, query: new URLSearchParams() }) }, "Done")));
          return;
        }
      }
    }
  }

  // ---------------------------------------------------------------- the check itself
  async function startCheck(side, source, profile) {
    const session = await api.post("/api/mobility/sessions", { side, source });
    if (source === "band") return bandCheck(session, side);
    const t0 = performance.now();
    const buf = { t: [], x: [], y: [], z: [] };
    const live = liveAngle();
    let zeroRef = null;
    let recording = null;                           // which buffer we're filling
    let clockState = { movement: null, phase: "zero", progress: 0 };
    const src = source === "practice" ? practiceSource(profile, () => clockState) : phoneSource();
    const onSample = (t, x, y, z) => {
      live.push(x, y, z);
      if (!recording) return;
      recording.t.push(Math.round(t - t0)); recording.x.push(+x.toFixed(4)); recording.y.push(+y.toFixed(4)); recording.z.push(+z.toFixed(4));
    };
    await src.start(onSample);
    const cleanup = () => src.stop();
    const stop = setInterval(() => { if (!el.isConnected) { cleanup(); clearInterval(stop); } }, 1000);

    // 1) zero
    const stage = h("section.card.stack.stage");
    mount(el, header(`${side === "right" ? "Right" : "Left"} shoulder${source === "practice" ? " · practice run" : ""}`), stage);

    async function doZero() {
      const zbuf = { t: [], x: [], y: [], z: [] };
      recording = zbuf;
      const count = h("span.big-num", String(ZERO_S));
      mount(stage, h("h2", "Zeroing the sensor"), h("p", "Let your arm hang relaxed at your side, thumb forward. Keep still."), count);
      for (let i = ZERO_S; i > 0; i--) { count.textContent = String(i); await sleep(1000); }
      recording = null;
      mount(stage, h("h2", "Zeroing the sensor"), h("p.muted", "Saving your starting readings…"));
      try {
        const z = await api.post(`/api/mobility/sessions/${session.id}/zero`, zbuf);
        live.setRef();
        zeroRef = live.current();
        ready(z.calibration);
      } catch (e) {
        mount(stage, h("h2", "Let's try that again"), h("p.field-error", e.message),
          h("button.btn", { onclick: doZero }, "Zero again"));
      }
    }

    // 2) ready
    function ready(cal) {
      const [x, y, z] = cal.raw_mean;
      mount(stage,
        h("h2", "Zeroed ✓"),
        h("p", "Your starting position is saved. Every movement is measured from here."),
        h("p.small.muted", `Stored readings: x ${x.toFixed(2)}, y ${y.toFixed(2)}, z ${z.toFixed(2)} (m/s², averaged over ${cal.samples} readings at ${cal.rate_hz} Hz)`),
        h("p", "Next: five slow movements. Each one shows you how to get into position first."),
        h("div.row", h("button.btn.big", { onclick: workout }, "I'm ready"),
          h("button.btn.ghost", { onclick: doZero }, "Zero again")));
    }

    // 3) guided workout
    async function workout() {
      const capture = { t: [], x: [], y: [], z: [] };
      const steps = [];
      recording = capture;
      const T = proto.timing;
      let cancelled = false;
      for (const [i, s] of proto.steps.entries()) {
        const start = Math.round(performance.now() - t0);
        const phases = [["setup", T.setup_s, s.setup], ["move", T.move_s, s.do], ["hold", T.hold_s, `${s.hold}. Keep still.`], ["return", T.return_s, "Slowly come back to the start."]];
        for (const [phase, secs, text] of phases) {
          if (phase === "move" && s.pose === "ninety") live.setRef();   // rotations start from the 90/90 pose
          if (phase === "setup" && s.pose === "side") live.setRef(zeroRef);
          const bar = h("div.progress", h("span"));
          const angle = h("span.big-num", "–");
          mount(stage,
            h("p.small.muted", `Move ${i + 1} of ${proto.steps.length}`),
            h("h2", s.title),
            h("p.phase", { class: phase }, { setup: "Get into position", move: "Move", hold: "Hold", return: "Return" }[phase]),
            h("p", text),
            h("div.live", angle, h("span.small.muted", "approximate, live")),
            bar,
            h("button.btn.ghost", { onclick: () => { cancelled = true; } }, "Stop"));
          const began = performance.now();
          while (performance.now() - began < secs * 1000) {
            if (cancelled || !el.isConnected) break;
            const p = (performance.now() - began) / (secs * 1000);
            clockState = { movement: s.movement, phase, progress: p };
            bar.firstChild.style.width = `${Math.min(100, p * 100)}%`;
            const a = phase === "setup" ? null : live.angle();
            angle.textContent = a == null ? "–" : `${Math.round(a)}°`;
            await sleep(100);
          }
          if (cancelled || !el.isConnected) break;
        }
        if (cancelled || !el.isConnected) break;
        steps.push({ movement: s.movement, start, end: Math.round(performance.now() - t0) });
      }
      recording = null;
      cleanup();
      if (cancelled) { toast("Stopped. Nothing was saved."); return intro(); }
      if (!el.isConnected) return;
      mount(stage, h("h2", "Working it out…"), h("p.muted", `Sending ${capture.t.length.toLocaleString()} readings to the server.`));
      try {
        const done = await api.post(`/api/mobility/sessions/${session.id}/readings`, { readings: capture, steps });
        mount(el, header(), resultsView(done, proto),
          h("div.row", h("button.btn", { onclick: () => mobilityPage(el, { ...ctx, query: new URLSearchParams() }) }, "Done")));
      } catch (e) {
        mount(stage, h("h2", "Couldn't measure that"), h("p.field-error", e.message),
          h("button.btn", { onclick: () => mobilityPage(el, { ...ctx, query: new URLSearchParams() }) }, "Start over"));
      }
    }

    await doZero();
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ------------------------------------------------------------------ results
function resultsView(s, proto) {
  const sum = s.summary || { status: "incomplete", text: "Not finished." };
  const max = 180;
  const rows = (s.results || []).map((r) => {
    const st = r.error ? STATUS.incomplete : STATUS[r.status];
    const pct = (v) => `${(Math.min(v, max) / max) * 100}%`;
    const bar = h("div.rom-bar", { role: "img",
      "aria-label": r.error ? `${r.label}: not measured` : `${r.label}: ${r.angle}°, normal ${r.normal.lower}–${r.normal.typical}°` },
      h("span.rom-normal", { style: { left: pct(r.normal.lower), width: `calc(${pct(r.normal.typical)} - ${pct(r.normal.lower)})` } }),
      r.error ? null : h("span.rom-fill", { class: st.cls, style: { width: pct(r.angle) } }),
      h("span.rom-tick", { style: { left: pct(r.normal.lower) } }));
    return h("div.rom-row",
      h("div.rom-head", h("strong", r.label), r.error ? null : h("span.rom-angle.tnum", `${Math.round(r.angle)}°`), pill(st)),
      bar,
      h("p.small.muted", r.error
        ? r.error
        : `Normal: ${r.normal.lower}–${r.normal.typical}° · ${r.percent_of_typical}% of typical · held ${r.held_s} s`),
      r.note ? h("p.small", r.note) : null);
  });
  const details = h("details.rom-details",
    h("summary", "Where your arm ended up (x, y, z and spherical)"),
    h("table.admin-table",
      h("thead", h("tr", h("th", "Movement"), h("th", "Angle"), h("th", "x, y, z (cm)"), h("th", "r"), h("th", "θ polar"), h("th", "φ azimuth"))),
      h("tbody", (s.results || []).filter((r) => !r.error).map((r) => h("tr",
        h("td", r.label), h("td.tnum", `${r.angle}°`),
        h("td.tnum", `${r.position_cm.x}, ${r.position_cm.y}, ${r.position_cm.z}`, h("span.small.muted.block", `from the ${r.position_cm.relative_to}`)),
        h("td.tnum", `${r.spherical.r_cm} cm`), h("td.tnum", `${r.spherical.polar_deg}°`), h("td.tnum", `${r.spherical.azimuth_deg}°`))))),
    h("p.small.muted", "z points up, x forward. θ is measured from straight up, so an arm hanging down is 180° and straight overhead is 0°; the movement angle is 180° − θ for raises. "
      + "φ = 0° is the direction of your forward raise. Rotations are the forearm's position from the elbow in the 90/90 position."
      + (sum.height_known ? "" : " Arm length assumes a height of 170 cm: add yours under Health & band for better distances.")));
  return h("div.stack",
    h("section.card.stack",
      h("div.card-head", h("h2", `${s.side === "right" ? "Right" : "Left"} shoulder${s.source === "practice" ? " · practice run" : ""}`), pill(STATUS[sum.status] || STATUS.incomplete)),
      h("p", sum.text),
      sum.progress ? h("p.progress-note", { class: sum.progress.since_previous?.verdict || "" }, sum.progress.text,
        sum.progress.score != null ? h("span.muted", ` Mobility score ${Math.round(sum.progress.score)}%.`) : null) : null,
      h("p.small.muted", `${fmt.dateTime(s.completed_at || s.created_at)} · Compared with healthy adult ranges (AAOS). Wrist-worn sensors are usually within 5–10° of a clinician's measurement.`),
      h("div.legend-row", h("span.rom-key.normal"), h("span.small.muted", "normal range"), h("span.rom-key.tick"), h("span.small.muted", "low end of normal"))),
    h("section.card.stack", rows),
    h("section.card", details));
}
