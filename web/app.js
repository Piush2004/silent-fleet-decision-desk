"use strict";
let readonly = false;
const view = document.getElementById("view");
const tip = document.getElementById("tip");
const NS = "http://www.w3.org/2000/svg";
const OUTCOME = { o: "Stayed on", e: "Went off: battery empty", t: "Went off: too much running" };
const CODE = { on: "o", empty: "e", tripped: "t" };
const FAULT = { E01: "Overload", E02: "Over-temperature", E03: "Low-battery shutdown", E04: "Cell imbalance", E05: "Mains out of range", E06: "Sensor fault" };
const ACTIONS = [["contacted", "Contacted"], ["visit_scheduled", "Visit scheduled"], ["diagnosis_fault_found", "Diagnosis: fault found"],
  ["diagnosis_no_fault", "Diagnosis: no fault"], ["approve_hardware", "Technician approves new hardware"], ["repair_recommended", "Repair recommended"],
  ["replacement_considered", "Replacement considered"], ["resolved", "Resolved"], ["disagree", "I disagree with this alert"], ["escalate_p1", "Escalate to P1 (safety)"]];
const LEVEL = { P1: "Urgent: safety", P2: "Call first", P3: "Call next", P4: "When free" };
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
        el("span", { class: "tag" }, LEVEL[c.priority.split(" ")[0]], el("br"), c.case.state === "screening alert" ? "not called yet" : c.case.state)))) : el("li", { class: "panel muted" }, "No alerts match."));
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

    const about = () => `${LEVEL[call.priority.split(" ")[0]]}. Unit ${id}, ${u.area}. ${u.model}.`;
    const tech = `${u.battery}. ${call.priority}. Last reading ${u.last_seen}. ${u.coverage_pct}% of expected readings` +
      `${call.confidence === "lower" ? " (lower confidence)" : ""}.`;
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
      el("p", { class: "why" }, "This is a warning worth a call, not a proven fault."),
      el("h2", {}, "1. Say this"),
      el("div", { class: "row" }, langs, el("button", { onclick: async () => {
        try { await navigator.clipboard.writeText(message.textContent); copied.textContent = "Message copied"; }
        catch { copied.textContent = "Copy blocked: select the text instead"; }
      } }, "Copy message"), copied),
      message, draftNote,
      el("h2", {}, "2. Ask"), el("p", {}, call.questions),
      el("h2", {}, "3. Then"),
      el("p", {}, `${call.action}. Visit price: ${missing(call.cost_inr) ? "ask the service team" : rs(call.cost_inr) + " (settings visit)"}.`),
      el("a", { class: "btnlink", href: `#sell/${id}` }, "Open the buying advice for this customer"),
      el("details", { class: "calc" }, el("summary", {}, "See the evidence"), el("p", { class: "small muted" }, tech),
      el("h3", {}, `Why the warning (readings ${span})`),
      bullets(call.evidence.split(" | ")),
      u.fault_windows.length ? [el("p", { class: "small muted" }, "Fault codes the unit reported over the data year, as observed segments:"),
        bullets(u.fault_windows.map((f) => `${FAULT[f.code]}: ${f.segments} segments (${f.continuity_unknown} with continuity unknown), ${f.first} to ${f.last}` +
          (f.at_last_reading ? ", present at the last reading" : "")))] : el("p", { class: "small muted" }, "This model reported no fault segments. Some models never report faults."),
      u.cuts.length ? [strip(u.cuts, u.cuts.map((c) => CODE[c.kind]), "Their recorded year."), legend()] : null,
      line(u.days, "cell_imbalance_mv", "Gap between best and worst cell", "mV"),
      line(u.days, "battery_soh_pct", "Battery-reported health", "%")),
      el("h2", {}, "After the call"), stateLine, past,
      el("label", {}, "Your name", author), el("label", {}, "What happened", action), el("label", {}, "Note (needed for diagnosis, approval, disagreement, P1)", note),
      el("div", { class: "row", style: "margin-top:8px" }, save, status),
      readonly ? el("p", { class: "note" }, "Online demo: saving is switched off. On a local copy, staff entries are stored with name and time.") : null);
  }

  const filters = ["All", "P1", "P2", "P3", "P4"].map((f) => el("button", {
    "aria-pressed": String(f === filter), onclick: () => show(f), "data-f": f,
  }, f === "All" ? "All" : LEVEL[f].replace("Urgent: safety", "Urgent")));
  function show(f) {
    filter = f;
    filters.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.f === f)));
    drawList();
  }
  function drawTop() {
    const level = (p) => calls.filter((c) => c.priority.startsWith(p)).length;
    put(top, kpis(
      kpi(String(calls.length), "Units to check", "Warnings, not proven faults. Press to see all.", null, () => show("All")),
      kpi(String(level("P2")), "Call first", "Backup ran out or switched off often. Call first.", "bad", () => show("P2")),
      kpi(String(level("P3")), "Call next", "Overload, setting or battery signs. Call next.", "warn", () => show("P3")),
      kpi(String(level("P1")), "Urgent: safety", "Set only by a named person.", level("P1") ? "bad" : null, () => show("P1")),
      kpi(cases.investigated ? `${cases.confirmed} of ${cases.investigated}` : "0", "Faults confirmed",
        cases.investigated ? "Of the units looked into." : "No unit looked into yet.", "good")));
  }
  const search = el("input", { type: "text", placeholder: "Search by unit, area or problem", "aria-label": "Search alerts",
    oninput: (ev) => { query = ev.target.value.toLowerCase(); drawList(); } });
  put(view, top, el("div", { class: "split" },
    el("section", {}, el("h1", {}, "Customers to call"),
      el("p", { class: "muted small" }, "Based on readings up to 30 April 2026. Pick a customer to see what to say."),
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

// ---------- buying advice: written for a customer executive, not an engineer ----------
const STATUS = {
  "Meets requirements": ["Ready to offer", "good"],
  "Installer must confirm": ["Installer checks first", "warn"],
  "Not suitable": ["Not right for them", "bad"],
  "Deferred until diagnosis": ["After a technician visit", "warn"],
};
const CHECK = {   // [when it passes, when it fails, when we do not know]
  "Past cuts": ["Gets them through enough power cuts", "Runs out in too many power cuts", "Not sure about power cuts"],
  "Output": ["Can run all their appliances at once", "Cannot run all their appliances at once", "Installer checks the load"],
  "Budget": ["Within their budget", "Over their budget", "Price not in our list"],
  "Charging profile": ["Already installed and working", "Charger settings do not suit it", "Installer checks the charger settings"],
  "Chemistry": ["Battery type suits the inverter", "Battery type not proven for this inverter", "Installer checks the battery type"],
  "Voltage": ["Battery and inverter match", "Battery and inverter do not match", "Installer checks they match"],
  "Reserve setting": ["Inverter has this setting", "Inverter lacks this setting", "Installer checks the inverter has this setting"],
  "Cause": ["Cause confirmed", "Different cause", "Installer confirms the cause at the home"],
  "Backup hours": ["Lasts the hours they asked for", "Will not last the hours they asked for", "May fall short of the hours they asked for"],
  "Motor start-up": ["Can start their motors (pump, fridge, AC)", "Cannot start their motors", "Installer checks it can start their motors (pump, fridge, AC)"],
  "Roof": ["Roof is suitable", "Roof is not suitable", "Installer checks the roof"],
  "Grid connection approval": ["Power company approved", "Power company refused", "Needs power company approval"],
  "Panel limit": ["Their panels fit this inverter", "Too many panels for this inverter", "Installer checks the panels"],
  "Panel voltage range": ["Panel wiring fits", "Panel wiring does not fit", "Installer checks the panel wiring"],
  "Bank layout": ["Batteries connect correctly", "Batteries cannot connect this way", "Installer checks how batteries connect"],
  "Parallel batteries": ["Two batteries can be joined", "Two batteries cannot be joined", "Installer checks two batteries can be joined"],
  "Works beside present UPS": ["Works with their current inverter", "Clashes with their current inverter", "Installer checks it works with their current inverter"],
};
const EXAMPLES = [
  ["SV-0054", "Backup runs out in power cuts", "Whitefield. Solar home whose battery is often low when the power goes."],
  ["SV-0025", "Inverter keeps switching off", "Whitefield. Too many appliances on backup at once."],
  ["SV-0009", "Happy customer asks about solar", "Whitefield. Backup already works well."],
  ["SV-0021", "Solar panels barely used", "Electronic City. A setting sends them to the grid."],
  ["walkin", "New customer walks in", "No Suryavolt equipment yet. Wants backup for the basics."],
];
const TARIFFS = { "LT-1": "Home (LT-1)", "LT-2": "Hospital or institution (LT-2)", "LT-3(a)": "Shop or office (LT-3a)" };

function plainName(o) {
  const n = o.Option;
  if (o.kind === "keep") return "Keep what they have";
  if (o.kind === "wiring") return "Move heavy appliances off backup";
  if (o.kind === "setting") return n.includes("no reserve") ? "Change a setting: use solar first"
    : n.includes("solar first") ? "Change a setting: use solar first, keep half the battery for power cuts"
    : "Change a setting: keep half the battery for power cuts";
  if (o.kind === "battery") return n.includes("2 x LFP") || n.startsWith("Bigger") ? "Bigger battery" : "New battery";
  if (o.kind === "system") return n.includes("keeps your panels") ? "Bigger solar inverter and battery" : "New inverter and battery";
  if (o.kind === "solar") return n.includes("grid-tie") ? "Add rooftop solar (cuts the bill, no backup)" : "Solar with battery backup";
  return n;
}
const productLine = (o) => ["battery", "system", "solar"].includes(o.kind)
  ? o.Option.replace(/Suryavolt /g, "").replace("New battery only: ", "").replace("New battery: ", "").replace("Bigger battery: ", "") : null;
const plainFact = (t) => t.replace("99th percentile load", "peak load").replace("Typical load in a cut", "Usual load in a power cut")
  .replace("power cuts recorded for", "power cuts last year for unit").replace("Last reading from this unit", "Last reading");
const inTen = (x) => missing(x) ? "?" : `${Math.floor(x * 10 + 1e-9)} in 10`;
const monthly = (s) => missing(s) ? ["Not known yet", "Add the tariff from their bill."] : s > 0 ? [`Saves ${rs(s)}`, "Off the power bill (energy charge only)."]
  : s < 0 ? [`Costs ${rs(-s)} more`, "Some solar saving is given up."] : ["No change", "It does not change the bill."];
function moneyBack(o) {
  const m = o["Payback (months)"], pay = o["Pay today (Rs)"], s = o["Saves per month (Rs)"];
  if (m) return [`${m} months`, m > 60 ? "Too slow: more than 5 years." : "Time to earn the price back."];
  if (pay === 0) return ["Nothing to pay", "No money is spent."];
  if (missing(pay)) return ["Price not in list", "Get a quote from the installer."];
  if (missing(s)) return ["Not known yet", "Add the tariff from their bill."];
  return ["Does not pay back", "This buys backup, not savings."];
}
const checkLine = (c) => {
  const words = CHECK[c.check];
  const i = c.state === "pass" ? 0 : c.state === "fail" ? 1 : 2;
  return el("li", { class: `ck ${c.state}` }, el("span", { class: "ic", "aria-hidden": "true" }, c.state === "pass" ? "✓" : c.state === "fail" ? "✗" : "!"),
    el("span", { class: "sr" }, ["Yes: ", "No: ", "To check: "][i]), words ? words[i] : `${c.check}: ${c.detail}`);
};

async function sellPage(arg, stale) {
  const opt = await api("/api/options");
  if (stale()) return;
  const S = { mode: "existing", device: "SV-0054", area: opt.areas[0], step: 1 };
  const field = (label, input, help) => el("label", {}, label, input, help ? el("span", { class: "help" }, help) : null);
  const number = (value, step) => el("input", { type: "number", min: 0, step, value, inputmode: "decimal" });
  const tick = (label, on) => { const i = el("input", { type: "checkbox", checked: on }); return [i, el("label", { class: "check" }, i, label)]; };
  const choose = (pairs) => el("select", {}, pairs.map(([v, t]) => el("option", { value: v }, t)));

  // inputs
  const device = choose(opt.customers.map((c) => [c.device_id, `${c.device_id}, ${c.area}`]));
  const area = choose(opt.areas.map((a) => [a, a]));
  const discom = choose([["", "Don't know"], ...opt.discoms.map((d) => [d, d])]);
  const code = choose([["", "Don't know"], ...opt.tariff_codes.map((t) => [t.code, TARIFFS[t.code] || t.code])]);
  const bill = number(2000, 100), units = number("", 10), budget = number(60000, 1000), roof = number(0, 5), hours = number(0, 0.5), extra = number(0, 50);
  const [gj, gjRow] = tick("Gets free electricity (Gruha Jyothi)", false);
  const [need, needRow] = tick("Must have backup when the power goes", true);
  const [solar, solarRow] = tick("Already has solar panels", false);
  const picks = Object.entries(opt.appliances).map(([name, info]) => {
    const [i, row] = tick(name, ["Wi-Fi router", "LED lights (6)", "Ceiling fans (3)"].includes(name));
    row.classList.add("chip");
    row.append(el("small", {}, `${info.watts} W`));
    i.value = name;
    return [i, row];
  });

  // layout
  const examples = el("div", { class: "examples" });
  const stepper = el("ol", { class: "stepper" });
  const main = el("section", { class: "panel advisor-main" });
  const aside = el("aside", { class: "answer-card", "aria-live": "polite" });
  let data = null, chosen = null, error = null;

  function drawExamples() {
    const active = S.mode === "walkin" ? "walkin" : S.device;
    put(examples, EXAMPLES.map(([id, title, text]) => el("button", { type: "button", class: "example", "aria-pressed": String(id === active),
      onclick: () => { load(id); } }, el("b", {}, title), el("span", {}, text), id !== "walkin" ? el("small", {}, `Unit ${id}`) : null)));
  }
  function load(id) {
    if (id === "walkin") {
      S.mode = "walkin"; bill.value = 2000; budget.value = 60000; roof.value = 20; discom.value = ""; code.value = "";
    } else {
      S.mode = "existing"; S.device = id; device.value = id;
      const d = opt.customers.find((x) => x.device_id === id)?.demo;
      bill.value = d?.bill ?? 2000; budget.value = d?.budget ?? 60000; roof.value = d?.roof_m2 ?? 0;
      discom.value = d?.discom ?? ""; code.value = d?.tariff_code ?? "";
    }
    units.value = ""; hours.value = 0; extra.value = 0; gj.checked = false; need.checked = true; solar.checked = false;
    drawExamples(); drawStep(); ask();
  }
  const STEPS = ["The customer", "What they need", "Our advice"];
  function go(n) { S.step = n; drawStep(); main.scrollIntoView?.({ block: "start", behavior: "smooth" }); }
  function drawStepper() {
    put(stepper, STEPS.map((t, i) => el("li", {}, el("button", { type: "button", "aria-current": S.step === i + 1 ? "step" : null,
      class: S.step > i + 1 ? "done" : null, onclick: () => go(i + 1) }, el("span", { class: "num" }, S.step > i + 1 ? "✓" : String(i + 1)), t))));
  }
  const nav = (back, next, nextLabel) => el("div", { class: "stepnav noprint" },
    back ? el("button", { type: "button", onclick: () => go(back) }, "Back") : el("span"),
    el("span", { class: "muted small" }, `Step ${S.step} of 3`),
    next ? el("button", { type: "button", class: "primary", onclick: () => go(next) }, nextLabel) : el("span"));

  function drawStep() {
    drawStepper();
    if (S.step === 1) {
      const toggle = el("div", { class: "seg", role: "group", "aria-label": "Customer type" },
        el("button", { type: "button", "aria-pressed": String(S.mode === "existing"), onclick: () => { S.mode = "existing"; drawExamples(); drawStep(); ask(); } }, "Existing Suryavolt customer"),
        el("button", { type: "button", "aria-pressed": String(S.mode === "walkin"), onclick: () => load("walkin") }, "New walk-in customer"));
      const known = data && !error ? data.basis["Observed"] : [];
      put(main, el("h2", { class: "q" }, "Who is the customer?"),
        el("p", { class: "muted" }, "For an existing customer we already know how their system behaved last year. For a new customer we start from their area and appliances."),
        toggle,
        S.mode === "existing" ? [field("Their unit", device, "The number on their Suryavolt unit or in our records."),
          known.length ? el("div", { class: "facts" }, el("b", {}, "What we know from their unit"), bullets(known.map(plainFact))) : null]
          : [field("Area they live in", area, "We use that area's power cuts from last year."),
            el("p", { class: "lab" }, "What must stay on when the power goes?"), el("div", { class: "chips" }, picks.map(([, r]) => r)),
            field("Anything else, in watts", extra, "Optional. Ask the customer or check the appliance label."), solarRow],
        nav(null, 2, "Next: what they need"));
    } else if (S.step === 2) {
      put(main, el("h2", { class: "q" }, "What do they need?"),
        el("p", { class: "muted" }, "Ask for their latest electricity bill. Leave anything you don't know as it is."),
        el("div", { class: "two" },
          field("Monthly electricity bill (Rs)", bill),
          field("Units used a month", units, "Optional: the 'units' figure on the bill."),
          field("Power company", discom, "Printed on the bill."),
          field("Tariff on the bill", code, "Needed to work out savings."),
          field("Budget today (Rs)", budget, "What they are willing to spend now."),
          field("Free roof space (square metres)", roof, "Shade-free. 0 if no roof."),
          field("Hours of backup they want", hours, "0 if they have no target.")),
        gjRow, needRow,
        nav(1, 3, "See our advice"));
    } else {
      drawAdvice();
    }
    drawAside();
  }

  function drawAdvice() {
    if (error) return put(main, el("p", { class: "error", role: "alert" }, error), nav(2, null));
    if (!data) return put(main, el("p", { class: "muted" }, "Working it out"));
    const opts = data.options;
    const pick = data.verdict === null ? null : opts[data.verdict];
    const keep = opts[0];
    chosen = chosen ?? data.verdict ?? 0;
    const works = opts.map((o, i) => [o, i]).filter(([o, i]) => i !== data.verdict && i !== 0 && o.Status !== "Not suitable");
    const rest = opts.map((o, i) => [o, i]).filter(([o, i]) => i !== data.verdict && i !== 0 && o.Status === "Not suitable");
    const order = [...(pick ? [[pick, data.verdict]] : []), ...(data.verdict === 0 ? [] : [[keep, 0]]), ...works.slice(0, 2)];
    const more = [...works.slice(2), ...rest];

    let headline, why, script;
    if (!pick) {
      headline = "We can't recommend a purchase yet";
      why = data.reason.replace("No suitable product or step can be recommended from what we know. ", "")
        .replace(/Nearest option, (.*?), fails on: /, (_, n) => `The closest fit, ${n.replace(/Suryavolt /g, "")}, does not work because: `)
        .replace(/Budget: (Rs [\d,]+) of (Rs [\d,]+)/, "it costs $1 and the budget is $2").replace("Past cuts: covers", "it covers only").replace(", need 90%", " of power cuts (we want 9 in 10)");
      script = "I'd like a technician to look at your home first, so we suggest the right thing and not just the biggest thing.";
    } else {
      const now = inTen(keep["Cuts fully covered"]), after = inTen(pick["Cuts fully covered"]);
      headline = plainName(pick);
      const s = pick["Saves per month (Rs)"];
      if (pick.kind === "keep" && !data.stayed && !keep.Outcomes.length) why = "Backup is optional for them, and nothing here earns its money back in 5 years.";
      else if (pick.kind === "keep") why = `What they have already gets them through ${now} power cuts. Nothing new is needed.`;
      else if (pick.kind === "wiring") why = `The inverter switches off because too much runs at once. Moving heavy appliances off backup fixes it without buying anything. Power cuts covered: ${now} today, ${after} after.`;
      else if (pick.kind === "setting") why = `A ${rs(pick["Pay today (Rs)"])} visit, no new equipment. Power cuts covered: ${now} today, ${after} after.` + (s > 0 ? ` Also saves about ${rs(s)} a month.` : "");
      else if (pick.kind === "solar") why = `Saves about ${rs(s)} a month and pays back in ${pick["Payback (months)"]} months.`;
      else why = `Power cuts covered: ${now} today, ${after} with this.`;
      script = pick.kind === "keep" && keep.Outcomes.length
        ? `Last year your backup kept the power on in ${now} power cuts. You don't need to buy anything new right now.`
        : `Based on your power cuts last year, this would keep your power on in ${after} cuts. It costs ${missing(pick["Pay today (Rs)"]) ? "an amount the installer will quote" : rs(pick["Pay today (Rs)"])} today.`;
    }
    const [statusText, tone] = pick ? STATUS[pick.Status] : ["Book a site visit", "warn"];

    const card = ([o, i]) => {
      const [label, t] = STATUS[o.Status] || [o.Status, null];
      const [m1, m2] = monthly(o["Saves per month (Rs)"]);
      const [b1, b2] = moneyBack(o);
      const isPick = i === data.verdict;
      const relevant = [...o.checks].sort((a, b) => ({ fail: 0, unknown: 1, pass: 2 }[a.state] - { fail: 0, unknown: 1, pass: 2 }[b.state]));
      const calc = el("details", { class: "calc" }, el("summary", {}, "Show the calculation"),
        el("dl", {},
          el("dt", {}, "Product"), el("dd", {}, o.Option),
          el("dt", {}, "Backup when fully charged"), el("dd", {}, `${o["Backup hours"]} hours at their usual load`),
          el("dt", {}, "Power cuts covered"), el("dd", {}, `${pct(o["Cuts fully covered"])} of last year's ${data.cuts.length} cuts, if they happened again`),
          el("dt", {}, "Cost over 5 years"), el("dd", {}, five(o["5-year net cost (Rs)"]) + " (price plus replacement batteries, minus savings)"),
          el("dt", {}, "Battery life"), el("dd", {}, o["Battery life"] === "-" ? "not applicable" : o["Battery life"]),
          o.Note ? [el("dt", {}, "Note"), el("dd", {}, o.Note)] : null),
        data.cuts.length && o.Outcomes ? [strip(data.cuts, o.Outcomes, "If last year happened again:"), legend()] : null);
      return el("article", { class: "opt" + (isPick ? " pick" : "") + (i === chosen ? " sel" : "") },
        el("div", { class: "pills" }, isPick ? el("span", { class: "pill good" }, "Our pick") : null, el("span", { class: `pill ${t || ""}` }, label)),
        el("h3", {}, plainName(o)), productLine(o) ? el("p", { class: "prod" }, productLine(o)) : null,
        el("div", { class: "mini" },
          el("div", {}, el("span", {}, "Pay now"), el("b", {}, price(o["Pay today (Rs)"])), el("small", {}, o.kind === "keep" ? "Nothing new" : "Before any subsidy")),
          el("div", {}, el("span", {}, "Power cuts covered"), el("b", {}, inTen(o["Cuts fully covered"])), el("small", {}, "If last year happened again")),
          el("div", {}, el("span", {}, "Each month"), el("b", {}, m1), el("small", {}, m2)),
          el("div", {}, el("span", {}, "Money back"), el("b", {}, b1), el("small", {}, b2))),
        el("ul", { class: "checks" }, relevant.slice(0, 5).map(checkLine)),
        calc);
    };
    const moreBox = more.length ? el("details", { class: "more" }, el("summary", {}, `${more.length} more option${more.length > 1 ? "s" : ""} we looked at`),
      el("div", { class: "opts" }, more.map(card))) : null;

    put(main,
      el("div", { class: "verdict " + tone },
        el("p", { class: "eyebrowless" }, pick ? "Our advice" : "Our advice: not yet"),
        el("h2", {}, headline), pick && productLine(pick) ? el("p", { class: "prod" }, productLine(pick)) : null,
        el("p", { class: "why" }, why),
        el("p", {}, el("span", { class: `pill ${tone}` }, statusText),
          pick && pick.Status === "Installer must confirm" ? " An installer confirms a few details before you quote." : ""),
        el("div", { class: "script" }, el("b", {}, "You can say: "), `"${script}"`)),
      data.deferred ? el("p", { class: "note noprint" }, "This customer has an open service warning. New equipment waits until a technician has visited. ",
        el("a", { href: `#call/${S.device}` }, "Open their service case")) : null,
      data.stayed !== null && data.stayed !== undefined ? el("p", { class: "small muted" },
        `Their real record last year: the power stayed on in ${pct(data.stayed)} of ${data.cuts.length} power cuts.`) : null,
      el("h2", {}, "Their options"),
      el("div", { class: "opts" }, order.map(card)),
      moreBox,
      data.changes.length ? [el("h2", {}, "What would change our advice"), bullets(data.changes.map((c) => `If ${c.if}: ${c.then === "No recommendation: book a site visit" ? "book a site visit" : plainOption(c.then)}.`))] : null,
      el("h2", {}, "Before you quote"),
      bullets(data.basis["A person must verify"].map((t) => t.replace(" on site", ": check at the home"))),
      el("details", { class: "calc" }, el("summary", {}, "What this advice is based on"),
        Object.entries(data.basis).map(([name, items]) => [el("h3", {}, name), bullets(items)])),
      el("p", { class: "small muted" }, "Estimates from last year's records. Prices from our catalogue, without installation extras. Not a quotation."),
      el("div", { class: "stepnav noprint" }, el("button", { type: "button", onclick: () => go(2) }, "Back"),
        el("button", { type: "button", onclick: () => print() }, "Print for the customer"),
        el("button", { type: "button", class: "primary", onclick: () => { load(S.mode === "walkin" ? "walkin" : S.device); go(1); } }, "Start again")));
  }
  const plainOption = (name) => { const o = data.options.find((x) => x.Option === name); return o ? plainName(o) : name; };

  function drawAside() {
    const who = S.mode === "walkin" ? `New customer, ${area.value}` : `Customer ${S.device}`;
    if (error) return put(aside, el("p", { class: "small" }, who), el("p", {}, "Check the numbers on the form."));
    if (!data) return put(aside, el("p", { class: "small" }, who), el("p", {}, "Working it out"));
    const pick = data.verdict === null ? null : data.options[data.verdict];
    if (!pick) return put(aside, el("p", { class: "small" }, `Answer for ${who}`), el("h2", {}, "Book a site visit first"),
      el("p", { class: "small" }, "Nothing we sell fits safely yet."), S.step !== 3 ? el("button", { type: "button", class: "light", onclick: () => go(3) }, "See why") : null);
    const [m1] = monthly(pick["Saves per month (Rs)"]);
    const [b1] = moneyBack(pick);
    put(aside, el("p", { class: "small" }, `Answer for ${who}`), el("h2", {}, plainName(pick)), productLine(pick) ? el("p", { class: "small" }, productLine(pick)) : null,
      el("div", { class: "agrid" },
        el("div", {}, el("span", {}, "Pay now"), el("b", {}, price(pick["Pay today (Rs)"]))),
        el("div", {}, el("span", {}, "Power cuts covered"), el("b", {}, inTen(pick["Cuts fully covered"]))),
        el("div", {}, el("span", {}, "Each month"), el("b", {}, m1)),
        el("div", {}, el("span", {}, "Money back"), el("b", {}, b1))),
      el("p", { class: "small" }, STATUS[pick.Status][0]),
      S.step !== 3 ? el("button", { type: "button", class: "light", onclick: () => go(3) }, "See the full advice") : null);
  }

  let ticket = 0, timer = null;
  function ask() { clearTimeout(timer); timer = setTimeout(run, 250); }
  async function run() {
    const mine = ++ticket;
    const body = { mode: S.mode, device_id: S.device, area: area.value, bill: bill.valueAsNumber, budget: budget.valueAsNumber,
      roof_m2: roof.valueAsNumber, discom: discom.value || null, tariff_code: code.value || null,
      units_kwh: Number.isNaN(units.valueAsNumber) ? null : units.valueAsNumber, backup_hours: hours.valueAsNumber || 0,
      gruha_jyothi: gj.checked, need_backup: need.checked, has_solar: solar.checked,
      appliances: picks.filter(([i]) => i.checked).map(([i]) => i.value), extra_watts: extra.valueAsNumber || 0 };
    try {
      if ([body.bill, body.budget, body.roof_m2].some((x) => Number.isNaN(x) || x < 0)) throw new Error("Please fill in the bill, budget and roof space with 0 or more.");
      const res = await api("/api/advise", body);
      if (mine !== ticket) return;
      data = res; error = null; chosen = null;
    } catch (err) {
      if (mine !== ticket) return;
      data = null;
      error = /Pick at least/.test(err.message) ? "Tick at least one thing that must stay on, or untick 'Must have backup'."
        : /greater than|less than/.test(err.message) ? "Please check the numbers: one of them is too small or too large." : err.message;
    }
    if (S.step === 3) drawAdvice();
    if (S.step === 1 && S.mode === "existing") drawStep(); else drawAside();
  }

  device.addEventListener("change", () => { load(device.value); });
  area.addEventListener("change", ask);
  [bill, units, budget, roof, hours, extra].forEach((i) => i.addEventListener("input", ask));
  [discom, code].forEach((i) => i.addEventListener("change", ask));
  [gj, need, solar, ...picks.map(([i]) => i)].forEach((i) => i.addEventListener("change", ask));

  put(view, el("div", { class: "advisor-head" }, el("h1", {}, "Advise a customer"),
    el("p", { class: "muted" }, "Answer \"What should I buy?\" in three steps. Fixing what they have, or buying nothing, is a good answer when it fits.")),
    el("p", { class: "lab" }, "Start with an example customer"), examples, stepper,
    el("div", { class: "advisor" }, main, aside));
  const start = EXAMPLES.some(([id]) => id === arg) ? arg : "SV-0054";
  load(start);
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
