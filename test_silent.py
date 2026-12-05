"""Gate 1 (correctness) and gate 2 (advisor) tests. Needs python pipeline.py to have been run."""
import itertools
import math
from datetime import date

import pandas as pd
import pytest

import advisor as a
import money
import pipeline as p

ON = date(2026, 12, 5)
LT1 = dict(discom="BESCOM", tariff_code="LT-1")


def home(**kw):
    return dict(bill=3000, budget=500000, roof_m2=40, gruha_jyothi=False, need_backup=True, backup_hours=0,
                backup_w=300, peak_w=300, motor_w=0, day_share=0.5, current=None, on=ON, **LT1) | kw


CUTS = pd.DataFrame({"start": pd.to_datetime(["2025-05-01", "2025-05-03"]), "hours": [1.0, 1.0]})


def frame(times, load):
    return pd.DataFrame({"timestamp": pd.to_datetime(times), "load_power_w": load, "battery_soc_pct": 50.0,
                         "battery_temp_c": 30.0, "battery_soh_pct": None, "grid_voltage_v": 230.0, "grid_power_w": 0.0,
                         "pv_power_w": 0.0, "fault_code": "E00"})


# ----- data -----
def test_old_gateway_is_converted():
    df = p.load_unit("SV-0001", "1.4.2")
    assert df.timestamp.min() == pd.Timestamp("2025-05-01 00:00")
    assert df.timestamp.is_monotonic_increasing and df.timestamp.is_unique
    assert df.battery_temp_c.dropna().between(0, 70).all()
    assert df[df.battery_soc_pct.diff() > 0].battery_current_a.median() < 0


def test_conflicting_versions_are_all_dropped_and_exact_copies_kept_once():
    t = ["2025-05-01 00:00", "2025-05-01 00:05", "2025-05-01 00:05", "2025-05-01 00:10", "2025-05-01 00:10"]
    df = p.clean(frame(t, [1, 2, 3, 4, 4]), "X")
    assert list(df.load_power_w) == [1, 4]
    q = df.attrs["quality"]
    assert q["conflicting_rows_removed"] == 2 and q["exact_copies_removed"] == 1


def test_year_2000_rows_are_excluded_not_moved():
    df = p.load_unit("SV-0054", "2.3.1")
    assert df.timestamp.min() >= pd.Timestamp("2025-05-01")
    assert df.attrs["quality"]["invalid_timestamp_rows"] == 240


def test_reporting_gap_is_not_a_new_shutdown_or_a_power_cut():
    df = frame(["2025-05-01 00:00", "2025-05-01 05:00"], [100, 100])
    assert p.episodes(df, df.grid_voltage_v < 50) == []
    df["fault_code"] = "E03"
    windows = p.fault_windows(df, "X")
    assert len(windows) == 2 and windows[1]["continuity"] == "unknown" and not windows[1]["cleared_before"]


def test_each_unit_has_its_own_last_seen_date():
    assert a.units().last_seen.notna().all() and a.units().first_seen.notna().all()


# ----- energy -----
def test_no_second_depth_factor_and_series_adds_volts_only():
    assert a.catalogue_wh("BAT-TUB-100") == pytest.approx(0.96 * 1000 * a.EFF)
    assert a.catalogue_wh("BAT-TUB-100", 2) == pytest.approx(2 * 0.96 * 1000 * a.EFF)
    assert a.existing_wh(100, 24, 0.7) == pytest.approx(100 * 24 * 0.7 * 0.93 * a.EFF)


def test_share_never_uses_the_run_out_being_judged():
    df = p.load_unit("SV-0009", "2.3.1")
    share = p.prior_share(df, 100)
    k = share.last_valid_index() - 500
    changed = df.copy()
    changed.loc[k:, "battery_current_a"] = 999.0                       # tamper with everything from row k on
    assert p.prior_share(changed, 100)[k] == pytest.approx(share[k])


def test_validation_reports_chemistries_apart_with_unit_counts():
    r = a.validate_energy()
    assert set(r) == {"lead_acid", "lfp"} and r["lfp"]["exploratory"]
    for chem in r.values():
        assert chem["all"]["units"] < chem["all"]["windows"] and chem["left_out"] >= 0


def test_replay():
    assert a.replay(CUTS.assign(hours=[1.0, 5.0]), wh=200, load_w=100) == "oe"
    low = CUTS.assign(hours=[1.0, 5.0], soc_before=[100.0, 20.0], kind=[None, "tripped"])
    assert a.replay(low, 200, 100, held=0.0) == "oe"
    assert a.replay(low, 1000, 100, held=0.5) == "oo"
    assert a.replay(low, 1000, 100, count_trips=True) == "ot"


# ----- money -----
@pytest.mark.parametrize("discom, code, on", [("BESCOM", "LT-1", date(2027, 4, 1)), ("BESCOM", "LT-1", date(2027, 3, 15)),
                                              ("BESCOM", "LT-9", ON), ("OTHER", "LT-1", ON), (None, None, ON)])
def test_tariff_fails_closed(discom, code, on):
    entry, why = money.tariff(discom, code, on)
    assert entry is None and why


def test_no_tariff_means_no_saving_or_payback():
    table = a.advise(home(discom=None, tariff_code=None, units_kwh=400, need_backup=False), CUTS)[0]
    solar = table[table.kind == "solar"]
    assert len(solar) and solar["Saves per month (Rs)"].isna().all() and solar["Payback (months)"].isna().all()


def test_subsidy_never_deducted_and_fixed_charge_never_saved():
    table = a.advise(home(need_backup=False), CUTS)[0]
    grid = table[table.Option.str.contains("grid-tie")].iloc[0]
    kwp = float(grid.Option.split("solar ")[1].split(" kWp")[0])
    sku = "HELIOS-GT-3K" if kwp <= 3.6 else "HELIOS-GT-5K"
    assert grid["Pay today (Rs)"] == round(a.price(sku) + kwp * a.price("PV-KIT-1KW"))
    assert "not calculated" in grid.Note
    entry = money.tariff("BESCOM", "LT-1", ON)[0]
    assert a.solar_value(10, 100, home(), entry, 100, False) == pytest.approx(100 * 5.80)


# ----- advisor -----
def test_missing_specification_never_passes():
    table = a.advise(home(), CUTS)[0]
    hardware = table[table.kind.isin(a.HARDWARE)]
    assert len(hardware) and not (hardware.Status == a.MEETS).any()
    charging = [c["state"] for row in hardware.checks for c in row if c["check"] == "Charging profile"]
    assert charging and set(charging) == {"unknown"}


def test_no_lithium_on_a_home_ups():
    table = a.advise(*a.home_from_unit("SV-0009", **a.DEMO["SV-0009"]))[0]
    lfp = table[table.Option.str.contains("LFP") & table.Option.str.contains("UPS|Aria")]   # hybrids may use lithium
    assert len(lfp) and (lfp.Status == a.UNSUITABLE).all()


def test_backup_hours_and_motor_surge_are_checked():
    long = a.advise(home(backup_hours=30), CUTS)[0]
    assert (long[long.kind == "system"].Status == a.UNSUITABLE).all()
    motor = a.advise(home(peak_w=700, motor_w=500, backup_w=700), CUTS)[0]
    names = {c["check"] for row in motor.checks for c in row}
    assert "Motor start-up" in names


def test_no_second_solar():
    table = a.advise(home(has_solar=True), CUTS)[0]
    assert not table.Option.str.contains("kWp|Aria").any()


def test_open_alert_defers_hardware_until_diagnosis():
    args = a.DEMO["SV-0025"]
    held = a.advise(*a.home_from_unit("SV-0025", defer_hardware=True, **args))
    free = a.advise(*a.home_from_unit("SV-0025", defer_hardware=False, **args))
    assert held[1] is None or held[1].kind not in a.HARDWARE
    assert (held[0].Status == a.DEFERRED).any() and not (free[0].Status == a.DEFERRED).any()


def test_no_suitable_product_is_an_answer():
    _, verdict, reason = a.advise(home(budget=100), CUTS)
    assert verdict is None and "site visit" in reason


def test_working_system_is_not_replaced():
    assert a.advise(*a.home_from_unit("SV-0009", **a.DEMO["SV-0009"]))[1].Option == "Buy nothing new"


def test_rules_hold_across_thousands_of_inputs():
    u = a.units()
    for device in u.index[u.system_type != "grid_tie_solar"]:
        for budget, roof, need, code, defer in itertools.product((0, 60000, 10**6), (0, 40), (False, True), (None, "LT-1"), (False, True)):
            h, cuts = a.home_from_unit(device, 3000, budget, roof, False, need, "BESCOM", code, defer_hardware=defer)
            table, v, reason = a.advise(h, cuts)
            assert reason and table["Cuts fully covered"].between(0, 1).all()
            if u.pv_wp[device] > 0:
                assert not table.Option.str.contains("Aria|ubular").any(), device
            if v is not None:
                assert v.Status in (a.MEETS, a.CONFIRM) and not (defer and v.kind in a.HARDWARE)
                assert pd.isna(v["Pay today (Rs)"]) or v["Pay today (Rs)"] <= budget
                assert not need or v["Cuts fully covered"] >= a.TARGET_COVER or v.kind == "solar"


def test_fix_what_they_own_before_selling():
    table, verdict, reason = a.advise(*a.home_from_unit("SV-0025", defer_hardware=False, **a.DEMO["SV-0025"]))
    assert (table[table.kind == "system"].Status == a.CONFIRM).any()      # new equipment is possible...
    assert verdict.kind == "wiring" and "new-inverter options" in reason   # ...but the fix comes first


def test_solar_first_is_not_assumed_to_keep_the_battery_full():
    table, verdict, _ = a.advise(*a.home_from_unit("SV-0021", **a.DEMO["SV-0021"]))
    options = table.set_index("Option")
    kept = options.loc["Settings audit: solar first, keep 50% back for cuts"]
    bare = options.loc["Settings audit: solar first, no reserve"]
    assert bare["Cuts fully covered"] <= kept["Cuts fully covered"]
    assert bare["Cuts fully covered"] < options.loc["Buy nothing new"]["Cuts fully covered"]   # the risk is now visible
    assert verdict is not None and "no reserve" not in verdict.Option


def test_refusal_says_what_stops_the_nearest_option():
    _, verdict, reason = a.advise(home(budget=100), CUTS)
    assert verdict is None and "Nearest option" in reason and "Budget" in reason
