"""Five slides as outputs/slides.pdf, plus EVIDENCE.md. Figures come from evidence.records() and evidence.panel().
Run:  python slides.py"""
import json
import subprocess
from pathlib import Path

import pandas as pd

import advisor as a
import evidence

OUT = a.OUT
V = evidence.value
inr = evidence.inr
LIVE, CODE = "silent-fleet-decision-desk.vercel.app", "github.com/Piush2004/silent-fleet-decision-desk"
BY = "Piush Kole"
BROWSERS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]
CSS = """@page{size:297mm 167mm;margin:0}*{box-sizing:border-box;margin:0;padding:0}
body{font:10.8pt/1.28 Calibri,Arial,sans-serif;color:#14233c}
section{width:297mm;height:167mm;padding:7mm 10mm;overflow:hidden;page-break-after:always;position:relative}
section:last-child{page-break-after:auto}h1{font-size:18pt;border-bottom:2.5px solid #e8714a;margin-bottom:2mm}
h2{font-size:11pt;margin:2mm 0 1mm;color:#1d6f86}table{border-collapse:collapse;width:100%;font-size:9.7pt}
th{background:#14233c;color:#fff;text-align:left}th,td{padding:.75mm 1.3mm;border-bottom:1px solid #d7dee8;vertical-align:top}
.k{background:#eef4f8;border-left:3px solid #1d6f86;padding:1.4mm 2.6mm;margin-top:1.8mm}ul{padding-left:5mm}
.n{position:absolute;bottom:2mm;right:10mm;font-size:7.5pt;color:#667}.c{display:flex;gap:4mm;align-items:stretch}.c>div{flex:1}
.card{border:1.5px solid #e8714a;border-radius:2mm;padding:2mm 3mm;margin-top:2mm}.card q{display:block;font-size:11.5pt;margin:1mm 0}
.bar{display:inline-block;height:2.4mm;background:#1b6fa8;border-radius:0 1mm 1mm 0;margin-right:1.5mm;vertical-align:middle}
tr.pick td{background:#fdf3cf;font-weight:700}.s{font-size:9.2pt}
.dense{font-size:10.2pt}.dense table{font-size:9.2pt}.dense .s{font-size:8.8pt}.dense th,.dense td{padding:.65mm 1.3mm}
td{white-space:normal}.dense td:nth-child(4){white-space:nowrap}"""


def table(rows, head, pick=None):
    h = "".join(f"<th>{x}</th>" for x in head)
    b = "".join(f"<tr{' class=pick' if pick and pick(r) else ''}>" + "".join(f"<td>{x}</td>" for x in r) + "</tr>" for r in rows)
    return f"<table><tr>{h}</tr>{b}</table>"


def field_guide():
    rows = [
        ("grid_voltage_v (V)", "mains at the input", "tell a supply problem from a product fault", "around 230", "under 185 low; near 0 no mains"),
        ("grid_power_w (W)", "drawn from mains; minus = export", "see what the customer still buys or sells", "follows use", "high at noon on a solar unit"),
        ("pv_power_w (W)", "taken from panels", "check the solar is working", "peaks near noon", "near 0 on a sunny day"),
        ("load_power_w (W)", "sent to backed-up circuits", "size the inverter; see overloads", "under rating", "above rating"),
        ("battery_voltage_v, current_a", "bank volts; + means draining", "see how it is charged and drained", "near bank rating", "sags under load"),
        ("battery_soc_pct (%)", "charge now (DoD = 100 minus this)", "know how much backup is left", "recovers to 100", "often under 20"),
        ("battery_soh_pct (%)", "health, <b>lithium only</b>", "plan warranty and replacement", "above 90", "fell 6+ points in the year"),
        ("battery_temp_c (°C)", "battery heat", "heat shortens life; safety", "25 to 35", "above 38"),
        ("cell_imbalance_mv (mV)", "best vs worst cell, <b>lithium only</b>", "watch battery consistency", "under 35", "45+, or up 15 in 14 days"),
        ("fault_code", "E01 overload, E03 empty, E04 cells, E05 mains", "know why it stopped", "E00", "repeats. Blank = not reported"),
        ("cycle_count, battery_status", "wear; charge, drain, idle", "compare use against warranty", "slow rise", "sudden reset"),
        ("device_id, timestamp", "which unit, when (IST)", "tie events to a customer, in order", "every 5 minutes", "gaps, odd dates")]
    return f"""<h1>1. Field guide: three machines, one language</h1>
<p class=s style="margin:-1mm 0 1.5mm"><b>The Silent Fleet: Suryavolt decision desk.</b> {BY}, InferWorks Hackathon 2026. Try it: <b>{LIVE}</b></p><div class=c>
<div><b>Home UPS (25)</b><br>Charges from the wall, runs chosen circuits in a cut. Lead-acid battery.</div>
<div><b>Solar hybrid (25)</b><br>Panels, wall and lithium (LFP) battery. Settings decide which source goes first.</div>
<div><b>Grid-tie solar (4)</b><br>Panels only, no battery. No backup.</div></div>
<h2>What each reading means, and why a maker records it</h2>{table(rows, ["Reading", "Measures", "Why record it", "Usual", "Worth a look"])}
<div class=k><b>Lead-acid UPS units report no health % and no cell gap.</b> We judge those batteries by the amp-hours they actually deliver
and by how often they run out. "Usual" and "worth a look" are our screening levels from this fleet, not maker limits. Old-gateway files
(12 units) use UTC, °F and reversed current: converted. 5-minute snapshots. <b>A silent unit is not a power cut.</b></div>"""


def alerts_slide():
    calls = pd.read_csv(OUT / "call_list.csv")
    top = calls.groupby("category").head(2).sort_values(["priority", "score"], ascending=[True, False]).head(6)
    rows = [(r.device_id, r.area, {"P1": "Urgent", "P2": "Call first", "P3": "Call next", "P4": "When free"}[r.priority.split()[0]], r.problem, r.evidence.split(" | ")[0], r.action,
             "Rs 600" if r.cost_inr == 600 else "not priced") for r in top.itertuples()]
    one = calls.iloc[0]
    past = json.loads((OUT / "time_travel.json").read_text())
    look = [(pd.Timestamp(t["as_of"]).strftime("%d %b %Y"), t["flagged"],
             f"{t['rule']['right']} of {t['flagged']} ({round(100 * t['rule']['precision'])}%)",
             f"{t['baseline']['right']} of {t['flagged']} ({round(100 * t['baseline']['precision'])}%)",
             f"{t['had_trouble']} of {t['cohort']}") for t in past]
    return f"""<h1>2. Customers to call: {V('alerts.P2')} "call first" and {V('alerts.P3')} "call next"</h1>
<p><b>{len(top)} representative high-priority examples of {len(calls)} alerts.</b> The full queue, each with its own script, is in the app and call_list.csv.
Alerts are not confirmed faults. Data to 30 April 2026.</p>
{table(rows, ["Unit", "Area", "Level", "What the data shows", "Evidence (1 Feb to 30 Apr 2026)", "Next step", "Visit"])}
<div class=c><div class=card><b>What customer care says: {one.device_id}, {one.area}</b>
<q>{one.say.replace("Looking at", "Hello, this is Suryavolt. Looking at")} Could you tell us which appliances were running, and how long you needed backup?</q>
<span class=s><b>Also ask:</b> {one.questions}<br><b>Then:</b> {one.action}. <b>Do not</b> offer a bigger battery before the setting is checked.
Log contact, visit, diagnosis; only then repair, replace, or nothing. P1 is set only by a named person.</span></div>
<div><h2>Exploratory look back at the shutdown rule</h2>{table(look, ["Standing at", "Flagged", "Had trouble again", "Same number by cycle count", "All units in trouble"])}
<p class=s>Flagged: 3+ separate run-outs, or switch-offs, in the 90 days before. Trouble: a cut with output lost in the next 56 days (all dates have the
full 56 days). Same units recur, so rows are not independent. Not a failure forecast.<br>A fast cell-gap rise showed 25 days before {V('cell.caught')} of
{V('cell.changes')} apparent battery changes. Changes unconfirmed, threshold chosen after seeing them: <b>not a validated warning</b>.</p></div></div>"""


def area_slide():
    areas = pd.read_csv(OUT / "area_ranking.csv")
    kinds = pd.read_csv(a.DATA / "devices.csv").groupby("area").area_type.first()
    top = areas.off_sample_share.max()
    offer = {"High": "Size to the site's peak + tubular", "Moderate": "1,000-1,100 VA + tubular + service plan",
             "Low": "No big backup; test service, solar"}
    rows = [(i + 1, r.area, kinds[r.area], f"{r.units}{' (few)' if r.limited_sample else ''}", f"{r.units_with_alert} of {r.units}",
             f"<span class=bar style='width:{22 * r.off_sample_share / top:.1f}mm'></span>{r.off_sample_share * 100:.2f}%",
             f"{r.valid_coverage_pct:.1f}%", "not shown" if pd.isna(r.est_off_hours_month) else f"{r.est_off_hours_month:.1f}",
             offer[r.segment.split()[0]]) for i, r in enumerate(areas.itertuples())]
    units = a.units().assign(segment=lambda u: u.area.map(areas.set_index("area").segment.str.split().str[0]))
    load = units.groupby("segment")[["outage_load_w", "load_p99_w"]].median()
    low = areas[areas.segment.str.startswith("Low")].cut_median_min
    low_min = (low.min(), low.max())
    return f"""<h1>3. Observed power availability differs across sampled Bengaluru areas</h1>
{table(rows, ["#", "Area", "Location profile (not a tariff)", "Units", "Service: units with alert", "Sales: readings with no mains",
              "Coverage", "Est. hours a month", "Offer to test"])}
<div class=k><b>Why these offers (to test, not a product for every home).</b> High, 6+ est. hours a month: a typical cut draws about
{load.outage_load_w['High']:.0f} W but the 99th-percentile load is about {load.load_p99_w['High']:.0f} W, above a 1,000 VA (800 W) unit, so size to each home or shop.
Moderate, 2 to 6 hours: about {load.outage_load_w['Moderate']:.0f} W in a cut and {load.load_p99_w['Moderate']:.0f} W at the 99th percentile, so 800-880 W usually fits.
Low: typical cut {low_min[0]:.0f} to {low_min[1]:.0f} minutes and about {load.outage_load_w['Low']:.0f} W in a cut: <b>a 3,750 VA unit is far too big here</b>;
a small unit covers it. Tubular because every home UPS in the fleet runs lead-acid and lithium support on a UPS is not shown.</div>
<div class=k><b>Kavya's point holds for the connected units:</b> {areas.area[0]} {areas.off_sample_share[0] * 100:.2f}% against {areas.area.iloc[-1]}
{areas.off_sample_share.iloc[-1] * 100:.2f}% of readings with no mains. <b>Exposure is not demand</b>: 3 to 7 units an area, no dealer sales or household
counts. Hours = share x 730, shown only at 90% coverage or better. Service pilot and sales pilot are separate lists.</div>"""


def plain_name(name):
    """Same plain names as the app's advisor screen; the product stays visible underneath."""
    short = name.replace("Suryavolt ", "")
    if name == "Buy nothing new":
        return "Keep what they have"
    if name.startswith("Settings audit"):
        return "Change a setting: keep half the battery for power cuts"
    if "grid-tie" in name:
        return f"Add rooftop solar, no backup <span class=s>({short.replace('Keep backup + add grid-tie solar ', '')})</span>"
    if "kWp" in name:
        return f"Solar with battery backup <span class=s>({short})</span>"
    if name.startswith("New battery: 2 x") or name.startswith("Bigger"):
        return f"Bigger battery <span class=s>({short.split(': ')[-1]})</span>"
    if name.startswith("New battery"):
        return f"New battery <span class=s>({short.split(': ')[-1]})</span>"
    return f"New inverter and battery <span class=s>({short})</span>"


def buy_slide():
    def compare(device):
        rows = [(plain_name(r["option"]), r["pay"], r["benefit"], r["payback"], r["hours"], r["cover"], r["verdict"])
                for r in evidence.panel(device)]
        return table(rows, ["Option", "Pay now", "Each month", "Money back in", "Backup when full", "Power cuts covered", "Verdict"],
                     pick=lambda r: r[-1].startswith("OUR PICK"))

    def head(d, what):
        asked = a.DEMO[d]
        roof = f", roof {asked['roof_m2']} m2" if asked["roof_m2"] else ""
        return (f"<h2>{d}: {what}. Bill Rs {inr(asked['bill'])}, budget Rs {inr(asked['budget'])}{roof}, LT-1. "
                f"{V(f'demo.{d}.cuts')} cuts: record {V(f'demo.{d}.recorded_pct')}%, replay {V(f'demo.{d}.today_pct')}% stayed on</h2>")

    cur = a.home_from_unit("SV-0021", **a.DEMO["SV-0021"])[0]["current"]
    day_use = cur["load_kwh_month"] * a.units().day_load_share["SV-0021"]
    possible = cur["pv_wp"] / 1000 * a.YIELD * 30.4
    return f"""<h1>4. "So what should I buy?" Every option side by side, including nothing</h1>
<p class=s style="margin:-1mm 0 1mm">In the app a customer executive goes through three steps (the customer, what they need, our advice) and gets the answer in these
plain words, with a line ready to read out. The maths sits behind "Show the calculation".</p>
{head("SV-0054", "solar hybrid, battery low when cuts start")}{compare("SV-0054")}
<p class=s><b>Why Rs 600 and not a bigger battery:</b> cuts here usually start near 20% charge. We assume a new battery would be run down the same
way, so a bigger one still starts mostly empty; holding 50% back changes that. It gives up some solar saving. Installer must confirm the setting exists.</p>
{head("SV-0009", "home UPS that already works")}{compare("SV-0009")}
<div class=c><div class=k><b>SV-0025:</b> {V('demo.SV-0025.answer')} (switches off with charge left). Price not in catalogue, so payback not calculable.</div>
<div class=k><b>SV-0021:</b> Change a setting: use solar first, keep half the battery for power cuts. Rs 600; Rs {inr(V('demo.SV-0021.avoided'))} a month = about {V('demo.SV-0021.avoided') / V('tariff.LT-1'):.0f} units x Rs
{V('tariff.LT-1'):.2f} (home daytime use {day_use:.0f} units; panels could make {possible:.0f}, made {cur['pv_kwh_month']:.0f}). Best case.</div></div>
<p class=s style="margin-top:1.5mm"><b>Power cuts covered</b> = how many of last year's recorded cuts (May 2025 to Apr 2026) the home gets through if they happened again; we want 9 in 10. <b>Record</b> = what happened;
<b>replay</b> = our model. <b>Benefit</b> = avoided base energy charges only (no fixed charge, surcharge, FPPCA, tax, true-up); subsidy not deducted.
Bill, budget, roof are made-up demo inputs; walk-ins tick their appliances in the app. Energy model accuracy: slide 5.</p>"""


def left_out():
    rows = [("Failure prediction (ML)", "No service outcomes to learn from or test against"),
            ("City-wide demand, dealer sales", "Not in the data"),
            ("Live alerts, calling", "Data stops 30 April 2026; no names, phones or CRM"),
            ("Complete bill forecast", "FPPCA, tax, surcharge and true-up not verified"),
            ("Subsidy in the quote", "Eligibility and approval not verified"),
            ("Compatibility sign-off", "Catalogue lists no charging, surge or panel-voltage limits"),
            ("Appliance detection, weather", "Not possible from this data"),
            ("Chatbot / LLM", "Every rupee must trace to a rule")]
    measures = [("Alerts confirmed", "alerts with a technician-confirmed fault / alerts investigated"),
                ("Time to first contact", "days from alert to first logged contact"),
                ("Repeat cases", "resolved cases with a repeat alert within 90 days / resolved cases with a full 90-day follow-up"),
                ("Replacements avoided", "replacement proposals dropped after technician review / proposals reviewed"),
                ("Advice rejected", "disputed recommendations / recommendations presented")]
    e = a.validate_energy()
    lead, lfp = e["lead_acid"], e["lfp"]
    energy = [("Lead-acid", f"{V('energy.lead_acid.median_abs_error_pct')}%", f"{lead['all']['windows']} of {lead['found']}", lead["all"]["units"]),
              ("Lithium (exploratory)", f"{V('energy.lfp.median_abs_error_pct')}%", f"{lfp['all']['windows']} of {lfp['found']}", lfp["all"]["units"])]
    return f"""<h1>5. What we left out, and the pilot that would prove it</h1><div class=c><div>{table(rows, ["Left out", "Why"])}</div>
<div>{table(measures, ["Pilot measure (no target promised)", "Definition"])}</div></div>
<div class=c><div><h2>How well the energy model matches recorded run-outs</h2>{table(energy, ["Battery", "Median absolute % error",
"Run-outs used", "Units"])}<p class=s>Predicted from each unit's earlier readings only, then compared with energy the home really used. Lithium under-predicts.
Left out: under 90% data coverage ({lead['left_out_low_coverage']}; {lfp['left_out_low_coverage']}) or no earlier data
({lead['left_out_no_earlier_data']}; {lfp['left_out_no_earlier_data']}). Tariff figures checked by our reviewer.</p></div>
<div><h2>Try it</h2><p style="font-size:13pt;line-height:1.5">Live demo: <b>{LIVE}</b><br>Code: <b>{CODE}</b></p>
<p class=s>Read-only online copy. Suryavolt and its customers are fictional.</p></div></div>
<h2>Handled, not hidden</h2><p>{inr(V('data.raw_rows'))} readings. Left out: {inr(V('data.exact_copies_removed'))} exact copies,
{V('data.conflicting_rows_removed')} conflicting rows, {V('data.invalid_timestamp_rows')} rows dated year 2000. Raw files unchanged.</p>
<h2>Next</h2><ul><li>Live gateway feed and CRM link. Technicians log each diagnosis: those become the labels that test every rule.</li>
<li>Get maker specifications (charging, surge, temperature) so "installer must confirm" can become pass or fail.</li></ul>"""


def main():
    pages = [field_guide(), alerts_slide(), area_slide(), buy_slide(), left_out()]
    foot = f"{BY}. Historical data to 30 April 2026, not live. Live demo: {LIVE} | Code: {CODE}"
    html = f"<!doctype html><meta charset=utf-8><style>{CSS}</style>" + "".join(
        f"<section{' class=dense' if i in (2, 3) else ''}>{page}<div class=n>{foot} | {i}/5</div></section>" for i, page in enumerate(pages, 1))
    src, pdf = OUT / "slides.html", OUT / "slides.pdf"
    src.write_text(html, encoding="utf-8")
    browser = next(b for b in BROWSERS if Path(b).exists())
    subprocess.run([browser, "--headless", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf}", src.as_uri()],
                   check=True, capture_output=True, timeout=120)
    evidence.write_markdown()
    print("wrote", pdf, "and EVIDENCE.md")


if __name__ == "__main__":
    main()
