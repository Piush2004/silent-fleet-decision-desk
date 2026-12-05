"""Backend and web app.  Run:  python server.py   then open http://127.0.0.1:8000   (after python pipeline.py)
Use  --db some/test.db  for trying things out without touching the real visit log."""
import argparse
import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import advisor as a
import evidence
import money

ROOT = Path(__file__).parent
DB = Path(os.environ.get("SILENT_DB", ROOT / "outputs" / "feedback.db"))
READONLY = os.environ.get("SILENT_READONLY") == "1"       # public copy: nobody can write to the case log
APPLIANCES = {"Wi-Fi router": (15, False), "LED lights (6)": (60, False), "Ceiling fans (3)": (210, False), "TV": (100, False),
              "Laptop": (60, False), "Fridge": (200, True), "Mixer": (500, True), "Desktop PC": (250, False),
              "Water pump": (750, True), "Inverter AC": (1200, True)}      # typical running watts, has a motor
MESSAGES = {   # drafts: a native speaker should check these
    "hi": "नमस्ते, सूर्यवोल्ट से। अप्रैल 2026 तक के रिकॉर्ड में आपके बैकअप सिस्टम से जुड़ी एक बात दिखी है। जाँच का समय तय करने के लिए 1 भेजें।",
    "kn": "ನಮಸ್ಕಾರ, ಸೂರ್ಯವೋಲ್ಟ್‌ನಿಂದ. ಏಪ್ರಿಲ್ 2026 ರವರೆಗಿನ ದಾಖಲೆಗಳಲ್ಲಿ ನಿಮ್ಮ ಬ್ಯಾಕಪ್ ವ್ಯವಸ್ಥೆಯ ಬಗ್ಗೆ ಒಂದು ವಿಷಯ ಕಂಡಿದೆ. ಪರಿಶೀಲನೆಗೆ 1 ಕಳುಹಿಸಿ.",
}
BANNER = "Historical fleet analysis, not live. Fleet data ends 30 April 2026."
DIAGNOSIS = ("diagnosis_fault_found", "diagnosis_no_fault")
NEEDS_NOTE = DIAGNOSIS + ("approve_hardware", "resolved", "disagree", "escalate_p1")

app = FastAPI(title="Suryavolt decision desk")


def clean(x):
    """JSON-safe: no NaN, no numpy types."""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, pd.Timestamp):
        return x.isoformat()
    if isinstance(x, np.generic):
        x = x.item()
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def records(df):
    return clean(df.to_dict("records"))


@lru_cache
def table(name):
    return pd.read_csv(a.OUT / name)


@lru_cache
def daily():
    return pd.read_csv(a.OUT / "daily.csv", parse_dates=["date"])


# ---------- case log ----------
def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS case_log (id INTEGER PRIMARY KEY, device_id TEXT NOT NULL, action TEXT NOT NULL, "
                "author TEXT NOT NULL, note TEXT NOT NULL, at TEXT NOT NULL)")
    return con


def history(device_id=None):
    with closing(db()) as con:
        rows = con.execute("SELECT device_id, action, author, note, at FROM case_log ORDER BY id").fetchall()
    keys = ("device_id", "action", "author", "note", "at")
    return [dict(zip(keys, r)) for r in rows if device_id in (None, r[0])]


def case(entries):
    """Where a unit's case stands. An alert is never a confirmed fault until a diagnosis says so."""
    state = "screening alert"
    for e in entries:
        state = {"contacted": "open case", "visit_scheduled": "open case", "diagnosis_fault_found": "confirmed fault",
                 "diagnosis_no_fault": "no fault found", "resolved": "resolved"}.get(e["action"], state)
    acts = {e["action"] for e in entries}
    return {"state": state, "p1": "escalate_p1" in acts, "diagnosed": bool(acts & set(DIAGNOSIS)),
            "hardware_released": bool(acts & set(DIAGNOSIS + ("approve_hardware",)))}


def need_unit(device_id):
    if device_id not in a.units().index:
        raise HTTPException(404, f"No unit called {device_id}")


@app.get("/api/meta")
def meta():
    banner = BANNER + (" Online demo: Suryavolt and its customers are fictional; saving is switched off." if READONLY else "")
    return {"banner": banner, "window": evidence.WINDOW, "subsidy": money.config()["subsidy"]["text"], "readonly": READONLY}


@app.get("/api/calls")
def calls():
    log = history()
    rows = records(table("call_list.csv"))
    for r in rows:
        mine = [e for e in log if e["device_id"] == r["device_id"]]
        r["case"] = case(mine)
        if r["case"]["p1"]:
            r["priority"] = "P1 immediate"      # only ever set by a named person
    rows.sort(key=lambda r: (r["priority"], -r["score"]))
    return {"window": evidence.WINDOW, "calls": rows, "cases": case_counts(log)}


def case_counts(log):
    """Pilot counts from the case log. An alert counts as confirmed only after a diagnosis that found a fault."""
    return {"alerts": len(table("call_list.csv")), "touched": len({e["device_id"] for e in log}),
            "investigated": len({e["device_id"] for e in log if e["action"] in ("visit_scheduled",) + DIAGNOSIS}),
            "confirmed": len({e["device_id"] for e in log if e["action"] == "diagnosis_fault_found"}),
            "disagreements": sum(e["action"] == "disagree" for e in log)}


@app.get("/api/units/{device_id}")
def unit(device_id: str):
    need_unit(device_id)
    f = a.units().loc[device_id]
    d = a.devices().loc[device_id]
    days = daily()[daily().device_id == device_id].drop(columns="device_id")
    cuts = a.cuts_for(device_id)
    call = table("call_list.csv").set_index("device_id")
    faults = table("fault_windows.csv")
    faults = faults[faults.device_id == device_id]
    seen = [{"code": code, "segments": len(g), "continuity_unknown": int((g.continuity == "unknown").sum()),
             "readings": int(g.readings.sum()), "first": str(g["first"].min())[:10], "last": str(g["last"].max())[:10],
             "at_last_reading": bool(g.at_last_reading.any())} for code, g in faults.groupby("code")]
    log = history(device_id)
    text = call.say[device_id] if device_id in call.index else None
    return clean({
        "device_id": device_id, "area": d.area, "model": d.model,
        "battery": "no battery" if d.battery_chemistry == "none" else
                   f"{'lithium' if d.battery_chemistry == 'lfp' else 'lead-acid'} {d.battery_capacity_ah:.0f} Ah battery (registry)",
        "first_seen": f.first_seen, "last_seen": f.last_seen, "coverage_pct": f.coverage_pct,
        "battery_change_on": f.get("battery_change_on"),
        "days": [dict(r, date=r["date"].strftime("%Y-%m-%d")) for r in days.to_dict("records")],
        "cuts": [{"start": c.start.isoformat(), "hours": c.hours, "kind": c.kind if c.flat else "on"} for c in cuts.itertuples()],
        "fault_windows": seen,
        "messages": {"en": f"Hello, this is Suryavolt. {text} Reply 1 to book a check.", **MESSAGES} if text else None,
        "history": log, "case": case(log),
    })


class Entry(BaseModel):
    action: Literal["contacted", "visit_scheduled", "diagnosis_fault_found", "diagnosis_no_fault", "approve_hardware",
                    "repair_recommended", "replacement_considered", "resolved", "disagree", "escalate_p1"]
    author: str = Field(max_length=80)
    note: str = Field("", max_length=500)


@app.post("/api/units/{device_id}/log", status_code=201)
def add_entry(device_id: str, entry: Entry):
    if READONLY:
        raise HTTPException(403, "Saving is switched off in the online copy")
    need_unit(device_id)
    author, note = entry.author.strip(), entry.note.strip()
    if not author:
        raise HTTPException(422, "Enter your name")
    if entry.action in NEEDS_NOTE and not note:
        raise HTTPException(422, "Write what was found or why: this step needs a note")
    now = case(history(device_id))
    if entry.action == "resolved" and not now["diagnosed"]:
        raise HTTPException(409, "Record a diagnosis before marking this resolved")
    if entry.action in ("repair_recommended", "replacement_considered") and now["state"] != "confirmed fault":
        raise HTTPException(409, "Needs a diagnosis that found a fault")
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(db()) as con, con:
        con.execute("INSERT INTO case_log (device_id, action, author, note, at) VALUES (?,?,?,?,?)",
                    (device_id, entry.action, author, note, at))
    return {"entry": {"device_id": device_id, "action": entry.action, "author": author, "note": note, "at": at},
            "case": case(history(device_id))}


# ---------- areas ----------
@app.get("/api/areas")
def areas():
    kinds = a.devices().groupby("area").area_type.first()
    cuts = a.all_cuts().merge(a.units()[["area"]], left_on="device_id", right_index=True)
    month = table("monthly.csv").merge(a.units()[["area"]], left_on="device_id", right_index=True)
    out = records(table("area_ranking.csv"))
    order = [5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3, 4]
    for r in out:
        m = month[month.area == r["area"]].groupby(["month", "device_id"])[["off", "valid"]].sum()
        days = pd.Series([31, 30, 31, 31, 30, 31, 30, 31, 31, 28, 31, 30], index=order)
        share = (m.off / m.valid).groupby("month").median().reindex(order)
        cover = (m.valid / (days.reindex(m.index.get_level_values("month")).to_numpy() * 288)).groupby("month").median().reindex(order)
        r["area_type"] = kinds[r["area"]]
        r["monthly_share_pct"] = [round(float(v) * 100, 2) if pd.notna(v) else None for v in share]
        r["monthly_coverage_pct"] = [round(min(float(v), 1) * 100, 1) if pd.notna(v) else None for v in cover]
        r["by_hour"] = [int(v) for v in cuts[cuts.area == r["area"]].start.dt.hour.value_counts().reindex(range(24), fill_value=0)]
        r["unit_ids"] = [d for d in a.units().index if a.units().area[d] == r["area"]]
    return clean(out)


# ---------- buying advice ----------
@app.get("/api/options")
def options():
    u = a.units()
    existing = [{"device_id": d, "area": u.area[d], "demo": a.DEMO.get(d)} for d in u.index if u.system_type[d] != "grid_tie_solar"]
    order = list(a.DEMO)
    existing.sort(key=lambda c: order.index(c["device_id"]) if c["device_id"] in order else len(order))
    return clean({"customers": existing, "areas": table("area_ranking.csv").area.tolist(),
                  "appliances": {k: {"watts": w, "motor": m} for k, (w, m) in APPLIANCES.items()},
                  "tariff_codes": [{"code": t["tariff_code"], "who": t["category"]} for t in money.config()["tariffs"]],
                  "discoms": money.config()["tariffs"][0]["discoms"]})


class Ask(BaseModel):
    mode: Literal["existing", "walkin"]
    device_id: str | None = None
    area: str | None = None
    bill: float = Field(ge=0, le=200_000)
    budget: float = Field(ge=0, le=5_000_000)
    roof_m2: float = Field(ge=0, le=5_000)
    discom: str | None = None
    tariff_code: str | None = None
    units_kwh: float | None = Field(None, ge=0, le=100_000)
    backup_hours: float = Field(0, ge=0, le=72)
    gruha_jyothi: bool = False
    need_backup: bool = True
    has_solar: bool = False
    appliances: list[str] = Field(default_factory=list, max_length=20)
    extra_watts: float = Field(0, ge=0, le=20_000)


def build_home(q: Ask):
    money_in = dict(discom=q.discom or None, tariff_code=q.tariff_code or None, units_kwh=q.units_kwh, backup_hours=q.backup_hours)
    if q.mode == "existing":
        need_unit(q.device_id)
        defer = q.device_id in a.open_alerts() and not case(history(q.device_id))["hardware_released"]
        try:
            home, cuts = a.home_from_unit(q.device_id, q.bill, q.budget, q.roof_m2, q.gruha_jyothi, q.need_backup,
                                          defer_hardware=defer, **money_in)
        except ValueError as err:
            raise HTTPException(422, str(err))
        return home, cuts, q.device_id
    if q.area not in set(a.units().area):
        raise HTTPException(422, "Choose an area from the list")
    unknown = [x for x in q.appliances if x not in APPLIANCES]
    if unknown:
        raise HTTPException(422, f"Unknown appliance: {', '.join(unknown)}")
    chosen = [APPLIANCES[x] for x in set(q.appliances)]
    watts = sum(w for w, _ in chosen) + q.extra_watts
    if q.need_backup and watts <= 0:
        raise HTTPException(422, "Pick at least one thing that must stay on, or say backup is optional")
    proxy = a.typical_home(q.area)
    u = a.units()
    home = dict(bill=q.bill, budget=q.budget, roof_m2=q.roof_m2, gruha_jyothi=q.gruha_jyothi, need_backup=q.need_backup,
                backup_w=float(max(watts, 50)), peak_w=float(max(watts, 50)), motor_w=float(max([w for w, m in chosen if m], default=0)),
                current=None, has_solar=q.has_solar, day_share=float(u.day_load_share[u.area == q.area].median()), **money_in)
    return home, a.cuts_for(proxy), proxy


def basis(q, home, cuts, source, verdict):
    """What was observed, told to us, assumed, calculated, not established, and what a person must verify."""
    entry, no_tariff = money.tariff(home.get("discom"), home.get("tariff_code"))
    units_month, how = a.monthly_units(home, entry)
    stayed = 1 - cuts.flat.mean() if len(cuts) else None
    observed = [f"{len(cuts)} power cuts recorded for {source}"]
    if q.mode == "existing":
        f = a.units().loc[source]
        observed += [f"Stayed powered through {stayed:.0%} of them" if stayed is not None else "No cuts recorded",
                     f"Typical load in a cut {home['backup_w']:.0f} W, 99th percentile load {home['peak_w']:.0f} W",
                     f"Last reading from this unit {f.last_seen}"]
    else:
        observed.append(f"This is the middle unit in {q.area}, not the customer's own history")
    customer = [f"Bill Rs {q.bill:,.0f}, budget Rs {q.budget:,.0f}, roof {q.roof_m2:.0f} m2",
                f"Tariff {home.get('discom') or 'not given'} {home.get('tariff_code') or ''}".strip()]
    E = a.E
    assumed = [f"Inverter efficiency {E['inverter_efficiency']:.0%}, shutdown at {E['empty_soc_pct']}% charge",
               f"Solar {E['solar_kwh_per_kwp_day']} units per kWp per day; battery life is a rough range",
               "All listed appliances can run together"]
    calculated = ["No monthly units: tariff unknown" if units_month is None else f"{units_month:.0f} units a month ({how})",
                  f"{'' if home.get('backup_hours') else 'Example (no hours asked): '}for {home.get('backup_hours') or 4:g} h at "
                  f"{home['backup_w']:.0f} W you need about "
                  f"{home['backup_w'] * (home.get('backup_hours') or 4) / 1000 / E['inverter_efficiency']:.1f} kWh usable"]
    calculated.append(f"Savings are avoided base energy charges at Rs {entry['energy_inr_per_kwh']:.2f} a unit" if entry
                      else f"Savings and payback not calculated: {no_tariff}")
    open_checks = [c for c in (verdict.checks if verdict is not None else []) if c["state"] == "unknown"]
    return {"Observed": observed, "Customer told us": customer, "Assumed": assumed, "Calculated": calculated,
            "Not established": [f"{c['check']}: {c['detail']}" for c in open_checks] + [money.config()["subsidy"]["text"]],
            "A person must verify": [f"{c['check']} on site" for c in open_checks] or ["Condition of the equipment at the premises"]}


@app.post("/api/advise")
def advise(q: Ask):
    home, cuts, source = build_home(q)
    table_, verdict, reason = a.advise(home, cuts)
    return clean({
        "reason": reason, "verdict": None if verdict is None else int(verdict.name), "options": records(table_),
        "deferred": bool(home.get("defer_hardware")), "stayed": (1 - cuts.flat.mean()) if len(cuts) and q.mode == "existing" else None,
        "cuts": [{"start": c.start.isoformat(), "hours": c.hours} for c in cuts.itertuples()],
        "basis": basis(q, home, cuts, source, verdict), "changes": a.what_changes(home, cuts),
    })


@app.get("/api/proof")
def proof():
    log = history()
    return clean({
        "data": json.loads((a.OUT / "data_quality.json").read_text()),
        "energy": a.validate_energy(),
        "evidence": {r["id"]: r["value"] for r in evidence.records()},
        "time_travel": json.loads((a.OUT / "time_travel.json").read_text()),
        "cases": case_counts(log),
    })


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")

if __name__ == "__main__":
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", help="visit log file to use")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.db:
        DB = Path(args.db)
    uvicorn.run(app, host="127.0.0.1", port=args.port)
