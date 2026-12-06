// Shoulder mobility check: zero the sensor, guided lying shoulder rotation, upload, results.
// Angles are computed on the server (app/mobility_algo.py); the live number shown
// while moving is a quick client-side estimate for feedback only.
// Cues are buzzes, not countdowns: lying on your back you can't watch a screen. Each
// buzz goes to the band (through the phone app, app/band_haptics.py) and also vibrates
// this phone, or beeps where the phone can't vibrate (iPhone browsers).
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

// ------------------------------------------------------------------ buzzes
const VIBRATE = { zeroed: [150], hold_done: [300], complete: [400, 150, 400, 150, 400] };
let audio = null;
function unlockSound() {   // browsers only allow sound after a tap: call from a click
  try {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    if (audio.state === "suspended") audio.resume();
  } catch { audio = null; }
}
function beep(pattern) {
  if (!audio) return;
  let at = audio.currentTime + 0.02;
  pattern.forEach((ms, i) => {
    if (i % 2 === 0) {
      const osc = audio.createOscillator(), gain = audio.createGain();
      osc.frequency.value = 660;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(0.25, at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + ms / 1000);
      osc.connect(gain).connect(audio.destination);
      osc.start(at); osc.stop(at + ms / 1000 + 0.02);
    }
    at += ms / 1000;
  });
}
function buzz(pattern) {
  api.post("/api/band/buzz", { pattern }).catch(() => {});      // the band, via the phone app
  const v = VIBRATE[pattern];
  if (!(navigator.vibrate && navigator.vibrate(v))) beep(v);
}

// "Held still for N seconds": steady readings (as the server judges them) and the
// arm not drifting, which a slow movement would otherwise pass for.
function stillness(g = 9.81) {
  const win = [];
  let since = null, angleAt = null;
  return {
    push(t, x, y, z, angle) {
      win.push([t, x, y, z]);
      while (win.length && t - win[0][0] > 500) win.shift();
      let still = win.length >= 5;
      if (still) {
        for (let k = 1; k <= 3; k++) {
          const v = win.map((w) => w[k]), m = v.reduce((a, b) => a + b, 0) / v.length;
          const sd = Math.sqrt(v.reduce((a, b) => a + (b - m) ** 2, 0) / v.length);
          if (sd > 0.06 * g) still = false;
        }
        if (Math.abs(Math.hypot(x, y, z) / g - 1) > 0.12) still = false;
      }
      if (still && since != null && angle != null && angleAt != null && Math.abs(angle - angleAt) > 3) still = false;
      if (!still) { since = null; angleAt = null; return; }
      if (since == null) { since = t; angleAt = angle; }
    },
    seconds(now) { return since == null ? 0 : (now - since) / 1000; },
    since() { return since; },
    reset() { since = null; angleAt = null; win.length = 0; },
  };
}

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
// Sensor frame as in mobility_algo.simulate: lying on your back, forearm up → gravity −x.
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
  const plan = { external_rotation: [[-1, 0, 0], [0, 1, 0]], internal_rotation: [[-1, 0, 0], [0, -1, 0]] };
  let timer = null;
  const noise = () => (Math.random() - 0.5) * 0.25;
  return {
    async start(onSample) {
      timer = setInterval(() => {
        const st = clock();                       // {movement, phase, progress}
        const [base, axis] = plan[st.movement] || plan.internal_rotation;
        const full = target[st.movement] || 0;
        // moves for move_s, then holds at the end until the buzz
        const ang = st.phase === "move" ? full * Math.min(1, st.progress)
          : st.phase === "return" ? full * (1 - st.progress) : 0;
        const shake = (st.phase === "move" && st.progress < 1) || st.phase === "return" ? 0.8 : 0;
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
      h("p.muted", sub || "A guided check of how far your shoulder rotates, lying on your back, compared with healthy adult ranges.")));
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
        unlockSound();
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
          h("p", h("strong", `${proto.exercise.title}. `), proto.exercise.start),
          h("ol.steps-list",
            h("li", h("strong", "Zero: "), "lie in that position and keep still. After 3 seconds of stillness you'll feel a buzz: your starting readings are saved."),
            h("li", h("strong", "Two rotations: "), "rotate your forearm toward your legs, then toward your head. Go slowly as far as is comfortable and hold still there. After 3 seconds still, a buzz tells you to come back."),
            h("li", h("strong", "Done: "), "a longer buzz when the routine is finished, then the angle each rotation reached, compared with healthy adult ranges.")),
          h("p.small.muted", proto.band_haptics
            ? "Buzzes go to your band through the Tethered app, and this phone vibrates too."
            : "The band buzzes when the Tethered phone app is open (it passes the buzz on). Without it, this phone vibrates instead, or beeps if it can't vibrate."),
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
          h("div", h("strong", "Mobility score"), h("p.small.muted", "Average of your two rotations, as a share of a healthy range (100% = full range)."))),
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
    // the band can't stream, so it's timed; the buzz (not a countdown) says when to move on
    const timed = async (title, phase, text, secs, showBar = true) => {
      const bar = h("div.progress", h("span"));
      mount(stage, h("h2", title), phase ? h("p.phase", { class: phase }, phase) : null, h("p", text),
        showBar ? bar : h("p.small.muted", "Wait for the buzz."));
      const began = Date.now();
      while (Date.now() - began < secs * 1000 && el.isConnected) {
        bar.firstChild.style.width = `${((Date.now() - began) / (secs * 1000)) * 100}%`;
        await sleep(100);
      }
    };
    mount(stage, h("h2", "Wear your band on this arm"),
      h("p", "Put the band on your " + side + " wrist and keep your phone with the Tethered app nearby. The band records the whole time; nothing needs to stream."),
      h("p", proto.exercise.start),
      h("button.btn.big", { onclick: () => go() }, "Start"));
    async function go() {
      const zs = Date.now();
      await timed("Zeroing", null, proto.exercise.zero, T.zero_s, false);
      const zero = { start: zs, end: Date.now() };
      buzz("zeroed");
      const steps = [];
      for (const [i, s] of proto.steps.entries()) {
        const title = `${i + 1}/${proto.steps.length} · ${s.title}`;
        const start = Date.now();
        await timed(title, "Get into position", s.setup, T.setup_s);
        await timed(title, "Move, then hold still", s.do, T.move_s + T.hold_s, false);
        buzz("hold_done");
        await timed(title, "Return", "Slowly come back to the start: forearm pointing up.", T.return_s);
        if (!el.isConnected) return;
        steps.push({ movement: s.movement, start, end: Date.now() });
      }
      buzz("complete");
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
    const live = liveAngle();
    let recording = null;                           // which buffer we're filling
    let clockState = { movement: null, phase: "zero", progress: 0 };
    const src = source === "practice" ? practiceSource(profile, () => clockState) : phoneSource();
    const still = stillness();
    const onSample = (t, x, y, z) => {
      live.push(x, y, z);
      still.push(t, x, y, z, live.angle());
      if (!recording) return;
      recording.t.push(Math.round(t - t0)); recording.x.push(+x.toFixed(4)); recording.y.push(+y.toFixed(4)); recording.z.push(+z.toFixed(4));
    };
    await src.start(onSample);
    const cleanup = () => src.stop();
    const stop = setInterval(() => { if (!el.isConnected) { cleanup(); clearInterval(stop); } }, 1000);
    const T = proto.timing;
    let cancelled = false;
    const stopBtn = () => h("button.btn.ghost", { onclick: () => { cancelled = true; } }, "Stop");

    // 1) zero: wait for 3 s of real stillness in the start pose, then buzz
    const stage = h("section.card.stack.stage");
    mount(el, header(`${side === "right" ? "Right" : "Left"} shoulder${source === "practice" ? " · practice run" : ""}`), stage);

    async function doZero() {
      const zbuf = { t: [], x: [], y: [], z: [] };
      recording = zbuf;
      clockState = { movement: null, phase: "zero", progress: 0 };
      still.reset();
      const hint = h("p.small.muted", "Wait for the buzz.");
      mount(stage, h("h2", "Zeroing the sensor"), h("p", proto.exercise.zero), hint, stopBtn());
      const began = performance.now();
      while (still.seconds(performance.now()) < T.zero_s) {
        if (cancelled || !el.isConnected) { recording = null; cleanup(); if (cancelled) { toast("Stopped. Nothing was saved."); intro(); } return; }
        if (performance.now() - began > 10000) hint.textContent = "Still waiting for you to keep still… Relax your arm and let it rest.";
        await sleep(100);
      }
      recording = null;
      const from = Math.round(still.since() - t0);            // just the still part
      const keep = zbuf.t.map((t, i) => t >= from ? i : -1).filter((i) => i >= 0);
      for (const k of ["t", "x", "y", "z"]) zbuf[k] = keep.map((i) => zbuf[k][i]);
      buzz("zeroed");
      mount(stage, h("h2", "Zeroing the sensor"), h("p.muted", "Saving your starting readings…"));
      try {
        const z = await api.post(`/api/mobility/sessions/${session.id}/zero`, zbuf);
        live.setRef();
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
        h("p", "Next: two slow rotations. After each one, hold still until you feel the buzz, then come back to the start."),
        h("div.row", h("button.btn.big", { onclick: workout }, "I'm ready"),
          h("button.btn.ghost", { onclick: doZero }, "Zero again")));
    }

    // 3) guided routine
    async function workout() {
      const capture = { t: [], x: [], y: [], z: [] };
      const steps = [];
      recording = capture;
      for (const [i, s] of proto.steps.entries()) {
        const start = Math.round(performance.now() - t0);
        const angle = h("span.big-num", "–");
        const screen = (phase, label, text, extra) => mount(stage,
          h("p.small.muted", `Rotation ${i + 1} of ${proto.steps.length}`),
          h("h2", s.title),
          h("p.phase", { class: phase }, label),
          h("p", text),
          h("div.live", angle, h("span.small.muted", "approximate, live")),
          extra, stopBtn());
        const showAngle = () => { const a = live.angle(); angle.textContent = a == null ? "–" : `${Math.round(a)}°`; };

        // get into position (short and timed)
        const bar = h("div.progress", h("span"));
        screen("setup", "Get into position", s.setup, bar);
        let began = performance.now();
        while (performance.now() - began < T.setup_s * 1000 && !cancelled && el.isConnected) {
          const p = (performance.now() - began) / (T.setup_s * 1000);
          clockState = { movement: s.movement, phase: "setup", progress: p };
          bar.firstChild.style.width = `${Math.min(100, p * 100)}%`;
          await sleep(100);
        }
        if (cancelled || !el.isConnected) break;
        live.setRef();                     // measured from this start pose

        // move, then hold still: the buzz comes after 3 s still at the far end
        const hint = h("p.small.muted", "Hold still at the end until you feel the buzz.");
        screen("move", "Move, then hold still", s.do, hint);
        still.reset();
        began = performance.now();
        let timedOut = false;
        while (!cancelled && el.isConnected) {
          const now = performance.now();
          clockState = { movement: s.movement, phase: "move", progress: (now - began) / (T.move_s * 1000) };
          showAngle();
          const a = live.angle();
          if (a != null && a >= 10 && still.seconds(now) >= T.hold_s) break;
          if (now - began > T.max_move_s * 1000) { timedOut = true; break; }
          await sleep(100);
        }
        if (cancelled || !el.isConnected) break;
        buzz("hold_done");

        // return (timed)
        const bar2 = h("div.progress", h("span"));
        screen("return", "Return", timedOut
          ? "Time's up for this one. Slowly come back to the start: forearm pointing up."
          : "Slowly come back to the start: forearm pointing up.", bar2);
        began = performance.now();
        while (performance.now() - began < T.return_s * 1000 && !cancelled && el.isConnected) {
          const p = (performance.now() - began) / (T.return_s * 1000);
          clockState = { movement: s.movement, phase: "return", progress: p };
          bar2.firstChild.style.width = `${Math.min(100, p * 100)}%`;
          showAngle();
          await sleep(100);
        }
        if (cancelled || !el.isConnected) break;
        steps.push({ movement: s.movement, start, end: Math.round(performance.now() - t0) });
      }
      recording = null;
      cleanup();
      if (cancelled) { toast("Stopped. Nothing was saved."); return intro(); }
      if (!el.isConnected) return;
      buzz("complete");
      mount(stage, h("h2", "All done ✓"), h("p.muted", `Working it out: sending ${capture.t.length.toLocaleString()} readings to the server.`));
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
    h("p.small.muted", "Rotations: the hand's position from the elbow, lying on your back. z points up (at the ceiling), x toward your head. "
      + "θ is measured from straight up, so it equals the rotation; φ = 0° is toward your head and 180° toward your legs. "
      + "Older checks with arm raises: θ = 180° is hanging down, and φ = 0° is the direction of your forward raise."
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
