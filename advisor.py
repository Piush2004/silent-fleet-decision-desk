"""'So what should I buy?' Replays a unit's recorded power cuts under each option and checks each option honestly.

A check passes only when the needed specification is known. Missing = "unknown", never "pass".
"""
from functools import lru_cache
from math import ceil
from pathlib import Path

import pandas as pd

import money

ROOT = Path(__file__).parent
DATA = ROOT / "silent_fleet_data" / "silent_fleet_data"
OUT = ROOT / "outputs"
E = money.config()["engineering"]
EFF, EMPTY_SOC = E["inverter_efficiency"], E["empty_soc_pct"]
YIELD, M2_PER_KWP = E["solar_kwh_per_kwp_day"], E["roof_m2_per_kwp"]
LIFE = {"lead_acid": E["life_years_lead_acid"], "lfp": E["life_years_lfp"]}
FLEET_SHARE = {"lead_acid": E["fleet_share_lead_acid"], "lfp": E["fleet_share_lfp"]}
TARGET_COVER, MAX_PAYBACK = E["target_cover"], E["max_payback_months"]
HARDWARE = ("battery", "system", "solar")
MEETS, CONFIRM, UNSUITABLE, DEFERRED = "Meets requirements", "Installer must confirm", "Not suitable", "Deferred until diagnosis"

cat = pd.read_csv(DATA / "catalogue.csv").set_index("sku")
TUBULAR = {100: "BAT-TUB-100", 150: "BAT-TUB-150", 200: "BAT-TUB-200"}      # 12 V blocks, joined in series
LITHIUM = {12: [(100, "BAT-LFP-12-100")], 24: [(100, "BAT-LFP-24-100")],     # catalogue products only
           48: [(50, "BAT-LFP-48-50"), (100, "BAT-LFP-48-100")]}


def price(sku):
    return float(cat.price_inr[sku])


@lru_cache
def units():
    return pd.read_csv(OUT / "unit_facts.csv").set_index("device_id")


@lru_cache
def all_cuts():
    return pd.read_csv(OUT / "power_cuts.csv", parse_dates=["start"])


@lru_cache
def devices():
    return pd.read_csv(DATA / "devices.csv").set_index("device_id")


def cuts_for(device_id):
    c = all_cuts()
    return c[c.device_id == device_id].sort_values("start")


def typical_home(area):
    """The middle unit of an area by sampled mains-unavailable share: stands in for a walk-in customer."""
    u = units()
    u = u[u.area == area].sort_values("mains_off_share")
    return u.index[len(u) // 2]


@lru_cache
def solar_first_start_charge():
    """Charge that lithium hybrids already running solar-first typically had when a cut began, by hour of day."""
    u = units()
    peers = u[(u.chemistry == "lfp") & (u.day_grid_share <= 0.9)].index
    c = all_cuts()
    c = c[c.device_id.isin(peers) & c.soc_before.notna()]
    return c.groupby(c.start.dt.hour).soc_before.median().reindex(range(24)).fillna(c.soc_before.median())


# ---------- energy ----------
def existing_wh(ah, bank_volts, share):
    """Full to shutdown, delivered to the house. Bank Ah and bank volts (series adds volts, not Ah).
    `share` is measured against label amp-hours, so no separate depth-of-discharge factor."""
    return ah * bank_volts * share * (1 - EMPTY_SOC / 100) * EFF


def catalogue_wh(sku, count=1):
    """New battery: catalogue usable_kwh (already a usable figure) times assumed inverter efficiency."""
    return float(cat.usable_kwh[sku]) * count * 1000 * EFF


def start_share(soc):
    return 1.0 if pd.isna(soc) else min(max((soc - EMPTY_SOC) / (100 - EMPTY_SOC), 0.0), 1.0)


def replay(cuts, wh, load_w, held=None, count_trips=False):
    """Outcome of each past cut: 'o' stayed on, 'e' battery empty, 't' switched off with charge left.

    held=None: battery recharges from the previous cut. held=0..1: start at the charge actually recorded,
    never below that share. count_trips: keep the switch-offs this unit really had."""
    out, stored, last_end = [], wh, None
    load_w = max(load_w, 1.0)
    for c in cuts.itertuples():
        if held is not None:
            stored = wh * max(start_share(getattr(c, "soc_before", None)), held)
        elif last_end is not None:
            gap = max((c.start - last_end).total_seconds() / 3600, 0)
            stored = min(wh, stored + wh * gap / E["recharge_hours"])
        need = load_w * c.hours
        if wh <= 0:
            out.append("e")
        elif count_trips and getattr(c, "kind", None) == "tripped":
            out.append("t")
        else:
            out.append("o" if need <= stored else "e")
        stored = max(stored - need, 0)
        last_end = c.start + pd.Timedelta(hours=c.hours)
    return "".join(out)


# ---------- one option ----------
def check(name, state, detail):
    return {"check": name, "state": state, "detail": detail}


def charging(new=True):
    if new:
        return check("Charging profile", "unknown", "the catalogue lists no charging settings or current limits")
    return check("Charging profile", "pass", "already installed and running (registry and telemetry)")


def option(home, cuts, name, kind, pay, wh, rated_w, checks, saving=0.0, battery=None, note="", held="home",
           count_trips=False, low_wh=None):
    held = home.get("held") if held == "home" else held
    outcomes = replay(cuts, wh, home["backup_w"], held, count_trips)
    cover = outcomes.count("o") / len(outcomes) if outcomes else (1.0 if wh > 0 else 0.0)
    hours = wh / max(home["backup_w"], 1.0)
    checks = list(checks)

    if rated_w is not None:
        motor = home.get("motor_w", 0)
        need_w = home["peak_w"] + (E["motor_surge_factor"] - 1) * motor
        checks.append(check("Output", "pass" if home["peak_w"] <= rated_w else "fail",
                            f"{home['peak_w']:.0f} W running, rated {rated_w:.0f} W"))
        if motor:
            checks.append(check("Motor start-up", "pass" if need_w <= rated_w else "unknown",
                                f"about {need_w:.0f} W at start (assumed x{E['motor_surge_factor']}); no surge rating listed"))
    if home["need_backup"]:
        checks.append(check("Past cuts", "pass" if cover >= TARGET_COVER else "fail", f"covers {cover:.0%}, need {TARGET_COVER:.0%}"))
    wanted = home.get("backup_hours", 0)
    if wanted:
        low_hours = (wh if low_wh is None else low_wh) / max(home["backup_w"], 1.0)
        state = "fail" if hours < wanted else ("unknown" if low_hours < wanted else "pass")
        also = "" if low_wh is None else f"; {low_hours:.1f} h if it behaves like fleet batteries"
        checks.append(check("Backup hours", state, f"{hours:.1f} h calculated, {wanted:.1f} h asked{also}"))
    if pay is None:
        checks.append(check("Budget", "unknown", "price not in the catalogue"))
    else:
        checks.append(check("Budget", "pass" if pay <= home["budget"] else "fail", f"Rs {pay:,.0f} of Rs {home['budget']:,.0f}"))

    repl, life = 0.0, "-"
    if battery:
        chemistry, cost, age = battery
        years = LIFE[chemistry]
        first = max(years - age, 0.5) if age > 0 else years
        due = len([k for k in range(10) if first + k * years < 5])
        repl = None if due and cost is None else (cost or 0) * due
        life = f"{years - 1:.0f}-{years + 1:.0f} yr (assumed)"

    states = [c["state"] for c in checks]
    status = UNSUITABLE if "fail" in states else (CONFIRM if "unknown" in states else MEETS)
    if status != UNSUITABLE and kind in HARDWARE and home.get("defer_hardware"):
        status = DEFERRED
    why = "; ".join(f"{c['check']}: {c['detail']}" for c in checks if c["state"] == "fail")
    five = None if pay is None or repl is None else round(pay + repl - 60 * (saving or 0))
    return {"Option": name, "kind": kind, "Pay today (Rs)": None if pay is None else round(pay),
            "Saves per month (Rs)": None if saving is None else round(saving),
            "Payback (months)": ceil(pay / saving) if pay and saving and saving > 0 else None,
            "Cuts fully covered": cover, "Backup hours": round(hours, 1), "5-year net cost (Rs)": five,
            "Battery life": life, "Status": status, "Why not": why, "Note": note, "checks": checks, "Outcomes": outcomes}


# ---------- money ----------
def monthly_units(home, entry):
    """Customer's units if given, else a rough estimate from the bill (assumed 3 kW sanctioned load)."""
    if home.get("units_kwh"):
        return float(home["units_kwh"]), "customer-provided"
    if entry is None:
        return None, "not known"
    return max(home["bill"] - entry["fixed_inr_per_kw_month"] * 3, 0) / entry["energy_inr_per_kwh"], "estimated from bill"


def base_rate(home, entry, units_month):
    if home.get("gruha_jyothi") and (units_month or 0) <= 200:
        return 0.0
    return entry["energy_inr_per_kwh"]


def solar_value(kwp, units_month, home, entry, store_kwh_day, can_export):
    """Estimated avoided base energy charges a month, plus export where a sourced rate applies. None = not calculable."""
    if entry is None or units_month is None:
        return None
    gen = kwp * YIELD * 30.4
    self_use = min(gen, units_month * home["day_share"] + store_kwh_day * 30.4, units_month)
    export = max(gen - self_use, 0) if can_export else 0
    export_rate = money.export_rate(entry["tariff_code"], home.get("on")) or 0
    return self_use * base_rate(home, entry, units_month) + export * export_rate


def tubular_options(home, cuts, volts, inverter=None):
    """Tubular lead-acid on a home UPS, plus the lithium row that is rejected with its reason."""
    n = max(int(volts // 12), 1)
    new_system = inverter is not None
    rated = inverter.rated_w if new_system else home["current"]["rated_w"]
    for ah in (150, 200):
        sku = TUBULAR[ah]
        label = f"{n} x tubular {ah}Ah in series" if n > 1 else f"tubular {ah}Ah"
        title = f"{inverter.product_name} + {label}" if new_system else f"New battery only: {label}"
        checks = [check("Voltage", "pass", f"{n} x 12 V = {volts:.0f} V"),
                  check("Chemistry", "pass", "every home UPS in the fleet runs lead-acid (registry)"), charging()]
        if not new_system:
            checks.append(check("Bank layout", "unknown", "series layout assumed from the registry"))
        yield option(home, cuts, title, "system" if new_system else "battery",
                     price(sku) * n + (inverter.price_inr if new_system else 0), catalogue_wh(sku, n), rated, checks,
                     battery=("lead_acid", price(sku) * n, 0), count_trips=not new_system,
                     low_wh=existing_wh(ah, volts, FLEET_SHARE["lead_acid"]))
    if int(volts) in LITHIUM:
        ah, sku = LITHIUM[int(volts)][-1]
        who = inverter.product_name if new_system else "Present UPS"
        yield option(home, cuts, f"{who} + LFP {volts:.0f}V {ah}Ah", "system" if new_system else "battery",
                     price(sku) + (inverter.price_inr if new_system else 0), catalogue_wh(sku), None,
                     [check("Chemistry", "fail", "lithium support on a home UPS is not established, so we do not offer it")])


def advise(home, cuts):
    """home: bill, budget, roof_m2, discom, tariff_code, units_kwh, gruha_jyothi, need_backup, backup_hours,
    backup_w, peak_w, motor_w, day_share, current (dict or None), has_solar, defer_hardware, commercial."""
    home = dict(home)
    entry, _ = money.tariff(home.get("discom"), home.get("tariff_code"), home.get("on"))
    if entry is not None and entry["tariff_code"] != "LT-1":
        home["gruha_jyothi"] = False
    units_month, _ = monthly_units(home, entry)
    cur = home.get("current")
    has_solar = bool(cur and cur.get("pv_wp", 0) > 0) or bool(home.get("has_solar"))
    low_start = False
    if cur and cur["chemistry"] == "lfp" and "soc_before" in cuts and len(cuts):
        low_start = (cuts.soc_before <= 30).mean() >= 0.15
        home["held"] = 0.0
    opts = []

    if cur and cur["chemistry"] != "none":
        share = cur.get("capacity") or FLEET_SHARE[cur["chemistry"]]
        wh = existing_wh(cur["ah"], cur["volts"], share)
        if cur["chemistry"] == "lead_acid":
            size = min(TUBULAR, key=lambda x: abs(x - cur["ah"]))
            replacement = price(TUBULAR[size]) * max(int(cur["volts"] // 12), 1)
        else:
            replacement = next((price(s) for ah, s in LITHIUM.get(int(cur["volts"]), []) if ah == cur["ah"]), None)
        old = (cur["chemistry"], replacement, cur["age"])
        fitted = [charging(new=False)]
        tripped = cuts.kind.eq("tripped").mean() if "kind" in cuts and len(cuts) else 0.0
        opts.append(option(home, cuts, "Buy nothing new", "keep", 0, wh, cur["rated_w"], fitted, battery=old,
                           note="Keep what you have", count_trips=True))
        if home["peak_w"] > cur["rated_w"] or tripped > 0.05:
            opts.append(option(home | {"peak_w": min(home["peak_w"], cur["rated_w"])}, cuts,
                               "Move heavy appliances off backup", "wiring", None, wh, cur["rated_w"], fitted, battery=old,
                               note="Electrician's work. Assumes the switch-offs then stop"))
        if low_start:
            lost = None if entry is None else -(E["reserve_held"] - 0.2) * wh / 1000 * 30.4 * base_rate(home, entry, units_month)
            opts.append(option(home, cuts, f"Settings audit: keep {E['reserve_held']:.0%} back for cuts", "setting",
                               price("SVC-CONFIG"), wh, cur["rated_w"],
                               fitted + [check("Reserve setting", "unknown", "not visible in the data: confirm on the inverter")],
                               lost, old, "Gives up some solar saving", held=E["reserve_held"], count_trips=True))
        if cur.get("wrong_setting"):
            saving = None
            if entry is not None:
                missed = max(cur["pv_wp"] / 1000 * YIELD * 30.4 - cur["pv_kwh_month"], 0)
                saving = min(missed, cur["load_kwh_month"] * home["day_share"]) * base_rate(home, entry, units_month)
            # Solar-first spends the battery daily, so a cut no longer starts full: replay with peers' charge by hour.
            after = cuts.assign(soc_before=cuts.start.dt.hour.map(solar_first_start_charge())) if len(cuts) else cuts
            cause = check("Cause", "unknown", "setting inferred from behaviour: confirm on site")
            note = "Saving counts only daytime use from panels, and is a best case"
            opts.append(option(home, after, f"Settings audit: solar first, keep {E['reserve_held']:.0%} back for cuts", "setting",
                               price("SVC-CONFIG"), wh, cur["rated_w"],
                               fitted + [cause, check("Reserve setting", "unknown", "not visible in the data: confirm on the inverter")],
                               saving, old, note, held=E["reserve_held"], count_trips=True))
            opts.append(option(home, after, "Settings audit: solar first, no reserve", "setting", price("SVC-CONFIG"), wh,
                               cur["rated_w"], fitted + [cause], saving, old, note, held=0.0, count_trips=True))
        if cur["chemistry"] == "lfp":
            volts = int(cur["volts"])
            choices = [(ah, sku, 1) for ah, sku in LITHIUM.get(volts, []) if ah >= cur["ah"]]
            if volts in LITHIUM and cur["ah"] >= 100:
                ah, sku = LITHIUM[volts][-1]
                choices.append((ah, sku, 2))
            for ah, sku, count in choices:
                checks = [check("Voltage", "pass", f"{volts} V battery on a {volts} V inverter"),
                          check("Chemistry", "pass", "every hybrid in the fleet runs lithium (registry)"), charging()]
                if count > 1:
                    checks.append(check("Parallel batteries", "unknown", "support for two in parallel is not listed"))
                opts.append(option(home, cuts, f"New battery: {'2 x ' if count > 1 else ''}LFP {volts}V {ah}Ah", "battery",
                                   price(sku) * count, catalogue_wh(sku, count), cur["rated_w"], checks,
                                   battery=("lfp", price(sku) * count, 0), count_trips=True,
                                   low_wh=existing_wh(ah * count, volts, FLEET_SHARE["lfp"])))
        else:
            opts += list(tubular_options(home, cuts, cur["volts"]))
    else:
        opts.append(option(home, cuts, "Buy nothing new", "keep", 0, 0, None, [], note="No backup during cuts"))

    need_w = home["peak_w"] + (E["motor_surge_factor"] - 1) * home.get("motor_w", 0)
    if has_solar:           # never offer a plain UPS (it would strand panels) or a second solar system
        if cur and home["peak_w"] > cur["rated_w"]:
            bigger = cat[(cat.category == "solar_hybrid") & (cat.rated_w >= need_w) & (cat.max_pv_wp >= cur["pv_wp"])]
            for _, inv in bigger.sort_values("price_inr").head(1).iterrows():
                ah, sku = LITHIUM[int(inv.system_voltage_v)][-1]
                checks = [check("Panel limit", "pass", f"{cur['pv_wp']:.0f} Wp within {inv.max_pv_wp:.0f} Wp"),
                          check("Panel voltage range", "unknown", "not listed"),
                          check("Chemistry", "pass", "every hybrid in the fleet runs lithium"), charging()]
                opts.append(option(home, cuts, f"{inv.product_name} + LFP {inv.system_voltage_v:.0f}V {ah}Ah (keeps your panels)",
                                   "system", inv.price_inr + price(sku), catalogue_wh(sku), inv.rated_w, checks,
                                   battery=("lfp", price(sku), 0)))
    else:
        inverters = cat[(cat.category == "home_ups") & (cat.wave_type == "pure_sine") & (cat.rated_w >= need_w)]
        for _, inv in inverters.sort_values("price_inr").head(2).iterrows():
            opts += list(tubular_options(home, cuts, inv.system_voltage_v, inv))

        want = min((units_month or 0) / (YIELD * 30.4), home["roof_m2"] / M2_PER_KWP)
        roof = check("Roof", "unknown", f"{home['roof_m2']:.0f} m2 stated; shade and structure not surveyed")
        after = "Before any subsidy. After subsidy: not calculated"
        hybrids = cat[(cat.category == "solar_hybrid") & (cat.rated_w >= need_w)].sort_values("price_inr")
        if len(hybrids) and want >= 0.5:
            inv = hybrids.iloc[0]
            kwp = round(min(want, inv.max_pv_wp / 1000), 1)
            ah, sku = LITHIUM[int(inv.system_voltage_v)][-1]
            saving = solar_value(kwp, units_month, home, entry, catalogue_wh(sku) / 1000, False)
            opts.append(option(home, cuts, f"{inv.product_name} + LFP {inv.system_voltage_v:.0f}V {ah}Ah + {kwp} kWp", "solar",
                               inv.price_inr + price(sku) + kwp * price("PV-KIT-1KW"), catalogue_wh(sku), inv.rated_w,
                               [check("Panel limit", "pass", f"{kwp} kWp within {inv.max_pv_wp:.0f} Wp"), roof,
                                check("Panel voltage range", "unknown", "not listed"),
                                check("Chemistry", "pass", "every hybrid in the fleet runs lithium"), charging()],
                               saving, ("lfp", price(sku), 0), after))
        if want >= 1:
            sku = "HELIOS-GT-3K" if round(want, 1) <= 3.6 else "HELIOS-GT-5K"
            kwp = round(min(want, cat.max_pv_wp[sku] / 1000), 1)
            saving = solar_value(kwp, units_month, home, entry, 0, True)
            has_backup = bool(cur and cur["chemistry"] != "none")
            checks = [check("Panel limit", "pass", f"{kwp} kWp within {cat.max_pv_wp[sku]:.0f} Wp"), roof,
                      check("Grid connection approval", "unknown", "not established")]
            if has_backup:
                checks.append(check("Works beside present UPS", "unknown", "not listed: installer must check wiring"))
            g = option(home | {"need_backup": False, "backup_hours": 0}, cuts,
                       f"{'Keep backup + add ' if has_backup else ''}grid-tie solar {kwp} kWp", "solar",
                       price(sku) + kwp * price("PV-KIT-1KW"), 0, None, checks, saving,
                       note=after + ". Gives no backup by itself")
            keep = opts[0]
            if has_backup:
                g.update({k: keep[k] for k in ("Cuts fully covered", "Backup hours", "Battery life", "Outcomes")})
                if g["5-year net cost (Rs)"] is not None and keep["5-year net cost (Rs)"] is not None:
                    g["5-year net cost (Rs)"] += keep["5-year net cost (Rs)"]
                if keep["Status"] == UNSUITABLE:
                    g.update({"Status": UNSUITABLE, "Why not": keep["Why not"]})
            elif home["need_backup"]:
                g.update({"Status": UNSUITABLE, "Why not": "gives no backup"})
            opts.append(g)

    table = pd.DataFrame(opts)
    verdict = pick(table)
    reason = explain(verdict, home)
    if verdict is None:     # say what stops the nearest option
        near = table[table["Why not"].ne("") & table.checks.map(bool) & table.kind.ne("keep")]
        if len(near):
            best = near.assign(fails=near["Why not"].str.count(";")).sort_values(["fails", "Pay today (Rs)"]).iloc[0]
            reason += f" Nearest option, {best.Option}, fails on: {best['Why not']}."
    return table, verdict, reason


def pick(table):
    ok = table[table.Status.isin([MEETS, CONFIRM])]
    if ok.empty:
        return None
    ok = ok.assign(unpriced=ok["5-year net cost (Rs)"].isna())
    if ok.index[0] == 0:        # what they have already works (or nothing is needed): spend only if it pays back
        payback = pd.to_numeric(ok["Payback (months)"], errors="coerce")
        ok = ok[(ok.index == 0) | (payback <= MAX_PAYBACK)]
    elif (fixes := ok[ok.kind.isin(["setting", "wiring"])]).shape[0]:
        ok = fixes              # solve the problem with what they own before offering new equipment
    best = ok.sort_values(["unpriced", "5-year net cost (Rs)", "Pay today (Rs)"]).index[0]
    return table.loc[best]


def money_5y(x):
    if x is None or pd.isna(x):
        return "5-year cost not calculated"
    return f"5-year net cost Rs {x:,.0f}" if x >= 0 else f"Rs {-x:,.0f} ahead after 5 years (base charges only)"


def explain(v, home):
    held = " Any new hardware waits until the open alert is diagnosed." if home.get("defer_hardware") else ""
    if v is None:
        return ("No suitable product or step can be recommended from what we know. Book a site visit to check loads, "
                "wiring and the battery." + held)
    lead = "" if v.Status == MEETS else "Provisional, installer must confirm. "
    if v.kind == "keep" and not home.get("current"):
        return (f"{lead}Buy nothing: backup is optional here and no option pays back within {MAX_PAYBACK} months "
                "on the figures we can calculate." + held)
    pay = v["Pay today (Rs)"]
    cost = "price not in the catalogue" if pay is None or pd.isna(pay) else f"pay Rs {pay:,.0f} today"
    return (f"{lead}{v.Option}: {cost}, {money_5y(v['5-year net cost (Rs)'])}, covers "
            f"{v['Cuts fully covered']:.0%} of the cuts replayed."
            + (" If those appliances must stay on backup, compare the new-inverter options." if v.kind == "wiring" else "") + held)


def what_changes(home, cuts):
    """Re-run under changed inputs; report only the changes that flip the answer."""
    name = lambda v: v.Option if v is not None else "No recommendation: book a site visit"
    base = name(advise(home, cuts)[1])
    longer, shorter = cuts.assign(hours=cuts.hours * 2), cuts.assign(hours=cuts.hours * 0.5)
    tests = [("power cuts last twice as long", home, longer), ("power cuts last half as long", home, shorter),
             ("they run 50% more during cuts", home | {"backup_w": home["backup_w"] * 1.5, "peak_w": home["peak_w"] * 1.5}, cuts),
             ("the budget is halved", home | {"budget": home["budget"] / 2}, cuts),
             ("the budget is doubled", home | {"budget": home["budget"] * 2}, cuts),
             ("backup during cuts is optional", home | {"need_backup": False}, cuts) if home["need_backup"]
             else ("backup during cuts is a must", home | {"need_backup": True}, cuts)]
    if home.get("defer_hardware"):
        tests.append(("a diagnosis is recorded", home | {"defer_hardware": False}, cuts))
    out = []
    for label, h, c in tests:
        then = name(advise(h, c)[1])
        if then != base:
            out.append({"if": label, "then": then})
    return out


# ---------- checks against the record ----------
def validate_energy():
    """Energy model against recorded run-outs. Battery share comes only from EARLIER readings of that unit; the
    shutdown charge level comes only from OTHER units. A window is never used to calibrate itself."""
    c = all_cuts()
    c = c[(c.kind == "empty") & c.ac_wh.notna()].merge(units()[["chemistry", "ah", "volts"]], left_on="device_id", right_index=True)
    out = {}
    for chem, x in c.groupby("chemistry"):
        used = x[(x.window_coverage >= 0.9) & x.share_prior.notna() & x.soc_before.notna() & (x.ac_wh > 0)].copy()
        floor = used.device_id.map(lambda d: used[used.device_id != d].end_soc.median())
        used["predicted"] = used.ah * used.volts * used.share_prior * (used.soc_before - floor).clip(lower=0) / 100 * EFF
        err = (used.predicted - used.ac_wh) / used.ac_wh * 100

        def part(mask):
            if not mask.any():
                return None
            return dict(windows=int(mask.sum()), units=int(used[mask].device_id.nunique()),
                        median_abs_error_pct=float(err[mask].abs().median()),
                        p90_abs_error_pct=float(err[mask].abs().quantile(.9)),
                        mean_signed_error_pct=float(err[mask].mean()))

        dc = used.dropna(subset=["dc_wh"])
        poor = x.window_coverage < 0.9
        out[chem] = dict(found=len(x), found_units=int(x.device_id.nunique()), left_out=len(x) - len(used),
                         left_out_low_coverage=int(poor.sum()), left_out_no_earlier_data=len(x) - len(used) - int(poor.sum()),
                         all=part(used.predicted.notna()), started_full=part(used.soc_before >= 95),
                         median_ac_over_dc=float((dc.ac_wh / dc.dc_wh).median()) if len(dc) else None,
                         exploratory=bool(chem == "lfp" or used.device_id.nunique() < 10))
    return out


def check_replay():
    """Cut by cut, with only the earliest measured share: did we call 'battery empty' right?"""
    rows = []
    for d, f in units().iterrows():
        if f.chemistry == "none" or pd.isna(f.outage_load_w):
            continue
        cuts = cuts_for(d)
        known = cuts.share_prior.dropna()
        if len(known):       # only cuts after the share was first measurable
            cuts = cuts[cuts.start > cuts.start[known.index[0]]]
        if cuts.empty:
            continue
        share = known.iloc[0] if len(known) else FLEET_SHARE[f.chemistry]
        wh = existing_wh(f.ah, f.volts, share)
        said = pd.Series(list(replay(cuts, wh, f.outage_load_w, 0.0 if f.chemistry == "lfp" else None))).eq("e")
        was = cuts.kind.eq("empty").reset_index(drop=True)
        rows.append(dict(device_id=d, cuts=len(cuts), hit=int((said & was).sum()), miss=int((~said & was).sum()),
                         false_alarm=int((said & ~was).sum())))
    return pd.DataFrame(rows)


# ---------- inputs from a real unit ----------
def home_from_unit(device_id, bill, budget, roof_m2, gruha_jyothi=False, need_backup=True, discom=None, tariff_code=None,
                   units_kwh=None, backup_hours=0, defer_hardware=False):
    """Bill, tariff, budget and roof are not in the data: the salesperson asks."""
    f = units().loc[device_id]
    if f.system_type == "grid_tie_solar":
        raise ValueError("Grid-tie unit has no battery or load readings: treat this customer as a new walk-in.")
    d = devices().loc[device_id]
    share = f.cap_last if pd.notna(f.get("cap_last")) else (f.cap_ratio if pd.notna(f.get("cap_ratio")) else None)
    current = dict(chemistry=d.battery_chemistry, ah=d.battery_capacity_ah, volts=d.system_voltage_v, rated_w=d.rated_w,
                   age=f.battery_age_years if pd.notna(f.battery_age_years) else 0, capacity=share, pv_wp=d.pv_capacity_wp,
                   pv_kwh_month=f.get("pv_kwh_month", 0), load_kwh_month=f.get("load_kwh_month", 0),
                   wrong_setting=bool(f.get("day_grid_share", 0) > 0.9))
    home = dict(bill=bill, budget=budget, roof_m2=roof_m2, gruha_jyothi=gruha_jyothi, need_backup=need_backup,
                discom=discom, tariff_code=tariff_code, units_kwh=units_kwh, backup_hours=backup_hours, motor_w=0,
                backup_w=float(f.outage_load_w) if pd.notna(f.outage_load_w) else 300.0,
                peak_w=float(f.load_p99_w), day_share=float(f.day_load_share), current=current, defer_hardware=defer_hardware)
    return home, cuts_for(device_id)


# Real units outside commercial areas. Bill, tariff, budget and roof are DEMO customer inputs, not data.
_ASK = dict(budget=60000, roof_m2=0, discom="BESCOM", tariff_code="LT-1")
DEMO = {"SV-0054": dict(bill=3500, **_ASK), "SV-0025": dict(bill=2300, **_ASK),
        "SV-0009": dict(bill=2000, **(_ASK | dict(budget=150000, roof_m2=30))),     # roof: solar options appear
        "SV-0021": dict(bill=3200, **_ASK)}


def open_alerts():
    return set(pd.read_csv(OUT / "call_list.csv").query("priority in ['P2 high', 'P3 medium']").device_id)


if __name__ == "__main__":
    for device, asked in DEMO.items():
        table, v, reason = advise(*home_from_unit(device, defer_hardware=device in open_alerts(), **asked))
        print(f"\n=== {device}\n{reason}")
        print(table[["Option", "Pay today (Rs)", "Saves per month (Rs)", "Cuts fully covered", "Status"]].to_string(index=False))
    for chem, r in validate_energy().items():
        print("\n", chem, r)
    c = check_replay()
    print("\ncut replay: hit", c.hit.sum(), "miss", c.miss.sum(), "false", c.false_alarm.sum())
