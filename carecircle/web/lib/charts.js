// Hand-rolled SVG charts (no dependencies). Thin marks, 4px rounded data-ends
// anchored to the baseline, 2px gaps, recessive grid, hover tooltip on every
// chart. Charts re-render at the container's real pixel width, so text never
// scales with the viewBox.

const NS = "http://www.w3.org/2000/svg";

function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v);
  for (const k of kids) if (k != null) el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return el;
}

// ---------- tooltip (one per page)
let tipEl;
function tip(evt, html) {
  if (!tipEl) {
    tipEl = document.createElement("div");
    tipEl.className = "tooltip";
    tipEl.setAttribute("role", "tooltip");
    document.body.append(tipEl);
  }
  if (!html) { tipEl.hidden = true; return; }
  tipEl.hidden = false;
  tipEl.innerHTML = html; // callers escape data via esc()
  tipEl.style.left = `${evt.clientX}px`;
  tipEl.style.top = `${evt.clientY}px`;
}
export const esc = (v) => String(v).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function niceMax(v) {
  if (!v || v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

function responsive(container, draw) {
  const wrap = document.createElement("div");
  wrap.className = "chart";
  container.append(wrap);
  let last = 0;
  const render = () => {
    const w = Math.round(wrap.clientWidth);
    if (!w || w === last) return;
    last = w;
    wrap.replaceChildren(draw(w));
  };
  new ResizeObserver(render).observe(wrap);
  requestAnimationFrame(render);
  return wrap;
}

function roundedBar(x, y, w, h, r = 4) {
  if (h <= 0) return "";
  r = Math.min(r, w / 2, h);
  const y0 = y + h;
  return `M${x},${y0}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y0}Z`;
}

// ---------- vertical bars over days, optional goal line
// data: [{key, label, value, tip}] ; opts: {height, color, goal, goalLabel, format, ariaLabel}
export function barChart(container, data, opts = {}) {
  const H = opts.height || 180, pad = { t: 12, r: 8, b: 24, l: 40 };
  return responsive(container, (W) => {
    const vals = data.map((d) => d.value ?? 0);
    const max = niceMax(Math.max(...vals, opts.goal || 0) * 1.05);
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    const band = iw / data.length, bw = Math.max(4, Math.min(28, band - 2));
    const y = (v) => pad.t + ih - (v / max) * ih;
    const svg = s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.ariaLabel || "" });
    for (const t of [0, max / 2, max]) {
      svg.append(s("line", { class: t ? "gridline" : "axis-line", x1: pad.l, x2: W - pad.r, y1: y(t), y2: y(t) }));
      svg.append(s("text", { x: pad.l - 8, y: y(t) + 4, "text-anchor": "end" }, (opts.axisFormat || opts.format || String)(t)));
    }
    const step = Math.ceil(data.length / Math.max(1, Math.floor(iw / 44)));
    const bars = [];
    data.forEach((d, i) => {
      const cx = pad.l + band * i + band / 2;
      if (d.value != null) {
        const p = s("path", { class: "bar", d: roundedBar(cx - bw / 2, y(d.value), bw, pad.t + ih - y(d.value)), fill: opts.color || "var(--series-1)" });
        svg.append(p);
        bars[i] = p;
      }
      if (i % step === 0 || i === data.length - 1) svg.append(s("text", { x: cx, y: H - 6, "text-anchor": "middle" }, d.label));
    });
    if (opts.goal) {
      svg.append(s("line", { class: "goal", x1: pad.l, x2: W - pad.r, y1: y(opts.goal), y2: y(opts.goal) }));
      svg.append(s("text", { class: "goal-label", x: W - pad.r, y: y(opts.goal) - 5, "text-anchor": "end" }, opts.goalLabel || "Goal"));
    }
    // hit targets: full column, wider than the mark
    data.forEach((d, i) => {
      const r = s("rect", { class: "hit", x: pad.l + band * i, y: pad.t, width: band, height: ih });
      r.addEventListener("mousemove", (e) => {
        bars.forEach((b, j) => b && b.classList.toggle("dim", j !== i));
        tip(e, d.tip ?? `<b>${esc(d.label)}</b><br>${d.value == null ? "No data" : esc((opts.format || String)(d.value))}`);
      });
      r.addEventListener("mouseleave", () => { bars.forEach((b) => b && b.classList.remove("dim")); tip(null); });
      svg.append(r);
    });
    return svg;
  });
}

// ---------- single-series line with crosshair
export function lineChart(container, data, opts = {}) {
  const H = opts.height || 150, pad = { t: 12, r: 12, b: 24, l: 40 };
  return responsive(container, (W) => {
    const pts = data.filter((d) => d.value != null);
    const vals = pts.map((d) => d.value);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (!pts.length) { lo = 0; hi = 1; }
    const span = Math.max(hi - lo, Math.abs(hi) * 0.1, 2);
    lo = Math.floor(lo - span * 0.25); hi = Math.ceil(hi + span * 0.25);
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    const x = (i) => pad.l + (data.length < 2 ? iw / 2 : (i / (data.length - 1)) * iw);
    const y = (v) => pad.t + ih - ((v - lo) / (hi - lo)) * ih;
    const svg = s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.ariaLabel || "" });
    for (const t of [lo, (lo + hi) / 2, hi]) {
      svg.append(s("line", { class: t === lo ? "axis-line" : "gridline", x1: pad.l, x2: W - pad.r, y1: y(t), y2: y(t) }));
      svg.append(s("text", { x: pad.l - 8, y: y(t) + 4, "text-anchor": "end" }, Math.round(t)));
    }
    const step = Math.ceil(data.length / Math.max(1, Math.floor(iw / 44)));
    data.forEach((d, i) => {
      if (i % step === 0 || i === data.length - 1) svg.append(s("text", { x: x(i), y: H - 6, "text-anchor": "middle" }, d.label));
    });
    // break the line where days are missing
    let path = "", pen = false;
    data.forEach((d, i) => {
      if (d.value == null) { pen = false; return; }
      path += `${pen ? "L" : "M"}${x(i)},${y(d.value)}`;
      pen = true;
    });
    const color = opts.color || "var(--series-1)";
    svg.append(s("path", { d: path, fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    const lastI = data.map((d) => d.value != null).lastIndexOf(true);
    if (lastI >= 0) {
      svg.append(s("circle", { cx: x(lastI), cy: y(data[lastI].value), r: 4, fill: color, stroke: "var(--surface)", "stroke-width": 2 }));
    }
    const cross = s("line", { class: "crosshair", y1: pad.t, y2: pad.t + ih, visibility: "hidden" });
    const dot = s("circle", { r: 4, fill: color, stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" });
    svg.append(cross, dot);
    const hit = s("rect", { class: "hit", x: pad.l, y: pad.t, width: iw, height: ih });
    hit.addEventListener("mousemove", (e) => {
      const r = svg.getBoundingClientRect();
      const i = Math.max(0, Math.min(data.length - 1, Math.round(((e.clientX - r.left - pad.l) / iw) * (data.length - 1))));
      const d = data[i];
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      if (d.value != null) { dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(d.value)); dot.setAttribute("visibility", "visible"); }
      else dot.setAttribute("visibility", "hidden");
      tip(e, `<b>${esc(d.tipLabel || d.label)}</b><br>${d.value == null ? "No data" : esc((opts.format || String)(d.value))}`);
    });
    hit.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); tip(null); });
    svg.append(hit);
    return svg;
  });
}

// ---------- sparkline for stat tiles (no axes; last point marked)
export function sparkline(values, opts = {}) {
  const W = opts.width || 140, H = opts.height || 32;
  const pts = values.map((v, i) => [i, v]).filter(([, v]) => v != null);
  const svg = s("svg", { class: "spark", width: W, height: H, viewBox: `0 0 ${W} ${H}`, "aria-hidden": "true" });
  if (pts.length < 2) return svg;
  const vs = pts.map(([, v]) => v), lo = Math.min(...vs), hi = Math.max(...vs), sp = hi - lo || 1;
  const x = (i) => 3 + (i / (values.length - 1)) * (W - 6);
  const y = (v) => H - 4 - ((v - lo) / sp) * (H - 8);
  const d = pts.map(([i, v], k) => `${k ? "L" : "M"}${x(i)},${y(v)}`).join("");
  const color = opts.color || "var(--series-1)";
  svg.append(s("path", { d, fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
  const [li, lv] = pts[pts.length - 1];
  svg.append(s("circle", { cx: x(li), cy: y(lv), r: 3, fill: color }));
  return svg;
}

// ---------- one horizontal segmented bar (e.g. sleep stages), direct-labeled
// segs: [{label, value, color}]
export function segmentBar(container, segs, opts = {}) {
  const H = 46;
  return responsive(container, (W) => {
    const total = segs.reduce((a, b) => a + (b.value || 0), 0) || 1;
    const svg = s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.ariaLabel || "" });
    let x = 0;
    segs.forEach((seg, i) => {
      const w = ((seg.value || 0) / total) * W;
      if (w <= 0) return;
      const gap = i < segs.length - 1 ? 2 : 0;
      const first = x === 0, last = i === segs.length - 1 || segs.slice(i + 1).every((t) => !t.value);
      const rx = 4, bw = Math.max(1, w - gap), y = 0, hh = 22;
      // round only the outer ends of the whole bar
      const d = `M${x + (first ? rx : 0)},${y}H${x + bw - (last ? rx : 0)}${last ? `Q${x + bw},${y} ${x + bw},${y + rx}V${y + hh - rx}Q${x + bw},${y + hh} ${x + bw - rx},${y + hh}` : `V${y + hh}`}H${x + (first ? rx : 0)}${first ? `Q${x},${y + hh} ${x},${y + hh - rx}V${y + rx}Q${x},${y} ${x + rx},${y}` : `V${y}`}Z`;
      const p = s("path", { d, fill: seg.color });
      const pct = Math.round(((seg.value || 0) / total) * 100);
      const hit = s("rect", { class: "hit", x, y: 0, width: w, height: H });
      hit.addEventListener("mousemove", (e) => tip(e, `<b>${esc(seg.label)}</b><br>${esc(opts.format ? opts.format(seg.value) : seg.value)} · ${pct}%`));
      hit.addEventListener("mouseleave", () => tip(null));
      svg.append(p);
      if (w > 56) svg.append(s("text", { x: x + 2, y: 38 }, `${seg.label} ${pct}%`));
      svg.append(hit);
      x += w;
    });
    return svg;
  });
}
