// Health information form, shared by setup and the profile page.
// The server stores metric; imperial is converted here for display/entry.
import { api } from "./api.js";
import { h, tzTools } from "./ui.js";

const CM_PER_IN = 2.54, KG_PER_LB = 0.45359237;

function chipInput(name, label, values, placeholder) {
  const list = [...values];
  const wrap = h("div.chips");
  const input = h("input", { id: "f-" + name, placeholder, "aria-describedby": `h-${name}` });
  const draw = () => {
    wrap.replaceChildren(
      ...list.map((v, i) => h("span.chip", v, h("button", {
        type: "button", "aria-label": `Remove ${v}`, onclick: () => { list.splice(i, 1); draw(); input.focus(); },
      }, "×"))),
      input);
  };
  const add = () => {
    const v = input.value.trim().replace(/,$/, "");
    if (v && !list.includes(v)) list.push(v);
    input.value = "";
    draw();
    input.focus();
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); }
    if (e.key === "Backspace" && !input.value && list.length) { list.pop(); draw(); input.focus(); }
  });
  input.addEventListener("blur", () => { if (input.value.trim()) add(); });
  draw();
  return {
    el: h("div.field", h("label", { for: "f-" + name }, label), wrap,
      h("span.hint", { id: `h-${name}` }, "Press Enter after each one.")),
    value: () => (input.value.trim() ? [...list, input.value.trim()] : list),
  };
}

export async function profileForm({ submitLabel = "Save", onSaved }) {
  const p = await api.get("/api/profile");
  const mine = (await api.get("/api/me")).settings || {};
  p.tz = mine.tz; p.tz_manual = mine.tz_manual;
  let units = p.units || "metric";

  const birth = h("input", { id: "f-birth", type: "date", name: "birth_date", value: p.birth_date || "", max: new Date().toISOString().slice(0, 10) });
  const sex = h("select", { id: "f-sex" },
    [["", "Choose…"], ["female", "Female"], ["male", "Male"], ["intersex", "Intersex"], ["prefer_not", "Prefer not to say"]]
      .map(([v, l]) => h("option", { value: v, selected: (p.sex || "") === v }, l)));

  const heightBox = h("div.row", { style: { flexWrap: "nowrap", gap: "8px" } });
  const weightBox = h("div");
  const hCm = h("input", { id: "f-height", type: "number", min: 50, max: 260, step: "0.1", inputmode: "decimal" });
  const hFt = h("input", { id: "f-height", type: "number", min: 1, max: 8, "aria-label": "Feet" });
  const hIn = h("input", { type: "number", min: 0, max: 11.9, step: "0.1", "aria-label": "Inches" });
  const w = h("input", { id: "f-weight", type: "number", min: 20, max: 900, step: "0.1", inputmode: "decimal" });
  const hLabel = h("label", { for: "f-height" });
  const wLabel = h("label", { for: "f-weight" });

  let cm = p.height_cm, kg = p.weight_kg;
  const readBack = () => {
    if (units === "metric") { cm = hCm.value ? +hCm.value : null; kg = w.value ? +w.value : null; }
    else {
      cm = hFt.value || hIn.value ? ((+hFt.value || 0) * 12 + (+hIn.value || 0)) * CM_PER_IN : null;
      kg = w.value ? +w.value * KG_PER_LB : null;
    }
  };
  const drawUnits = () => {
    if (units === "metric") {
      hLabel.textContent = "Height (cm) *"; wLabel.textContent = "Weight (kg) *";
      hCm.value = cm ? Math.round(cm * 10) / 10 : "";
      w.value = kg ? Math.round(kg * 10) / 10 : "";
      heightBox.replaceChildren(hCm);
    } else {
      hLabel.textContent = "Height (ft, in) *"; wLabel.textContent = "Weight (lb) *";
      const totalIn = cm ? cm / CM_PER_IN : null;
      hFt.value = totalIn ? Math.floor(totalIn / 12) : "";
      hIn.value = totalIn ? Math.round((totalIn % 12) * 10) / 10 : "";
      w.value = kg ? Math.round((kg / KG_PER_LB) * 10) / 10 : "";
      heightBox.replaceChildren(hFt, hIn);
    }
    unitBtns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.u === units)));
  };
  const unitBtns = [["metric", "Metric"], ["imperial", "Imperial"]].map(([u, l]) =>
    h("button", { type: "button", "data-u": u, onclick: () => { readBack(); units = u; drawUnits(); } }, l));
  weightBox.append(w);
  drawUnits();

  const conditions = chipInput("conditions", "Health conditions", p.conditions || [], "e.g. asthma");
  const meds = chipInput("medications", "Medications", p.medications || [], "e.g. metformin 500mg");
  const allergies = chipInput("allergies", "Allergies", p.allergies || [], "e.g. penicillin");
  const eName = h("input", { id: "f-ename", value: p.emergency_name || "", autocomplete: "off", maxlength: 80 });
  const ePhone = h("input", { id: "f-ephone", type: "tel", value: p.emergency_phone || "", autocomplete: "off", maxlength: 30 });
  const steps = h("input", { id: "f-steps", type: "number", min: 1000, max: 50000, step: 500, value: p.goal_steps || "", placeholder: "8000" });
  const sleepH = h("input", { id: "f-sleep", type: "number", min: 4, max: 12, step: 0.5, value: p.goal_sleep_min ? p.goal_sleep_min / 60 : "", placeholder: "8" });

  // Time zone: lets people in a group see each other's local time and keeps bedtime nudges on the right clock.
  const detected = tzTools.detect();
  const zones = [...new Set([p.tz || detected, detected, ...tzTools.all()])].filter(Boolean);
  const tzSel = h("select", { id: "f-tz" }, zones.map((z) => h("option", { value: z, selected: z === (p.tz || detected) }, z.replace(/_/g, " "))));
  const tzNow = h("span.hint");
  const showNow = () => { tzNow.textContent = `It's ${tzTools.clock(tzSel.value) || "–"} there now.`; };
  let tzTouched = !!p.tz_manual;
  tzSel.addEventListener("change", () => { tzTouched = true; showNow(); });
  showNow();
  const tzField = h("div.field.tz-field", h("label", { for: "f-tz" }, "Your time zone"),
    h("div.tz-row", tzSel, h("button.btn.ghost", { type: "button", onclick: () => { tzSel.value = detected; tzTouched = true; showNow(); } }, "Use this device's")),
    h("span.hint", "People in your groups see your local time, and reminders follow it. "), tzNow);

  const err = h("p.field-error", { role: "alert" });
  const btn = h("button.btn", { type: "submit" }, submitLabel);
  const fld = (label, input, hint) => h("div.field", typeof label === "string" ? h("label", { for: input.id }, label) : label, input, hint && h("span.hint", hint));

  const form = h("form.stack", { novalidate: true },
    h("section.card.stack",
      h("div.card-head", h("h2", "About you"), h("span.sub", "* required"), h("div.seg", { role: "group", "aria-label": "Units" }, unitBtns)),
      h("div.fields",
        fld("Date of birth *", birth),
        fld("Sex *", sex, "Used for heart-rate and sleep norms."),
        fld(hLabel, heightBox),
        fld(wLabel, weightBox),
        tzField)),
    h("section.card.stack",
      h("div.card-head", h("h2", "Health background"), h("span.sub", "Optional. Only you can see this.")),
      conditions.el, meds.el, allergies.el),
    h("section.card.stack",
      h("div.card-head", h("h2", "Goals"), h("span.sub", "Leave blank to use your band's goals.")),
      h("div.fields", fld("Daily steps", steps), fld("Sleep (hours a night)", sleepH))),
    h("section.card.stack",
      h("div.card-head", h("h2", "Emergency contact"), h("span.sub", "Optional")),
      h("div.fields", fld("Name", eName), fld("Phone", ePhone))),
    err,
    h("div.row", h("span.spacer"), btn));

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.textContent = "";
    readBack();
    const missing = [[birth.value, "date of birth", birth], [sex.value, "sex", sex], [cm, "height", units === "metric" ? hCm : hFt],
      [kg, "weight", w]].filter(([v]) => !v);
    if (missing.length) {
      err.textContent = `Please fill in your ${missing.map((m) => m[1]).join(", ")}.`;
      missing[0][2].focus();
      return;
    }
    btn.disabled = true;
    try {
      const saved = await api.put("/api/profile", {
        birth_date: birth.value || null,
        sex: sex.value || null,
        height_cm: cm ? Math.round(cm * 10) / 10 : null,
        weight_kg: kg ? Math.round(kg * 10) / 10 : null,
        units,
        conditions: conditions.value(),
        medications: meds.value(),
        allergies: allergies.value(),
        emergency_name: eName.value.trim() || null,
        emergency_phone: ePhone.value.trim() || null,
        goal_steps: steps.value ? Math.round(+steps.value) : null,
        goal_sleep_min: sleepH.value ? Math.round(+sleepH.value * 60) : null,
      });
      await api.post("/api/me/timezone", { tz: tzSel.value, manual: tzTouched });
      await onSaved?.(saved);
    } catch (ex) {
      err.textContent = ex.message;
    } finally {
      btn.disabled = false;
    }
  });
  return form;
}
