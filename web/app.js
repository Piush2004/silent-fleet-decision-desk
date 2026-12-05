"use strict";
let readonly = false;
const view = document.getElementById("view");
const tip = document.getElementById("tip");
const NS = "http://www.w3.org/2000/svg";
const OUTCOME = { o: "Stayed on", e: "Battery empty", t: "Switched off with charge left" };
const CODE = { on: "o", empty: "e", tripped: "t" };
const FAULT = { E01: "Overload", E02: "Over-temperature", E03: "Low-battery shutdown", E04: "Cell imbalance", E05: "Mains out of range", E06: "Sensor fault" };
const ACTIONS = [["contacted", "Contacted"], ["visit_scheduled", "Visit scheduled"], ["diagnosis_fault_found", "Diagnosis: fault found"],
  ["diagnosis_no_fault", "Diagnosis: no fault"], ["approve_hardware", "Technician approves new hardware"], ["repair_recommended", "Repair recommended"],
  ["replacement_considered", "Replacement considered"], ["resolved", "Resolved"], ["disagree", "I disagree with this alert"], ["escalate_p1", "Escalate to P1 (safety)"]];
const MONTHS = "May Jun Jul Aug Sep Oct Nov Dec Jan Feb Mar Apr".split(" ");
const missing = (x) => x === null || x === undefined;
const rs = (x) => missing(x) ? "not calculated" : "Rs " + Math.round(x).toLocaleString("en-IN");
const price = (x) => missing(x) ? "not priced" : rs(x);
const pct = (x) => missing(x) ? "no data" : Math.round(x * 100) + "%";
const five = (x) => missing(x) ? "not calculated" : x < 0 ? `${rs(-x)} ahead` : rs(x);
const saves = (x) => missing(x) ? "not calculated" : x < 0 ? `${rs(-x)} less` : rs(x);
const payback = (x) => x["Payback (months)"] ? `${x["Payback (months)"]} months` : x["Pay today (Rs)"] === 0 ? "nothing spent"
  : missing(x["Pay today (Rs)"]) ? "not calculable: no price" : missing(x["Saves per month (Rs)"]) ? "not calculable: no tariff"
  : x["Saves per month (Rs)"] < 0 ? "none: costs monthly" : "none: saves no money";
const day = (iso) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

// Build DOM nodes; text is always inserted as text, never as HTML.
function el(tag, attrs = {}, ...kids) {
  const node = ["svg", "rect", "text", "path", "line"].includes(tag) ? document.createElementNS(NS, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && !missing(v)) node.setAttribute(k, v === true ? "" : v);
  }
  put(node, ...kids);
  return node;
}
// Replace a node's children; nested lists are flattened and empty values skipped.
function put(node, ...kids) {
  node.replaceChildren(...kids.flat(Infinity).filter((c) => !missing(c) && c !== false));
}
// KPI strip: a big number, a plain name, and one line saying what it means. A tone adds a colour bar; words carry the meaning.
const kpi = (value, label, hint, tone, onclick) => el(onclick ? "button" : "div",
  { class: "kpi" + (tone ? ` ${tone}` : ""), type: onclick ? "button" : null, onclick },
  el("b", {}, value), el("span", { class: "kpi-label" }, label), hint ? el("span", { class: "kpi-hint" }, hint) : null);
const kpis = (...items) => el("div", { class: "kpis" }, items);
const bullets = (items) => el("ul", { class: "bul" }, items.map((t) => el("li", {}, t)));

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    throw new Error(Array.isArray(d) ? d.map((x) => `${x.loc.at(-1)}: ${x.msg}`).join("; ") : d || `Request failed (${res.status})`);
  }
  return data;
}

function showTip(ev, text) {
  tip.textContent = text;
  tip.hidden = false;
  tip.style.left = Math.min(ev.clientX + 12, innerWidth - 270) + "px";
  tip.style.top = ev.clientY + 14 + "px";
}
function hover(node, text) {
  node.addEventListener("pointermove", (ev) => showTip(ev, text));
  node.addEventListener("pointerleave", () => { tip.hidden = true; });
  return node;
}

// ---------- the year of power cuts ----------
const START = Date.parse("2025-05-01T00:00:00"), END = Date.parse("2026-05-01T00:00:00");

function strip(cuts, outcomes, label) {
  const W = 800, H = 56;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H + 18}`, class: "strip", role: "img" });
  const count = { o: 0, e: 0, t: 0 };
  for (const c of outcomes) count[c]++;
  svg.setAttribute("aria-label", `${label}: stayed on ${count.o}, battery empty ${count.e}, switched off ${count.t}`);
  svg.append(el("line", { x1: 0, y1: H, x2: W, y2: H, stroke: "#9db0b0" }));
  cuts.forEach((c, i) => {
    const o = outcomes[i] || "e";
    const x = ((Date.parse(c.start) - START) / (END - START)) * W;
    const h = o === "o" ? 18 : o === "e" ? 52 : 36; // height repeats the colour, for colour-blind readers
    svg.append(hover(el("rect", { x, y: H - h, width: 2.4, height: h, class: o }), `${day(c.start)}, about ${Math.round(c.hours * 60)} min. ${OUTCOME[o]}`));
  });
  MONTHS.forEach((m, i) => svg.append(el("text", { x: (i * W) / 12 + 2, y: H + 14 }, m)));
  return el("figure", {}, el("figcaption", {}, el("b", {}, label), ` ${count.o} of ${outcomes.length} cuts stayed on`), svg);
}

const legend = () => el("div", { class: "legend" }, ["o", "t", "e"].map((k) =>
  el("span", {}, el("i", { style: `background:var(--${k === "o" ? "ok" : k === "e" ? "empty" : "trip"})` }), OUTCOME[k])));

function line(days, key, label, unit) {
  const pts = days.filter((d) => !missing(d[key]));
  if (pts.length < 2) return null;
  const W = 800, H = 90;
  const vals = pts.map((d) => d[key]), lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  const x = (d) => ((Date.parse(d.date) - START) / (END - START)) * W;
  const y = (d) => H - 6 - ((d[key] - lo) / span) * (H - 16);
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${label}, from ${vals[0]} to ${vals.at(-1)} ${unit}` },
    el("path", { d: pts.map((d, i) => `${i ? "L" : "M"}${x(d).toFixed(1)} ${y(d).toFixed(1)}`).join(""), fill: "none", stroke: "var(--bar)", "stroke-width": 2 }));
  svg.addEventListener("pointermove", (ev) => {
    const box = svg.getBoundingClientRect();
    const at = START + ((ev.clientX - box.left) / box.width) * (END - START);
    const d = pts.reduce((best, p) => Math.abs(Date.parse(p.date) - at) < Math.abs(Date.parse(best.date) - at) ? p : best);
    showTip(ev, `${day(d.date)}: ${d[key]} ${unit}`);
  });
  svg.addEventListener("pointerleave", () => { tip.hidden = true; });
  return el("figure", {}, el("figcaption", {}, `${label}: ${vals[0]} then ${vals.at(-1)} ${unit} (range ${lo} to ${hi})`), svg);
}

// ---------- service desk ----------
async function callPage(wanted, stale) {
  const { calls, window: span, cases } = await api("/api/calls");
  const top = el("div");
  if (stale()) return;
  let filter = "All", query = "";
  let current = calls.some((c) => c.device_id === wanted) ? wanted : calls[0]?.device_id;
  const list = el("ul", { class: "queue" });
  const detail = el("section", { class: "panel" });

  const shown = () => calls.filter((c) => (filter === "All" || c.priority.startsWith(filter))
    && `${c.device_id} ${c.area} ${c.problem}`.toLowerCase().includes(query));
  function drawList() {
    put(list, shown().length ? shown().map((c) => el("li", {},
      el("button", { "aria-pressed": String(c.device_id === current), onclick: () => { current = c.device_id; drawList(); drawDetail(); } },
        el("span", { class: "lamp " + (c.priority.startsWith("P1") || c.priority.startsWith("P2") ? "now" : c.priority.startsWith("P3") ? "week" : "") }),
        el("span", {}, el("b", {}, `${c.device_id}, ${c.area}`), el("br"), c.problem),
        el("span", { class: "tag" }, c.priority.split(" ")[0], el("br"), c.case.state)))) : el("li", { class: "panel muted" }, "No alerts match."));
  }

  async function drawDetail() {
    const id = current;
    const call = calls.find((c) => c.device_id === id);
    if (!call) return;
    const u = await api(`/api/units/${id}`);
    if (id !== current) return; // a later click won
    const message = el("blockquote", { lang: "en" }, u.messages.en);
    const copied = el("span", { class: "small muted", role: "status" });
    const draftNote = el("p", { class: "small muted" });
    const langs = [["en", "English"], ["hi", "Hindi"], ["kn", "Kannada"]].map(([code, name]) => el("button", {
      "aria-pressed": String(code === "en"),
      onclick: (ev) => {
        message.lang = code; message.textContent = u.messages[code];
        langs.forEach((b) => b.setAttribute("aria-pressed", String(b === ev.target)));
        draftNote.textContent = code === "en" ? "" : "Draft translation. Ask a native speaker to check it before sending.";
      },
    }, name));

    const about = () => `${id}, ${u.area}. ${u.model}, ${u.battery}. ${call.priority}. Last reading ${u.last_seen}. ` +
      `${u.coverage_pct}% of expected readings${call.confidence === "lower" ? " (lower confidence)" : ""}.`;
    const header = el("p", { class: "muted" }, about());
    const author = el("input", { type: "text", maxlength: 80, value: localStorage.getItem("author") || "" });
    const action = el("select", {}, ACTIONS.map(([v, t]) => el("option", { value: v }, t)));
    const note = el("textarea", { rows: 2, maxlength: 500 });
    const status = el("p", { role: "status", class: "small" });
    const past = el("ul", { class: "bul small" });
    const stateLine = el("p", {});
    const drawCase = (history, state) => {
      put(stateLine, el("b", {}, `Case: ${state.state}. `), state.hardware_released ? "New hardware may be considered." : "New hardware is held until a diagnosis or a technician's approval.");
      put(past, history.length ? history.map((e) => el("li", {}, `${day(e.at)}, ${e.author}: ${ACTIONS.find((x) => x[0] === e.action)?.[1]}. ${e.note}`))
        : el("li", {}, "No entries yet. This is a screening alert, not a confirmed fault."));
    };
    drawCase(u.history, u.case);
    const save = el("button", { class: "primary", disabled: readonly, onclick: async () => {
      try {
        const res = await api(`/api/units/${id}/log`, { action: action.value, author: author.value, note: note.value });
        localStorage.setItem("author", author.value);
        u.history.push(res.entry); call.case = res.case;
        if (res.case.p1) call.priority = "P1 immediate";
        header.textContent = about();
        drawCase(u.history, res.case); drawList(); note.value = ""; status.textContent = "Saved.";
        Object.assign(cases, (await api("/api/calls")).cases); drawTop();
      } catch (err) { status.textContent = `Not saved. ${err.message}`; }
    } }, "Add to case log");

    put(detail,
      el("h1", {}, call.problem),
      header,
      u.battery_change_on ? el("p", { class: "note" }, `Readings from ${day(u.battery_change_on)} are consistent with a battery change. No service record confirms it.`) : null,
      el("h2", {}, "Say this"),
      el("div", { class: "row" }, langs, el("button", { onclick: async () => {
        try { await navigator.clipboard.writeText(message.textContent); copied.textContent = "Message copied"; }
        catch { copied.textContent = "Copy blocked: select the text instead"; }
      } }, "Copy message"), copied),
      message, draftNote,
      el("h2", {}, "Ask on the call"), el("p", {}, call.questions),
      el("h2", {}, "Next step"),
      el("p", {}, `${call.action}. Visit price: ${missing(call.cost_inr) ? "not in the catalogue" : rs(call.cost_inr) + " (settings audit)"}.`),
      el("h2", {}, `Why this alert (screening window ${span})`),
      bullets(call.evidence.split(" | ")),
      u.fault_windows.length ? [el("p", { class: "small muted" }, "Fault codes the unit reported over the data year, as observed segments:"),
        bullets(u.fault_windows.map((f) => `${FAULT[f.code]}: ${f.segments} segments (${f.continuity_unknown} with continuity unknown), ${f.first} to ${f.last}` +
          (f.at_last_reading ? ", present at the last reading" : "")))] : el("p", { class: "small muted" }, "This model reported no fault segments. Some models never report faults."),
      u.cuts.length ? [strip(u.cuts, u.cuts.map((c) => CODE[c.kind]), "Their recorded year."), legend()] : null,
      line(u.days, "cell_imbalance_mv", "Gap between best and worst cell", "mV"),
      line(u.days, "battery_soh_pct", "Battery-reported health", "%"),
      el("h2", {}, "Case"), stateLine, past,
      el("label", {}, "Your name", author), el("label", {}, "What happened", action), el("label", {}, "Note (needed for diagnosis, approval, disagreement, P1)", note),
      el("div", { class: "row", style: "margin-top:8px" }, save, status),
      readonly ? el("p", { class: "note" }, "Online demo: saving is switched off. On a local copy, staff entries are stored with name and time.") : null);
  }

  const filters = ["All", "P1", "P2", "P3", "P4"].map((f) => el("button", {
    "aria-pressed": String(f === filter), onclick: () => show(f),
  }, f));
  function show(f) {
    filter = f;
    filters.forEach((b) => b.setAttribute("aria-pressed", String(b.textContent === f)));
    drawList();
  }
  function drawTop() {
    const level = (p) => calls.filter((c) => c.priority.startsWith(p)).length;
    put(top, kpis(
      kpi(String(calls.length), "Units to check", "Warnings, not proven faults. Press to see all.", null, () => show("All")),
      kpi(String(level("P2")), "High priority", "Backup ran out or switched off often. Call first.", "bad", () => show("P2")),
      kpi(String(level("P3")), "Medium priority", "Overload, setting or battery signs. Call next.", "warn", () => show("P3")),
      kpi(String(level("P1")), "Safety escalations", "Set only by a named person.", level("P1") ? "bad" : null, () => show("P1")),
      kpi(cases.investigated ? `${cases.confirmed} of ${cases.investigated}` : "0", "Faults confirmed",
        cases.investigated ? "Of the units looked into." : "No unit looked into yet.", "good")));
  }
  const search = el("input", { type: "text", placeholder: "Search unit, area or problem", "aria-label": "Search alerts",
    oninput: (ev) => { query = ev.target.value.toLowerCase(); drawList(); } });
  put(view, top, el("div", { class: "split" },
    el("section", {}, el("h1", {}, `${calls.length} screening alerts`),
      el("p", { class: "muted small" }, `From readings up to 30 April 2026. P1 is set only by a person.`),
      el("div", { class: "row" }, filters), el("div", { style: "margin-top:8px" }, search), list,
      el("p", { class: "small muted", style: "margin-top:8px" }, "Real calling needs a CRM: the data has no names or phone numbers.")),
    detail));
  drawTop();
  drawList();
  drawDetail();
}

// ---------- areas ----------
function columns(values, names, label, unit, extra) {
  const W = 400, H = 90, max = Math.max(...values.map((v) => v || 0), 0.001), step = W / values.length;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H + 18}`, role: "img", "aria-label": label });
  values.forEach((v, i) => {
    const h = ((v || 0) / max) * H;
    svg.append(hover(el("rect", { x: i * step + 1, y: H - h, width: step - 2, height: Math.max(h, 1), rx: 2, fill: "var(--bar)" }),
      `${names[i]}: ${missing(v) ? "no data" : v + " " + unit}${extra ? `, coverage ${extra[i]}%` : ""}`));
    if (values.length <= 12 || i % 3 === 0) svg.append(el("text", { x: i * step + 2, y: H + 14 }, names[i]));
  });
  return el("figure", {}, el("figcaption", {}, label), svg);
}

async function wherePage(_, stale) {
  const areas = await api("/api/areas");
  if (stale()) return;
  let mode = "sales", current = areas[0].area;
  const bars = el("ul", { class: "bars" });
  const detail = el("section", { class: "panel" });
  const title = el("p", { class: "muted small" });
  const value = (a) => mode === "sales" ? a.off_sample_share * 100 : (a.units_with_alert / a.units) * 100;
  const label = (a) => mode === "sales" ? `${(a.off_sample_share * 100).toFixed(2)}%` : `${a.units_with_alert} of ${a.units}`;
  function draw() {
    title.textContent = mode === "sales"
      ? "Sales pilot hypothesis: share of valid readings with no mains, middle unit per area. Exposure is not demand."
      : "Service pilot: units with a P2 or P3 screening alert. Alerts are not confirmed faults.";
    const sorted = [...areas].sort((x, y) => value(y) - value(x));
    const max = Math.max(...areas.map(value), 0.001);
    put(bars, sorted.map((a) => el("li", {}, el("button", { "aria-pressed": String(a.area === current), onclick: () => { current = a.area; draw(); } },
      el("span", {}, a.area, a.limited_sample ? el("span", { class: "tag" }, " few units") : null),
      el("span", { class: "track" }, el("i", { style: `width:${(value(a) / max) * 100}%` })), el("span", {}, label(a))))));
    const a = areas.find((x) => x.area === current);
    const mix = [[a.home_ups, "home UPS"], [a.solar_hybrid, "solar hybrid"], [a.grid_tie, "grid-tie"]].filter((m) => m[0]).map((m) => `${m[0]} ${m[1]}`).join(", ");
    put(detail,
      el("h1", {}, a.area),
      el("p", { class: "muted" }, `${a.area_type}. ${a.units} connected units: ${mix}. Middle battery age ${missing(a.battery_age_years) ? "unknown" : a.battery_age_years.toFixed(1) + " years"}.${a.limited_sample ? " Limited sample." : ""}`),
      el("blockquote", {}, a.sell),
      kpis(
        kpi(missing(a.est_off_hours_month) ? "not shown" : `${a.est_off_hours_month.toFixed(1)} h`, "Without power each month", "Estimate from 5-minute readings."),
        kpi(`${(a.off_sample_share * 100).toFixed(2)}%`, "Readings with no mains", "How often power was missing."),
        kpi(`${a.units_with_alert} of ${a.units}`, "Units needing service", "Units with a warning here.", a.units_with_alert ? "warn" : "good"),
        kpi(`${a.valid_coverage_pct.toFixed(1)}%`, "Data received", "Higher is more trustworthy.", "good")),
      el("p", { class: "small muted" }, "The monthly estimate multiplies the sample share by 730 hours and is shown only at 90% coverage or better. Readings are 5-minute snapshots and missing ones may not be random."),
      columns(a.monthly_share_pct, MONTHS, "Share of readings with no mains, by month (hover for coverage)", "%", a.monthly_coverage_pct),
      columns(a.by_hour, [...Array(24).keys()].map((h) => `${h}h`), "Recorded cuts by hour they start", "cuts"),
      a.area_type === "Commercial" ? el("p", { class: "note" }, "Commercial area: take the tariff code from each customer's bill.") : null,
      el("p", { class: "small muted" }, "Units here: " + a.unit_ids.join(", ")));
  }
  const modes = [["sales", "Sales pilot"], ["service", "Service pilot"]].map(([m, t]) => el("button", { "aria-pressed": String(m === mode),
    onclick: (ev) => { mode = m; modes.forEach((b) => b.setAttribute("aria-pressed", String(b === ev.target))); draw(); } }, t));
  const hours = (x) => missing(x.est_off_hours_month) ? "not shown" : `${x.est_off_hours_month.toFixed(1)} h`;
  const most = areas.reduce((m, x) => x.off_sample_share > m.off_sample_share ? x : m);
  const least = areas.reduce((m, x) => x.off_sample_share < m.off_sample_share ? x : m);
  const sum = (key) => areas.reduce((t, x) => t + x[key], 0);
  put(view, kpis(
    kpi(String(areas.length), "Areas compared", `${sum("units")} connected units, 3 to 7 in each.`),
    kpi(hours(most), `Most time without power: ${most.area}`, "A month. Try a backup offer here first.", "bad", () => { current = most.area; draw(); }),
    kpi(hours(least), `Least time without power: ${least.area}`, "A month. Do not push big backup here.", "good", () => { current = least.area; draw(); }),
    kpi(`${sum("units_with_alert")} of ${sum("units")}`, "Units needing service", "Across all areas. Not the same as demand.", "warn")),
  el("div", { class: "split wide" },
    el("section", {}, el("h1", {}, "Pilot to try first"), el("div", { class: "row" }, modes), title, bars), detail));
  draw();
}

// ---------- buying advice ----------
async function sellPage(_, stale) {
  const opt = await api("/api/options");
  if (stale()) return;
  const field = (label, input) => el("label", {}, label, input);
  const number = (value, step) => el("input", { type: "number", min: 0, step, value });
  const check = (label, on) => { const i = el("input", { type: "checkbox", checked: on }); return [i, el("label", { class: "check" }, i, label)]; };
  const choose = (pairs) => el("select", {}, pairs.map(([v, t]) => el("option", { value: v }, t)));

  const who = choose([["existing", "Existing customer"], ["walkin", "New walk-in"]]);
  const device = choose(opt.customers.map((c) => [c.device_id, `${c.device_id}, ${c.area}${c.demo ? " (example)" : ""}`]));
  const area = choose(opt.areas.map((a) => [a, a]));
  const discom = choose([["", "Not known"], ...opt.discoms.map((d) => [d, d])]);
  const code = choose([["", "Not known"], ...opt.tariff_codes.map((t) => [t.code, `${t.code}: ${t.who}`])]);
  const bill = number(2000, 100), units = number("", 10), budget = number(60000, 1000), roof = number(0, 5), hours = number(0, 0.5), extra = number(0, 50);
  const [gj, gjRow] = check("Gets free power under Gruha Jyothi", false);
  const [need, needRow] = check("Backup during power cuts is a must", true);
  const [solar, solarRow] = check("Already has solar panels", false);
  const picks = Object.entries(opt.appliances).map(([name, info]) => {
    const [i, row] = check(`${name}, about ${info.watts} W${info.motor ? ", motor" : ""}`, ["Wi-Fi router", "LED lights (6)", "Ceiling fans (3)"].includes(name));
    i.value = name;
    return [i, row];
  });
  const existingBox = el("div", {}, field("Their unit", device));
  const walkinBox = el("div", {}, field("Area", area), el("p", { style: "margin-top:12px" }, "Must never switch off"),
    picks.map(([, row]) => row), field("Anything else, in watts", extra), solarRow);
  const result = el("section", { class: "panel" });
  const go = el("button", { class: "primary", type: "submit", style: "margin-top:16px;width:100%" }, "Show the options");

  function fillDemo() {
    const d = opt.customers.find((x) => x.device_id === device.value)?.demo;
    bill.value = d?.bill ?? 2000; budget.value = d?.budget ?? 60000; roof.value = d?.roof_m2 ?? 0;
    discom.value = d?.discom ?? ""; code.value = d?.tariff_code ?? "";
    resetChoices();
  }
  function resetChoices() {   // nothing one customer chose carries to the next
    units.value = ""; hours.value = 0; extra.value = 0; gj.checked = false; need.checked = true; solar.checked = false;
  }
  function switchMode() {
    existingBox.hidden = who.value !== "existing";
    walkinBox.hidden = who.value !== "walkin";
    if (who.value === "walkin") {   // a new person: nothing carries over from the example customer
      bill.value = 2000; budget.value = 60000; roof.value = 20; discom.value = ""; code.value = "";
      resetChoices();
    }
    else fillDemo();
  }

  let ticket = 0;
  async function ask(ev) {
    ev?.preventDefault();
    const mine = ++ticket;
    go.disabled = true;
    const body = { mode: who.value, device_id: device.value, area: area.value, bill: bill.valueAsNumber, budget: budget.valueAsNumber,
      roof_m2: roof.valueAsNumber, discom: discom.value || null, tariff_code: code.value || null,
      units_kwh: Number.isNaN(units.valueAsNumber) ? null : units.valueAsNumber, backup_hours: hours.valueAsNumber || 0,
      gruha_jyothi: gj.checked, need_backup: need.checked, has_solar: solar.checked,
      appliances: picks.filter(([i]) => i.checked).map(([i]) => i.value), extra_watts: extra.valueAsNumber || 0 };
    try {
      if ([body.bill, body.budget, body.roof_m2].some(Number.isNaN)) throw new Error("Fill in bill, budget and roof (0 is fine).");
      const data = await api("/api/advise", body);
      if (mine === ticket) drawResult(data);
    } catch (err) {
      if (mine === ticket) put(result, el("p", { class: "error", role: "alert" }, err.message));
    } finally { go.disabled = false; }
  }

  function drawResult(data) {
    const today = data.options[0];
    let chosen = data.verdict ?? 0;
    const compare = el("div"), figures = el("div"), rows = el("tbody"), checks = el("div");
    const draw = () => {
      const o = data.options[chosen];
      const save = o["Saves per month (Rs)"];
      const cover = o["Cuts fully covered"], was = today.Outcomes.length ? today["Cuts fully covered"] : null;
      const months = o["Payback (months)"];
      put(figures, el("p", { class: "small muted" }, el("b", {}, o.Option), chosen === data.verdict ? " (our pick)" : " (you are comparing)"), kpis(
        kpi(pct(cover), "Power cuts you stay on", data.cuts.length ? `Today ${pct(was)}. We aim for 90% or more.` : "No cuts recorded.",
          cover >= 0.9 ? "good" : "bad"),
        kpi(price(o["Pay today (Rs)"]), "Pay today", "Before any subsidy. Extras not included."),
        kpi(missing(save) ? "not calculated" : rs(Math.abs(save)), missing(save) ? "Monthly effect" : save < 0 ? "You give up each month" : "You avoid each month",
          "Base energy charges only.", save < 0 ? "warn" : save > 0 ? "good" : null),
        kpi(months ? `${months} month${months === 1 ? "" : "s"}` : o["Pay today (Rs)"] === 0 ? "No cost" : missing(save) || missing(o["Pay today (Rs)"]) ? "Unknown" : "Never",
          "Money back in", months ? (months > 60 ? "Longer than our 60 month limit." : "Time to recover the price.")
            : o["Pay today (Rs)"] === 0 ? "Nothing is spent." : missing(o["Pay today (Rs)"]) ? "No price in the catalogue."
            : missing(save) ? "Tariff not given." : "This choice does not save money.", months && months > 60 ? "warn" : null),
        kpi(`${o["Backup hours"]} h`, "Backup when full", "At this home's usual load in a cut."),
        kpi(five(o["5-year net cost (Rs)"]), "Over 5 years", "Price plus new batteries, minus savings."),
        kpi(o.Status === "Meets requirements" ? "Ready" : o.Status === "Installer must confirm" ? "Check first" : o.Status === "Not suitable" ? "No" : "On hold",
          o.Status, o["Why not"] || "", o.Status === "Meets requirements" ? "good" : o.Status === "Not suitable" ? "bad" : "warn")));
      put(compare, data.cuts.length ? [strip(data.cuts, today.Outcomes, "Keep as is:"),
        chosen === 0 ? el("p", { class: "muted small" }, "Pick another option below to compare.") : strip(data.cuts, o.Outcomes, `${o.Option}:`), legend()]
        : el("p", { class: "muted" }, "No power cuts were recorded to replay."));
      put(checks, el("h2", {}, `Checks: ${o.Option}`), el("p", {}, el("b", {}, o.Status), o.Note ? `. ${o.Note}` : ""),
        o.checks.length ? bullets(o.checks.map((c) => `${c.check}: ${c.state === "pass" ? "passes" : c.state === "fail" ? "fails" : "not established"}. ${c.detail}`))
          : el("p", { class: "muted small" }, o["Why not"] || "Nothing to check."));
      put(rows, data.options.map((x, i) => el("tr", { class: i === data.verdict ? "pick" : null, "aria-selected": String(i === chosen) },
        el("td", {}, el("button", { type: "button", onclick: () => { chosen = i; draw(); } }, x.Option)),
        el("td", { class: "num" }, price(x["Pay today (Rs)"])), el("td", { class: "num" }, saves(x["Saves per month (Rs)"])),
        el("td", {}, payback(x)), el("td", { class: "num" }, pct(x["Cuts fully covered"])), el("td", { class: "num" }, five(x["5-year net cost (Rs)"])),
        el("td", {}, i === data.verdict ? el("b", {}, "Our pick. ") : null, x.Status, x["Why not"] ? el("div", { class: "small muted" }, x["Why not"]) : null))));
    };
    put(result,
      el("p", { class: "answer" + (data.verdict === null ? " refuse" : "") }, data.reason),
      data.deferred ? el("p", { class: "note noprint" }, "This unit has an open screening alert. Hardware is held until a diagnosis is logged in the service desk. ",
        el("a", { href: `#call/${device.value}` }, "Open the case")) : null,
      figures, compare, checks,
      el("h2", {}, "Every option"),
      el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ["Option", "Pay today", "Avoided a month", "Payback", "Cuts covered", "5 years", "Verdict"]
        .map((h, i) => el("th", { class: [1, 2, 4, 5].includes(i) ? "num" : null }, h)))), rows)),
      el("h2", {}, "What this answer rests on"),
      Object.entries(data.basis).map(([name, items]) => [el("h3", {}, name), bullets(items)]),
      el("h2", {}, "What would change our answer"),
      data.changes.length ? bullets(data.changes.map((c) => `If ${c.if}: ${c.then}.`)) : el("p", {}, "None of our test changes flips it."),
      el("p", { class: "small muted", style: "margin-top:14px" }, "Estimates from past data. Catalogue prices exclude installation extras. Not a quotation."),
      el("button", { class: "noprint", style: "margin-top:10px", onclick: () => print() }, "Print for the customer"));
    draw();
  }

  who.addEventListener("change", () => { switchMode(); ask(); });
  device.addEventListener("change", () => { fillDemo(); ask(); });
  area.addEventListener("change", () => ask());
  const form = el("form", { class: "panel noprint", novalidate: true, onsubmit: ask },
    field("Who is at the table", who), existingBox, walkinBox,
    field("Monthly electricity bill, Rs", bill), field("Power company on the bill", discom), field("Tariff code on the bill", code),
    field("Units used a month, if on the bill", units), field("Budget today, Rs", budget), field("Shade-free roof, square metres", roof),
    field("Hours of backup wanted (0 = no target)", hours), gjRow, needRow, go,
    el("p", { class: "small muted", style: "margin-top:8px" }, "Example units come with made-up customer inputs."));
  put(view, el("div", { class: "split" }, form, result));
  switchMode();
  ask();
}

// ---------- can you trust it ----------
async function proofPage(_, stale) {
  put(view, el("p", { class: "muted" }, "Re-checking against the record"));
  const p = await api("/api/proof");
  if (stale()) return;
  const e = p.evidence;
  const table = (head, rows) => el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, head.map((h) => el("th", {}, h)))), el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c) => el("td", {}, String(c))))))));
  const energy = Object.entries(p.energy).map(([chem, v]) => [chem === "lfp" ? "Lithium (exploratory)" : "Lead-acid", v.all.windows, v.all.units,
    `${v.all.median_abs_error_pct.toFixed(1)}%`, `${v.all.p90_abs_error_pct.toFixed(1)}%`, `${v.all.mean_signed_error_pct.toFixed(1)}%`, v.left_out]);
  const rule = p.time_travel.map((t) => t.rule.precision), other = p.time_travel.map((t) => t.baseline.precision);
  const range = (v) => `${Math.round(Math.min(...v) * 100)} to ${Math.round(Math.max(...v) * 100)}%`;
  put(view, kpis(
    kpi(`${p.energy.lead_acid.all.median_abs_error_pct.toFixed(1)}%`, "Typical miss, lead-acid",
      `Backup energy, ${p.energy.lead_acid.all.windows} run-outs from ${p.energy.lead_acid.all.units} units.`, "good"),
    kpi(`${p.energy.lfp.all.median_abs_error_pct.toFixed(1)}%`, "Typical miss, lithium", "Weaker. Treat as a first look only.", "warn"),
    kpi(range(rule), "Warnings that repeated", `Picking by battery wear: ${range(other)}.`, "good"),
    kpi(`${(p.data.raw_rows / 1e6).toFixed(2)} million`, "Readings checked", `Lowest unit coverage ${p.data.lowest_unit_coverage_pct}%.`),
    kpi(p.cases.investigated ? `${p.cases.confirmed} of ${p.cases.investigated}` : "0", "Faults confirmed by staff", p.cases.investigated ? "From the case log." : "Nothing checked on site yet.", "warn")),
  el("section", { class: "panel" },
    el("h1", {}, "What we checked, and where we are weak"),
    el("h2", {}, "Energy model against recorded run-outs"),
    table(["Battery", "Run-outs used", "Distinct units", "Median absolute % error", "9 in 10 within", "Average bias", "Left out"], energy),
    el("p", { class: "small muted" }, "Battery share comes only from earlier readings of that unit; shutdown level only from other units. Run-outs from the same unit are not independent."),
    el("h2", {}, "Cut-by-cut replay"),
    el("p", {}, `Over ${e["replay.cuts"].toLocaleString("en-IN")} cuts it caught ${e["replay.recall_pct"]}% of real run-outs and was right ${e["replay.precision_pct"]}% of the time when it said "empty".`),
    el("h2", {}, "A look back at the shutdown rule (exploratory)"),
    table(["Standing at", "Flagged", "Had trouble again", "Same number by cycle count", "All units with trouble"],
      p.time_travel.map((t) => [day(t.as_of), t.flagged, `${t.rule.right} of ${t.flagged} (${pct(t.rule.precision)})`,
        `${t.baseline.right} of ${t.flagged} (${pct(t.baseline.precision)})`, `${t.had_trouble} of ${t.cohort}`])),
    el("p", { class: "small muted" }, "Flagged: 3+ separate run-outs, or switch-offs, in the 90 days before. Trouble: a cut with output lost in the next 56 days. " +
      "The same units recur, so rows are not independent. It does not predict a first failure."),
    el("h2", {}, "Fast cell-gap rise (exploratory)"),
    el("p", {}, `It appeared ${e["cell.lead_days"].join(", ")} days before ${e["cell.caught"]} of ${e["cell.changes"]} apparent battery changes. ` +
      "Not a validated warning: the changes are not confirmed by records and the threshold was chosen after seeing them."),
    el("h2", {}, "Pilot measures from the case log"),
    el("p", {}, `${p.cases.alerts} screening alerts. ${p.cases.investigated} investigated, ${p.cases.confirmed} confirmed` +
      (p.cases.investigated ? ` (${Math.round(100 * p.cases.confirmed / p.cases.investigated)}% of those with a visit scheduled or a diagnosis).` : ". No rate until some are investigated.") +
      ` ${p.cases.disagreements} disagreements.`),
    el("h2", {}, "Data handled"),
    el("p", {}, `${p.data.raw_rows.toLocaleString("en-IN")} readings; ${p.data.exact_copies_removed.toLocaleString("en-IN")} exact copies, ${p.data.conflicting_rows_removed} conflicting rows and ${p.data.invalid_timestamp_rows} year-2000 rows left out. Lowest unit coverage ${p.data.lowest_unit_coverage_pct}%.`),
    el("h2", {}, "Not verified"),
    el("p", {}, "Tariff figures were checked by the reviewer, not re-opened by this build. Also unverified: subsidy eligibility, inverter charging and surge limits, whether a reserve setting exists, installation costs, Hindi and Kannada wording.")));
}

// ---------- routing ----------
const PAGES = { call: callPage, where: wherePage, sell: sellPage, proof: proofPage };
let turn = 0;
async function route() {
  const mine = ++turn;
  const stale = () => mine !== turn;
  const [name, arg] = (location.hash.slice(1) || "call").split("/");
  const page = PAGES[name] ? name : "call";
  document.querySelectorAll("nav a").forEach((a) => a.getAttribute("href") === `#${page}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  tip.hidden = true;
  try { await PAGES[page](arg, stale); }
  catch (err) { if (stale()) return; put(view, el("p", { class: "error", role: "alert" }, `Could not load this page. ${err.message} Is the server running, and has pipeline.py been run?`)); }
}
addEventListener("hashchange", route);
document.addEventListener("click", () => { tip.hidden = true; });
api("/api/meta").then((m) => { document.getElementById("banner").textContent = m.banner; readonly = m.readonly; }).catch(() => {}).finally(route);
