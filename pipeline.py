"""Clean all 54 units, build per-unit facts, screening alerts, area view, data-quality report.

Run:  python pipeline.py      (about 1 minute, raw data is never changed)
"""
from pathlib import Path
import json
import numpy as np
import pandas as pd

ROOT = Path(__file__).parent
DATA = ROOT / "silent_fleet_data" / "silent_fleet_data"
OUT = ROOT / "outputs"
DATA_END = pd.Timestamp("2026-04-30 23:55")      # last reading in the export. Historical data, not live
RECENT = pd.Timestamp("2026-02-01")                # screening window: 1 Feb to 30 Apr 2026
WINDOW = "1 Feb to 30 Apr 2026"

# Engineering thresholds. Assumptions, not manufacturer limits (see ASSUMPTIONS.md).
IMBALANCE_MV = 45      # 7-day median cell imbalance that triggers a battery check
SOH_DROP_PTS = 6       # reported health lost in the year
CAP_FADE = 0.08        # lead-acid: measured capacity lost, first vs last 90 days
CAP_LOW = 0.62         # lead-acid: measured capacity as share of label (fleet median is about 0.66)
SETTING_SHARE = 0.9    # midday grid share that means the inverter prefers grid over solar
HOT_C = 38             # 95th percentile battery temperature
RUN_FLAT_N = 3         # separate shutdown events inside the window
OVERLOAD_N = 5         # overload episodes inside the window
CELL_RISE_MV = 15      # daily-median cell gap up this much in 14 days (our screening rule)
LOW_START_SOC = 30     # lithium battery already this low when a cut starts = reserve too small
MIN_COVERAGE = 90      # per cent of expected readings needed before extrapolating


def load_unit(device_id, fw):
    """One schema for both gateway formats. Battery current: positive = discharging."""
    raw = pd.read_csv(DATA / "telemetry" / f"{device_id}.csv")
    if str(fw).startswith("1"):
        err = raw.err.map(lambda x: None if pd.isna(x) else (f"E{int(x):02d}" if 0 <= x <= 6 else "UNMAPPED"))
        df = pd.DataFrame({
            "timestamp": pd.to_datetime(raw.ts, unit="s", utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None),
            "grid_voltage_v": raw.vac_in, "grid_power_w": raw.p_grid, "pv_power_w": raw.p_pv,
            "load_power_w": raw.p_out, "battery_voltage_v": raw.vbat, "battery_current_a": -raw.ibat,
            "battery_soc_pct": raw.soc, "battery_soh_pct": raw.soh,
            "battery_temp_c": (raw.tbat.where(raw.tbat > -30) - 32) * 5 / 9,   # drop -40 before converting
            "cell_imbalance_mv": raw.dv_cell, "fault_code": err, "cycle_count": raw.cyc,
        })
    else:
        df = raw.drop(columns=["device_id", "battery_status"])
        df["timestamp"] = pd.to_datetime(df.timestamp)
    return clean(df, device_id)



def clean(df, device_id):
    """Analysis copy only: raw files are never changed. What was removed is recorded in df.attrs["quality"]."""
    q = dict(device_id=device_id, raw_rows=len(df))
    bad = df.timestamp < "2025-01-01"                       # SV-0054 clock reset to year 2000
    q["invalid_timestamp_rows"] = int(bad.sum())
    df = df[~bad]
    before = len(df)
    df = df.drop_duplicates()
    q["exact_copies_removed"] = before - len(df)
    clash = df.timestamp.duplicated(keep=False)             # same time, different values: drop every version
    q["conflicting_rows_removed"] = int(clash.sum())
    q["conflicting_timestamps"] = ";".join(sorted({str(t) for t in df.timestamp[clash]}))
    df = df[~clash].sort_values("timestamp", kind="stable").reset_index(drop=True)
    q["soc_out_of_range_blanked"] = int((df.battery_soc_pct > 100).sum())
    df["battery_soc_pct"] = df.battery_soc_pct.where(df.battery_soc_pct.between(0, 100))
    q["temperature_sentinel_blanked"] = int((df.battery_temp_c <= -30).sum())
    df["battery_temp_c"] = df.battery_temp_c.where(df.battery_temp_c > -30)
    dropout = (df.grid_voltage_v < 50) & (df.grid_power_w > 20)     # voltage read failed
    q["grid_voltage_dropouts_blanked"] = int(dropout.sum())
    df.loc[dropout, "grid_voltage_v"] = np.nan
    if device_id == "SV-0052":                                      # stuck temperature sensor
        run = df.battery_temp_c.ne(df.battery_temp_c.shift()).cumsum()
        df.loc[df.groupby(run).battery_temp_c.transform("size") > 288, "battery_temp_c"] = np.nan
    q["other_out_of_range"] = int((df.battery_soh_pct > 100).sum() + (df.grid_voltage_v > 300).sum()
                                  + (df.load_power_w < 0).sum() + (df.pv_power_w < 0).sum())
    q["unknown_fault_codes"] = int((df.fault_code == "UNMAPPED").sum())
    q["fault_blank"] = int(df.fault_code.isna().sum())              # blank = not reported, never E00
    q["clean_rows"] = len(df)
    q["first_seen"], q["last_seen"] = df.timestamp.min(), df.timestamp.max()
    expected = int((q["last_seen"] - q["first_seen"]) / pd.Timedelta(minutes=5)) + 1
    q["expected_rows_in_own_window"] = expected
    q["coverage_pct"] = round(100 * len(df) / expected, 1)
    q["unsupported_fields"] = ";".join(c for c in df.columns[1:] if df[c].isna().all())
    df.attrs["quality"] = q
    return df


def episodes(df, mask):
    """Group flagged readings; a gap over 15 minutes starts a new episode."""
    rows = df[mask]
    if rows.empty:
        return []
    group = (rows.timestamp.diff() > pd.Timedelta(minutes=15)).cumsum()
    return [g for _, g in rows.groupby(group)]


def capacity_ratio(df, ah):
    """Amp-hours delivered per 100% of charge, as a share of the label."""
    step = df.timestamp.diff() == pd.Timedelta(minutes=5)
    dsoc = -df.battery_soc_pct.diff()
    use = step & (df.battery_current_a > 1) & (dsoc > 0) & (dsoc < 20)
    if dsoc[use].sum() < 100:           # under one full discharge of evidence
        return None
    return float((df.battery_current_a[use].sum() / 12) / (dsoc[use].sum() / 100) / ah)


def prior_share(df, ah):
    """Measured share using only readings BEFORE each row: amp-hours per 100 points of charge / label."""
    step = df.timestamp.diff() == pd.Timedelta(minutes=5)
    dsoc = -df.battery_soc_pct.diff()
    use = step & (df.battery_current_a > 1) & (dsoc > 0) & (dsoc < 20)
    amp_h = (df.battery_current_a.where(use, 0).fillna(0) / 12).cumsum().shift(fill_value=0)
    points = dsoc.where(use, 0).fillna(0).cumsum().shift(fill_value=0)
    return (amp_h / (points / 100) / ah).where(points >= 100)


def run_out_energy(g, share):
    """What the battery delivered in a cut that emptied it: AC from load, DC from volts x amps."""
    on = g[g.load_power_w > 5]
    if on.empty:
        return {}
    slots = int((on.timestamp.iloc[-1] - on.timestamp.iloc[0]) / pd.Timedelta(minutes=5)) + 1
    dc = on.battery_voltage_v * on.battery_current_a.clip(lower=0)
    return dict(ac_wh=on.load_power_w.sum() / 12, dc_wh=dc.sum() / 12 if dc.notna().all() else None,
                window_coverage=len(on) / slots, end_soc=on.battery_soc_pct.iloc[-1], share_prior=share)


def fault_windows(df, device_id):
    """Same-code readings up to 15 minutes apart form one observed segment. A gap never proves a fault cleared."""
    rows = []
    for code in ("E01", "E02", "E03", "E04", "E05", "E06"):
        previous = None
        for g in episodes(df, df.fault_code == code):
            between = df[(df.timestamp > previous) & (df.timestamp < g.timestamp.iloc[0])] if previous is not None else None
            cleared = bool(between is not None and (between.fault_code == "E00").any())
            rows.append(dict(device_id=device_id, code=code, first=g.timestamp.iloc[0], last=g.timestamp.iloc[-1],
                             readings=len(g), cleared_before=cleared, continuity="separate" if cleared or previous is None else "unknown",
                             at_last_reading=bool(g.timestamp.iloc[-1] == df.timestamp.iloc[-1])))
            previous = g.timestamp.iloc[-1]
    return rows


def unit_facts(dev, df):
    d = dev.device_id
    months = len(df) / 288 / 30.4                       # months actually reported
    has_batt = dev.battery_chemistry != "none"
    f = dict(device_id=d, area=dev.area, system_type=dev.system_type, sku=dev.sku, chemistry=dev.battery_chemistry,
             volts=dev.system_voltage_v, ah=dev.battery_capacity_ah, rated_w=dev.rated_w, pv_wp=dev.pv_capacity_wp,
             coverage_pct=df.attrs["quality"]["coverage_pct"], months=months,
             first_seen=str(df.timestamp.min().date()), last_seen=str(df.timestamp.max().date()))

    cuts = []
    soc_prev, load_prev = df.battery_soc_pct.shift(), df.load_power_w.shift()
    share = prior_share(df, dev.battery_capacity_ah) if has_batt else None
    normal = df.timestamp[(df.grid_voltage_v >= 185)].to_numpy()          # mains seen present
    last_end = None
    for g in episodes(df, (df.grid_voltage_v < 50) & (df.grid_power_w.fillna(0) <= 20)):
        flat = bool(has_batt and ((g.fault_code == "E03").any() or (g.load_power_w < 5).any()))
        kind = None
        if flat:   # empty battery, or unit tripped with charge left (overload)
            kind = "empty" if g.battery_soc_pct.min() <= 20 else "tripped"
        start = g.timestamp.iloc[0]
        # a new event only if mains was actually observed since the previous cut (a reporting gap is not enough)
        separate = last_end is None or bool(((normal > np.datetime64(last_end)) & (normal < np.datetime64(start))).any())
        last_end = g.timestamp.iloc[-1]
        energy = run_out_energy(g, share[g.index[0]]) if kind == "empty" else {}
        cuts.append(dict(**energy, separate=separate, start=start, hours=len(g) / 12, flat=flat, kind=kind,
                         min_soc=g.battery_soc_pct.min(), load_w=g.load_power_w[g.load_power_w > 5].median(),
                         soc_before=soc_prev[g.index[0]], load_before_w=load_prev[g.index[0]]))
    c = pd.DataFrame(cuts, columns=["start", "hours", "flat", "kind", "min_soc", "load_w", "soc_before", "load_before_w",
                                    "separate", "ac_wh", "dc_wh", "window_coverage", "end_soc", "share_prior"])
    valid = df.grid_voltage_v.notna()
    f["mains_off_share"] = float(((df.grid_voltage_v < 50) & (df.grid_power_w.fillna(0) <= 20)).sum() / max(valid.sum(), 1))
    f["valid_coverage_pct"] = round(100 * valid.sum() / df.attrs["quality"]["expected_rows_in_own_window"], 1)
    rc = c[c.start >= RECENT] if len(c) else c
    f.update(cuts_per_month=len(c) / months, cut_median_h=c.hours.median(), cut_p90_h=c.hours.quantile(.9),
             off_h_per_month=c.hours.sum() / months, run_flat_year=int(c.flat.sum()), run_flat_90d=int(rc.flat.sum()),
             soc_before_90d=rc.soc_before.median(),
             empty_90d=int(((rc.kind == "empty") & rc.separate.astype(bool)).sum()),
             tripped_90d=int(((rc.kind == "tripped") & rc.separate.astype(bool)).sum()),
             deep_90d=int((rc.min_soc < 20).sum()), outage_load_w=c.load_w.median(),
             brownout_h_per_month=((df.grid_voltage_v >= 50) & (df.grid_voltage_v < 185)).sum() / 12 / months)

    recent = df[df.timestamp >= RECENT]
    if dev.system_type != "grid_tie_solar":
        over = episodes(recent, recent.load_power_w > dev.rated_w)
        f.update(overload_90d=len(over), peak_w=recent.load_power_w.max(),
                 overload_hour=int(pd.Series([g.timestamp.iloc[0].hour for g in over]).mode()[0]) if over else None,   # mode: median breaks at midnight
                 load_p99_w=df.load_power_w.quantile(.99),
                 load_kwh_month=df.load_power_w.sum() / 12000 / months,
                 day_load_share=df.load_power_w[df.timestamp.dt.hour.between(6, 17)].sum() / df.load_power_w.sum())
    f["grid_kwh_month"] = df.grid_power_w.clip(lower=0).sum() / 12000 / months

    if has_batt:
        first = df[df.timestamp < df.timestamp.min() + pd.Timedelta(days=90)]
        cap_first, cap_last = capacity_ratio(first, dev.battery_capacity_ah), capacity_ratio(recent, dev.battery_capacity_ah)
        f.update(cap_ratio=capacity_ratio(df, dev.battery_capacity_ah), cap_first=cap_first, cap_last=cap_last,
                 cap_fade=(1 - cap_last / cap_first) if cap_first and cap_last else None,
                 temp_p95=recent.battery_temp_c.quantile(.95), e04_90d=int((recent.fault_code == "E04").sum()))
        daily = df.set_index("timestamp").resample("D").median(numeric_only=True)
        if df.battery_soh_pct.notna().any():
            # Cycle count falls and health jumps: consistent with a battery change (no service record). Use data after it.
            swaps = daily.index[daily.cycle_count.diff() < -20]
            cur = daily[daily.index >= swaps[-1]] if len(swaps) else daily
            f.update(battery_change_on=str(swaps[-1].date()) if len(swaps) else None,
                     soh_now=cur.battery_soh_pct.tail(7).median(),
                     soh_drop=cur.battery_soh_pct.head(7).median() - cur.battery_soh_pct.tail(7).median(),
                     imbalance_mv=daily.cell_imbalance_mv.tail(7).median())
            gap7 = daily.cell_imbalance_mv.rolling(7, min_periods=4).median()
            rise = gap7 - gap7.shift(14)
            before_swap = rise[(rise >= CELL_RISE_MV) & (rise.index < (swaps[0] if len(swaps) else daily.index[-1] + pd.Timedelta(days=1)))]
            f.update(cell_rise_mv=rise.iloc[-1], first_rise=str(before_swap.index[0].date()) if len(before_swap) else None,
                     rise_lead_days=int((swaps[0] - before_swap.index[0]).days) if len(before_swap) and len(swaps) else None)
            imb = daily.cell_imbalance_mv.rolling(7).median()
            stop = swaps[0] if len(swaps) else daily.index[-1] + pd.Timedelta(days=1)
            hit = imb[(imb >= IMBALANCE_MV) & (imb.index < stop)]
            f.update(first_alarm=str(hit.index[0].date()) if len(hit) else None,
                     lead_days=int((stop - hit.index[0]).days) if len(hit) and len(swaps) else None)

    if dev.system_type != "home_ups":
        sun = df[df.timestamp.dt.hour.between(10, 14) & (df.grid_voltage_v > 150)]
        f["pv_kwh_month"] = df.pv_power_w.sum() / 12000 / months
        f["yield_kwh_kwp_day"] = f["pv_kwh_month"] / 30.4 / (dev.pv_capacity_wp / 1000)
        if dev.system_type == "solar_hybrid":
            f["day_grid_share"] = sun.grid_power_w.sum() / max(sun.load_power_w.sum(), 1)
            morning = df[df.timestamp.dt.hour < 11]
            full = morning[morning.battery_soc_pct >= 99].timestamp.dt.date.nunique()
            f["full_by_11_share"] = full / df.timestamp.dt.date.nunique()
    c["device_id"] = d
    day = df.set_index("timestamp").resample("D").agg({"battery_soh_pct": "median", "cell_imbalance_mv": "median",
                                                     "battery_temp_c": "max", "battery_soc_pct": "min",
                                                     "load_power_w": "max", "cycle_count": "max"}).round(1)
    day.insert(0, "device_id", d)
    month = df.assign(month=df.timestamp.dt.month, valid=valid,
                      off=(df.grid_voltage_v < 50) & (df.grid_power_w.fillna(0) <= 20)).groupby("month")[["valid", "off"]].sum()
    month.insert(0, "device_id", d)
    return f, c, day.rename_axis("date"), month.reset_index()


def gt(x, limit):
    return x is not None and pd.notna(x) and x >= limit


QUESTIONS = {
    "cell": "Any swelling, smell or heat near the battery? Has anyone serviced or changed it?",
    "reserve": "Does backup often run out in a cut? Would you give up some bill saving to keep more for cuts?",
    "capacity": "How long does backup last now? When was water last topped up?",
    "empty": "How long was the power off? What was switched on?",
    "trip": "Does it beep and switch off? Which appliances were running then?",
    "overload": "Which appliances run together in that hour? Any new AC, pump or heater?",
    "setting": "Has anyone changed the inverter settings? Do you prefer saving the bill or keeping the battery full?",
    "heat": "Where is the battery kept? Is there airflow?",
    "silent": "Is the Wi-Fi working? Was the unit switched off?",
}
LEVEL = {2: "P2 high", 3: "P3 medium", 4: "P4 monitor"}     # P1 is set only by named staff, never by telemetry


def call_row(f):
    """Screening alert for one unit. Historical evidence, not a confirmed fault."""
    issues = []   # (level, weight, key, problem, evidence, script, action, cost_inr or None)
    n = lambda key: int(f.get(key, 0) or 0)
    if gt(f.get("cell_rise_mv"), CELL_RISE_MV):
        issues.append((2, 60, "cell", "Cell gap rose quickly", f"cell gap up {f['cell_rise_mv']:.0f} mV in 14 days (our screening rule)",
                       "our records show your battery's cell readings moving apart quickly. We would like to test it.",
                       "Battery/BMS test by a technician", None))
    elif gt(f.get("imbalance_mv"), IMBALANCE_MV):
        issues.append((3, 35, "cell", "Cell gap above our watch level", f"cell gap {f['imbalance_mv']:.0f} mV (our watch level {IMBALANCE_MV})",
                       "your battery's monitor shows its cells further apart than most we see. We would like to test it.",
                       "Battery/BMS check by a technician", None))
    if gt(f.get("soh_drop"), SOH_DROP_PTS):
        issues.append((3, 25, "capacity", "Reported battery health fell", f"battery-reported health down {f['soh_drop']:.1f} points over the data",
                       "your battery reports its health falling faster than most. A visit can look for the cause.",
                       "Inspect load and charging pattern", None))
    if f.get("chemistry") == "lead_acid" and (gt(f.get("cap_fade"), CAP_FADE) or (pd.notna(f.get("cap_ratio")) and f["cap_ratio"] <= CAP_LOW)):
        issues.append((3, 35, "capacity", "Battery delivers less charge than similar units",
                       f"delivers {f['cap_ratio']:.0%} of label amp-hours (similar units about 66-69%)",
                       "your battery appears to store less than similar ones we monitor.", "Capacity test", None))
    low_start = f.get("chemistry") == "lfp" and pd.notna(f.get("soc_before_90d")) and f["soc_before_90d"] <= LOW_START_SOC
    if n("empty_90d") >= RUN_FLAT_N:
        if low_start:
            issues.append((2, 50, "reserve", "Battery already low when cuts start",
                           f"{n('empty_90d')} separate run-outs, {WINDOW}; typical charge at cut start {f['soc_before_90d']:.0f}%",
                           "our records show little charge left when your power cuts begin. We may be able to hold more back.",
                           "Settings audit: backup reserve (confirm the setting exists)", 600))
        else:
            issues.append((2, 45, "empty", "Backup ran out before power returned", f"{n('empty_90d')} separate run-outs, {WINDOW}",
                           "our records show your backup running out during some power cuts.", "Load and battery check", None))
    if n("tripped_90d") >= RUN_FLAT_N:
        issues.append((2, 48, "trip", "Output switched off with charge left",
                       f"{n('tripped_90d')} separate switch-offs with charge left, {WINDOW}",
                       "our records show your inverter switching off in some cuts although the battery had charge.",
                       "Check what is connected to backup; electrician if circuits must move", None))
    if n("overload_90d") >= OVERLOAD_N:
        issues.append((3, 30, "overload", "Load above rating",
                       f"{n('overload_90d')} overload episodes, {WINDOW}; peak {f['peak_w']:.0f} W on a {f['rated_w']:.0f} W unit; "
                       f"most often around {f['overload_hour']:.0f}:00",
                       "our records show more running at once than your inverter is rated for.", "Load check", None))
    if gt(f.get("day_grid_share"), SETTING_SHARE):
        issues.append((3, 32, "setting", "Setting appears to prefer grid over solar",
                       f"{f['day_grid_share']:.0%} of midday use still drawn from the grid over the data year",
                       "our records suggest your panels are barely used, probably because of an inverter setting. "
                       "Any change should still keep battery back for power cuts.",
                       "Settings audit: solar first, with a backup reserve", 600))
    if gt(f.get("temp_p95"), HOT_C):
        issues.append((4, 10, "heat", "Battery ran warm", f"95th percentile {f['temp_p95']:.1f} C",
                       "your battery has been running warm.", "Check ventilation", None))
    if f["last_seen"] < str((DATA_END - pd.Timedelta(days=7)).date()) or f["coverage_pct"] < MIN_COVERAGE:
        issues.append((4, 8, "silent", "Reporting gaps", f"{f['coverage_pct']}% of expected readings; last seen {f['last_seen']}",
                       "we are missing some readings from your unit.", "Check the connection; do not diagnose from this", None))
    if not issues:
        return None
    issues.sort(key=lambda i: (i[0], -i[1]))
    level, weight, key, problem, _, say, action, cost = issues[0]
    return dict(device_id=f["device_id"], area=f["area"], priority=LEVEL[level],
                score=round((5 - level) * 100 + weight + 0.2 * sum(i[1] for i in issues[1:])),
                category=key, problem=problem, also="; ".join(i[3] for i in issues[1:]),
                evidence=" | ".join(i[4] for i in issues), say="Looking at readings up to April 2026, " + say, action=action,
                cost_inr=cost, questions=QUESTIONS[key],
                confidence="lower" if f["coverage_pct"] < MIN_COVERAGE else "normal",
                last_seen=f["last_seen"], data_coverage_pct=f["coverage_pct"])


def area_table(units, calls):
    """Two separate views: where service should look, and a sales hypothesis. Middle unit per area, never a blend."""
    g = units.groupby("area")
    a = pd.DataFrame({
        "units": g.size(),
        "off_sample_share": g.mains_off_share.median(),
        "valid_coverage_pct": g.valid_coverage_pct.median(),
        "cuts_per_month": g.cuts_per_month.median(),
        "cut_median_min": g.cut_median_h.median() * 60,
        "units_ran_flat": g.run_flat_year.apply(lambda s: int((s > 0).sum())),
        "outage_load_w": g.outage_load_w.median(),
        "home_ups": g.system_type.apply(lambda s: int((s == "home_ups").sum())),
        "solar_hybrid": g.system_type.apply(lambda s: int((s == "solar_hybrid").sum())),
        "grid_tie": g.system_type.apply(lambda s: int((s == "grid_tie_solar").sum())),
        "battery_age_years": g.battery_age_years.median(),
    })
    alerting = calls[calls.priority.isin(["P2 high", "P3 medium"])].groupby("area").size()
    a["units_with_alert"] = alerting.reindex(a.index, fill_value=0).astype(int)
    a["limited_sample"] = a.units < 5
    a["est_off_hours_month"] = (a.off_sample_share * 730).where(a.valid_coverage_pct >= MIN_COVERAGE)

    def segment(r):
        h = r.off_sample_share * 730
        if h >= 6:
            return "High sampled exposure", "Test a right-sized pure-sine inverter + tubular battery offer"
        if h >= 2:
            return "Moderate sampled exposure", "Test a 1,000-1,100 VA inverter offer with a service plan"
        return "Low sampled exposure", "Do not lead with big backup; test service and solar interest"
    a[["segment", "sell"]] = a.apply(lambda r: pd.Series(segment(r)), axis=1)
    return a.sort_values("off_sample_share", ascending=False).round(4)


def time_travel(cuts, daily, units):
    """Exploratory look back. Stand at a past date, apply the alert's shutdown rule to the 90 days before, and see who had
    a cut with output lost in the next 56 days (every date has the full 56 days of data).
    Comparison: the same number of units, picked by highest battery cycle count."""
    battery = set(units[units.chemistry != "none"].device_id)
    daily = daily.reset_index()
    out = []
    for as_of in pd.to_datetime(["2025-09-30", "2025-11-30", "2026-01-31", "2026-03-05"]):
        assert as_of + pd.Timedelta(days=56) <= DATA_END + pd.Timedelta(days=1)
        past = cuts[(cuts.start < as_of) & (cuts.start >= as_of - pd.Timedelta(days=90)) & cuts.flat & cuts.separate.astype(bool)]
        counts = past.groupby(["device_id", "kind"]).size()
        flagged = {d for (d, _), n in counts.items() if n >= RUN_FLAT_N and d in battery}
        later = cuts[(cuts.start >= as_of) & (cuts.start < as_of + pd.Timedelta(days=56)) & cuts.flat]
        truth = set(later.device_id) & battery
        cycles = daily[(daily.date <= as_of) & daily.device_id.isin(battery)].groupby("device_id").cycle_count.last()
        baseline = set(cycles.sort_values(ascending=False).head(len(flagged)).index)
        score = lambda s: dict(right=len(s & truth), precision=round(len(s & truth) / max(len(s), 1), 2),
                               recall=round(len(s & truth) / max(len(truth), 1), 2))
        out.append(dict(as_of=str(as_of.date()), flagged=len(flagged), had_trouble=len(truth), cohort=len(battery),
                        rule=score(flagged), baseline=score(baseline)))
    return out


def main():
    OUT.mkdir(exist_ok=True)
    devices = pd.read_csv(DATA / "devices.csv")
    facts, cuts, days, months, quality, faults = [], [], [], [], [], []
    for dev in devices.itertuples():
        df = load_unit(dev.device_id, dev.gateway_fw)
        quality.append(df.attrs["quality"])
        faults += fault_windows(df, dev.device_id)
        f, c, day, month = unit_facts(dev, df)
        installed = pd.to_datetime(f.get("battery_change_on") or dev.battery_install_date)
        f["battery_age_years"] = round((DATA_END - installed).days / 365, 2) if pd.notna(installed) else None
        days.append(day)
        months.append(month)
        facts.append(f)
        cuts.append(c)
        print(dev.device_id, end=" ", flush=True)
    units = pd.DataFrame(facts)
    units.to_csv(OUT / "unit_facts.csv", index=False)
    pd.concat([c for c in cuts if len(c)]).to_csv(OUT / "power_cuts.csv", index=False)
    pd.concat(days).to_csv(OUT / "daily.csv")
    json.dump(time_travel(pd.concat([c for c in cuts if len(c)]), pd.concat(days), units),
              open(OUT / "time_travel.json", "w"), indent=1)
    pd.concat(months).to_csv(OUT / "monthly.csv", index=False)
    pd.DataFrame(faults).to_csv(OUT / "fault_windows.csv", index=False)
    calls = pd.DataFrame([r for r in map(call_row, facts) if r]).sort_values("score", ascending=False)
    calls.to_csv(OUT / "call_list.csv", index=False)
    areas = area_table(units, calls)
    areas.to_csv(OUT / "area_ranking.csv")
    q = pd.DataFrame(quality)
    q.to_csv(OUT / "data_quality.csv", index=False)
    summary = {k: int(q[k].sum()) for k in ("raw_rows", "clean_rows", "invalid_timestamp_rows", "exact_copies_removed",
                                            "conflicting_rows_removed", "soc_out_of_range_blanked", "temperature_sentinel_blanked",
                                            "grid_voltage_dropouts_blanked", "other_out_of_range", "unknown_fault_codes", "fault_blank")}
    summary.update(removed=summary["raw_rows"] - summary["clean_rows"], fleet_data_end=str(DATA_END.date()),
                   coverage_method="readings received / 5-minute slots between each unit's first and last reading",
                   lowest_unit_coverage_pct=float(q.coverage_pct.min()))
    json.dump(summary, open(OUT / "data_quality.json", "w"), indent=1)

    print("\n", summary)
    print("\nALERTS", calls.priority.value_counts().to_dict())
    print(areas[["units", "units_with_alert", "off_sample_share", "valid_coverage_pct", "est_off_hours_month"]].to_string())
    print(units[units.battery_change_on.notna()][["device_id", "battery_change_on", "first_rise", "rise_lead_days"]].to_string(index=False))


if __name__ == "__main__":
    main()
