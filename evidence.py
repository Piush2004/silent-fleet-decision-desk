"""Every headline figure as a record: value, source, formula, window, class and caveat.
The app and the slides read these records; `python evidence.py` writes EVIDENCE.md from the same ones."""
import json
from functools import lru_cache

import pandas as pd

import advisor as a
import money

WINDOW, YEAR = "1 Feb to 30 Apr 2026", "1 May 2025 to 30 Apr 2026"
CLASSES = ("telemetry-reported", "registry-recorded", "customer-provided", "catalogue", "official policy",
           "assumed", "calculated", "unverified")


def rec(id, value, unit, source, fields, filter, window, formula, cls, caveat):
    assert cls in CLASSES, cls
    return dict(id=id, value=value, unit=unit, source=source, fields=fields, filter=filter, window=window,
                formula=formula, cls=cls, caveat=caveat)


@lru_cache
def records():
    q = json.loads((a.OUT / "data_quality.json").read_text())
    calls = pd.read_csv(a.OUT / "call_list.csv")
    areas = pd.read_csv(a.OUT / "area_ranking.csv")
    past = json.loads((a.OUT / "time_travel.json").read_text())
    u = a.units()
    out = []
    add = lambda *x: out.append(rec(*x))
    tele = "telemetry CSVs"

    for key, label in [("raw_rows", "readings received"), ("removed", "rows excluded from analysis"),
                       ("exact_copies_removed", "exact copies"), ("conflicting_rows_removed", "conflicting rows"),
                       ("invalid_timestamp_rows", "year-2000 rows")]:
        add(f"data.{key}", q[key], "rows", tele, "all", label, YEAR, "count", "calculated", "raw files unchanged")

    for level, n in calls.priority.value_counts().items():
        add(f"alerts.{level.split()[0]}", int(n), "units", "outputs/call_list.csv", "priority", level, WINDOW,
            "units whose top screening rule is at this level", "calculated", "screening alerts, not confirmed faults")

    for r in areas.itertuples():
        slug = r.area.replace(" ", "_")
        add(f"area.{slug}.off_share_pct", round(r.off_sample_share * 100, 2), "% of valid samples", tele,
            "grid_voltage_v, grid_power_w", "voltage below 50 V and no grid power; middle unit of area", YEAR,
            "median over units of off samples / valid samples", "calculated", "5-minute snapshots; not demand")
        add(f"area.{slug}.coverage_pct", round(r.valid_coverage_pct, 1), "%", tele, "grid_voltage_v", "valid readings", "each unit's own window",
            "valid / expected 5-minute slots", "calculated", "missing readings may not be random")
        if pd.notna(r.est_off_hours_month):
            add(f"area.{slug}.est_hours", round(r.est_off_hours_month, 1), "hours a month", "off share", "-", "coverage at least 90%",
                YEAR, "share x 730", "calculated", "estimated by extrapolation, not measured outage time")
        add(f"area.{slug}.alert_units", int(r.units_with_alert), f"of {int(r.units)} units", "outputs/call_list.csv", "priority",
            "P2 or P3", WINDOW, "count", "calculated", "limited sample" if r.units < 5 else "small sample")

    for chem, v in a.validate_energy().items():
        base = f"energy.{chem}"
        caveat = "exploratory" if v["exploratory"] else ""
        add(f"{base}.windows", v["all"]["windows"], "run-outs", tele, "load_power_w", "emptied, 90% window coverage", YEAR,
            "count", "calculated", f"{v['all']['units']} distinct units; {v['left_out']} left out. {caveat}")
        add(f"{base}.units", v["all"]["units"], "units", tele, "device_id", "as above", YEAR, "distinct count", "calculated", caveat)
        for key in ("median_abs_error_pct", "p90_abs_error_pct", "mean_signed_error_pct"):
            add(f"{base}.{key}", round(v["all"][key], 1), "%", tele, "load_power_w, battery_current_a, battery_soc_pct",
                "run-outs", YEAR, "(predicted - integrated load energy) / observed; share from earlier readings, "
                "shutdown level from other units", "calculated", caveat or "assumes registry Ah and bank volts")

    c = a.check_replay()
    hit, miss, false = int(c.hit.sum()), int(c.miss.sum()), int(c.false_alarm.sum())
    add("replay.cuts", int(c.cuts.sum()), "cuts", tele, "-", "after share first measurable", YEAR, "count", "calculated", "")
    add("replay.recall_pct", round(100 * hit / (hit + miss)), "%", tele, "-", "empty run-outs", YEAR, "hit / (hit + miss)", "calculated", "")
    add("replay.precision_pct", round(100 * hit / (hit + false)), "%", tele, "-", "cuts called empty", YEAR, "hit / (hit + false)",
        "calculated", "the replay errs on the gloomy side")

    for t in past:
        for key, value in (("flagged", t["flagged"]), ("right", t["rule"]["right"]), ("baseline_right", t["baseline"]["right"]),
                           ("had_trouble", t["had_trouble"]), ("cohort", t["cohort"])):
            add(f"past.{t['as_of']}.{key}", value, "units", "power_cuts.csv", "flat, separate, kind", "see formula",
                "90 days before, 56 days after", "flagged = 3+ separate run-outs or switch-offs; trouble = output lost later",
                "calculated", "exploratory; same units recur across dates")
    for d in PANELS:
        for i, row in enumerate(panel(d)):
            for key in ("option", "pay", "benefit", "payback", "cover", "verdict"):
                add(f"panel.{d}.{i}.{key}", row[key], "", "advisor replay and catalogue", "-", "option comparison", YEAR,
                    "see advisor.option and advisor.pick", "calculated", "demo customer inputs; base charges only")
    for key, f in (("min", min), ("max", max)):
        add(f"past.rule_precision_{key}_pct", round(100 * f(t["rule"]["precision"] for t in past)), "%", "power_cuts.csv", "flat",
            "3+ separate run-outs or switch-offs in 90 days", "four past dates", "flagged units with trouble in next 56 days / flagged",
            "calculated", "repeat trouble only")
    add("past.baseline_max_pct", round(100 * max(t["baseline"]["precision"] for t in past)), "%", "daily.csv", "cycle_count",
        "same number of units by cycle count", "four past dates", "as above", "calculated", "comparison")

    swapped = u[u.battery_change_on.notna()]
    never = u[u.battery_change_on.isna() & (u.chemistry == "lfp")]
    note = "battery change inferred from telemetry, not confirmed; threshold chosen after seeing these cases"
    add("cell.changes", len(swapped), "units", tele, "cycle_count, battery_soh_pct", "cycle count falls", YEAR, "count", "calculated", note)
    add("cell.caught", int(swapped.rise_lead_days.notna().sum()), "units", tele, "cell_imbalance_mv", "up 15 mV in 14 days", YEAR, "count",
        "calculated", note)
    add("cell.lead_days", sorted({int(x) for x in swapped.rise_lead_days.dropna()}), "days", tele, "cell_imbalance_mv", "first rise",
        YEAR, "change date - first rise date", "calculated", note)
    add("cell.false_alarms", int(never.first_rise.notna().sum()), f"of {len(never)} lithium units", tele, "cell_imbalance_mv",
        "no change seen", YEAR, "count", "calculated", note)

    for d, asked in a.DEMO.items():
        home, cuts = a.home_from_unit(d, defer_hardware=d in a.open_alerts(), **asked)
        table, v, _ = a.advise(home, cuts)
        src = "advisor replay"
        add(f"demo.{d}.cuts", len(cuts), "cuts", tele, "grid_voltage_v", "this unit", YEAR, "count", "calculated", "")
        add(f"demo.{d}.recorded_pct", round(100 * (1 - cuts.flat.mean())), "%", tele, "load_power_w, fault_code", "stayed powered", YEAR,
            "1 - share of cuts with output lost", "telemetry-reported", "")
        add(f"demo.{d}.today_pct", round(100 * table["Cuts fully covered"].iloc[0]), "%", src, "-", "keep what they have", YEAR,
            "replayed cuts stayed on / cuts", "calculated", "model, not record")
        add(f"demo.{d}.answer", None if v is None else v.Option, "", src, "-", "pick rule", "-", "see advisor.pick", "calculated",
            "demo customer inputs")
        if v is not None:
            pay, save = v["Pay today (Rs)"], v["Saves per month (Rs)"]
            add(f"demo.{d}.status", v.Status, "", src, "-", "-", "-", "checks", "calculated", "")
            add(f"demo.{d}.pay", None if pd.isna(pay) else int(pay), "Rs", "catalogue.csv", "price_inr", "-", "current", "catalogue price",
                "catalogue", "installation extras not priced")
            add(f"demo.{d}.cover_pct", round(100 * v["Cuts fully covered"]), "%", src, "-", "chosen option", YEAR, "replay", "calculated", "")
            add(f"demo.{d}.avoided", None if pd.isna(save) else int(save), "Rs a month", "KERC base tariff", "energy rate",
                "base energy charge only", "FY2026-27", "avoided units x base rate", "calculated",
                "no FPPCA, tax, surcharge, true-up")
        for k in ("bill", "budget", "tariff_code"):
            add(f"demo.{d}.{k}", asked[k], "", "demo input", "-", "-", "-", "typed in", "customer-provided", "made up for the demo")

    for t in money.config()["tariffs"]:
        add(f"tariff.{t['tariff_code']}", t["energy_inr_per_kwh"], "Rs/kWh", t["source"], "energy charge", t["category"],
            f"{t['effective_from']} to {t['effective_to']}", "base schedule", "official policy", "; ".join(t["limits"]))
    for name, value in money.config()["engineering"].items():
        add(f"assumption.{name}", value, "", "config/assumptions.json", "-", "-", "-", "set by us", "assumed", "not a maker specification")
    return out


PANELS = {"SV-0054": None,       # every option
          "SV-0009": ("Buy nothing new", "New battery only: tubular 150Ah", "Suryavolt Aria Pro 1000 + tubular 150Ah",
                      "Suryavolt Helios 1150", "Keep backup + add grid-tie")}


@lru_cache
def panel(device):
    """One home's options side by side, in words a customer can read. Never a number where none can be calculated."""
    home, cuts = a.home_from_unit(device, defer_hardware=device in a.open_alerts(), **a.DEMO[device])
    table, verdict, _ = a.advise(home, cuts)
    wanted = PANELS.get(device)
    rows = []
    for i, o in table.iterrows():
        if wanted and not o.Option.startswith(wanted):
            continue
        pay, save, months = o["Pay today (Rs)"], o["Saves per month (Rs)"], o["Payback (months)"]
        pay = None if pd.isna(pay) else int(pay)
        save = None if pd.isna(save) else int(save)
        if pay == 0:
            payback = "nothing spent"
        elif pay is None:
            payback = "not calculable: no price"
        elif save is None:
            payback = "not calculable: no tariff"
        elif save < 0:
            payback = "none: costs money monthly"
        elif save == 0:
            payback = "none: saves no money"
        else:
            payback = f"{int(months)} month{'s' if months != 1 else ''}"
        if verdict is not None and i == verdict.name:
            note = "CHOSEN" if o.Status == a.MEETS else "CHOSEN, installer to confirm"
        elif o.Status == a.UNSUITABLE:
            note = "No: " + o["Why not"].replace("Past cuts: ", "").replace("Budget: ", "over budget, ")
        elif o.Status == a.DEFERRED:
            note = "Waits for diagnosis"
        elif pd.notna(months) and months > a.MAX_PAYBACK:
            note = f"No: payback over {a.MAX_PAYBACK} months"
        else:
            note = "Works; not needed: costs more"
        rows.append(dict(option=o.Option, pay="not priced" if pay is None else f"Rs {pay:,}",
                         benefit="not calculable" if save is None else (f"-Rs {-save:,}" if save < 0 else f"Rs {save:,}"),
                         payback=payback, hours=f"{o['Backup hours']:.1f} h", cover=f"{round(100 * o['Cuts fully covered'])}%",
                         verdict=note))
    return tuple(rows)


def value(id):
    return next(r["value"] for r in records() if r["id"] == id)


def write_markdown():
    cols = ["id", "value", "unit", "cls", "source", "fields", "filter", "window", "formula", "caveat"]
    lines = ["# Evidence sheet", "", "Generated by `python evidence.py`. Do not edit by hand.", "",
             "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(r[c]).replace("|", "/") for c in cols) + " |" for r in records()]
    (a.ROOT / "EVIDENCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_markdown()
    print(len(records()), "records written to EVIDENCE.md")
