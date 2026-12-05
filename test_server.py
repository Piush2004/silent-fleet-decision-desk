"""Gate 3 (service desk), gate 4 (areas, evidence) and API tests. Uses a temporary visit log."""
import itertools

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import advisor as a
import evidence
import pipeline as p
import server

ASK = dict(mode="existing", device_id="SV-0025", bill=2300, budget=60000, roof_m2=0, discom="BESCOM", tariff_code="LT-1")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DB", tmp_path / "visits.db")      # never the real log
    return TestClient(server.app)


def log(client, action, author="Asha", note="seen on site", device="SV-0025"):
    return client.post(f"/api/units/{device}/log", json={"action": action, "author": author, "note": note})


def test_pages_return_valid_json(client):
    for path in ("/api/meta", "/api/calls", "/api/areas", "/api/options", "/api/proof", "/", "/app.js", "/style.css"):
        assert client.get(path).status_code == 200, path
    for device in a.units().index:
        r = client.get(f"/api/units/{device}")
        assert r.status_code == 200 and "NaN" not in r.text, device


def test_telemetry_never_sets_p1_and_wording_is_historical(client):
    calls = client.get("/api/calls").json()["calls"]
    assert calls and not any(c["priority"].startswith("P1") for c in calls)
    text = " ".join(c["say"] + c["problem"] + c["evidence"] for c in calls).lower()
    assert "currently" not in text and "right now" not in text and "this week" not in text
    assert all(c["case"]["state"] == "screening alert" and c["last_seen"] for c in calls)


def test_p1_needs_a_named_person_and_a_note(client):
    assert log(client, "escalate_p1", author="  ").status_code == 422
    assert log(client, "escalate_p1", note="").status_code == 422
    assert log(client, "escalate_p1", note="burning smell reported").status_code == 201
    assert client.get("/api/calls").json()["calls"][0]["priority"] == "P1 immediate"


def test_workflow_order_and_disagreement_is_kept(client):
    assert log(client, "resolved").status_code == 409
    assert log(client, "replacement_considered").status_code == 409
    assert log(client, "disagree", note="load is fine").status_code == 201
    assert client.get("/api/units/SV-0025").json()["case"]["state"] == "screening alert"
    assert log(client, "contacted", note="").status_code == 201
    assert client.get("/api/proof").json()["cases"]["confirmed"] == 0           # contact is not confirmation
    assert log(client, "diagnosis_fault_found").status_code == 201
    assert log(client, "repair_recommended", note="").status_code == 201
    assert log(client, "resolved").status_code == 201
    entry = client.get("/api/units/SV-0025").json()["history"][0]
    assert entry["author"] == "Asha" and entry["note"] == "load is fine" and entry["at"]
    assert client.get("/api/proof").json()["cases"]["confirmed"] == 1


def test_hardware_waits_for_diagnosis(client):
    before = client.post("/api/advise", json=ASK).json()
    assert before["deferred"] and any(o["Status"] == a.DEFERRED for o in before["options"])
    log(client, "contacted", note="")
    log(client, "visit_scheduled", note="")
    assert client.post("/api/advise", json=ASK).json()["deferred"]             # a visit date is not a diagnosis
    log(client, "diagnosis_fault_found")
    assert not client.post("/api/advise", json=ASK).json()["deferred"]


def test_every_answer_shows_what_it_rests_on(client):
    basis = client.post("/api/advise", json=ASK).json()["basis"]
    assert list(basis) == ["Observed", "Customer told us", "Assumed", "Calculated", "Not established", "A person must verify"]
    assert all(basis.values())


@pytest.mark.parametrize("change, status", [
    (dict(device_id="SV-9999"), 404), (dict(device_id=None), 404), (dict(device_id="SV-0003"), 422),
    (dict(bill=-1), 422), (dict(budget="lots"), 422), (dict(backup_hours=999), 422), (dict(mode="other"), 422),
    (dict(mode="walkin", area="Mars"), 422), (dict(mode="walkin", area="Whitefield", appliances=["Rocket"]), 422),
    (dict(mode="walkin", area="Whitefield", appliances=[]), 422),
])
def test_bad_input_is_refused_not_crashed(client, change, status):
    assert client.post("/api/advise", json={**ASK, **change}).status_code == status


def test_walkin_in_every_area(client):
    for area, extra, code in itertools.product(a.units().area.unique(), (0, 20000), (None, "LT-3(a)")):
        r = client.post("/api/advise", json=dict(mode="walkin", area=area, bill=3000, budget=200000, roof_m2=30, discom="BESCOM",
                                                 tariff_code=code, appliances=["Wi-Fi router", "Fridge"], extra_watts=extra))
        assert r.status_code == 200, (area, r.text)
        if extra:
            assert r.json()["verdict"] is None
        if code is None:
            assert all(o["Payback (months)"] is None for o in r.json()["options"])


def test_visit_log_text_is_stored_verbatim_and_limited(client):
    assert log(client, "disagree", note="<b>x</b>").status_code == 201
    assert client.get("/api/units/SV-0025").json()["history"][0]["note"] == "<b>x</b>"
    assert log(client, "disagree", note="x" * 501).status_code == 422
    assert log(client, "exploded").status_code == 422
    assert log(client, "contacted", device="NOPE").status_code == 404


def test_poor_data_lowers_confidence_not_priority():
    base = dict(device_id="X", area="A", chemistry="lfp", coverage_pct=99.0, last_seen="2026-04-30")
    poor = base | {"coverage_pct": 40.0}
    assert p.call_row(base) is None
    row = p.call_row(poor)
    assert row["priority"].startswith("P4") and row["confidence"] == "lower"


def test_low_coverage_gives_no_monthly_estimate():
    units = a.units().reset_index().assign(valid_coverage_pct=50.0)
    calls = pd.read_csv(a.OUT / "call_list.csv")
    assert p.area_table(units, calls).est_off_hours_month.isna().all()


def test_evidence_matches_the_engine():
    for device, asked in a.DEMO.items():
        table, verdict, _ = a.advise(*a.home_from_unit(device, defer_hardware=device in a.open_alerts(), **asked))
        assert evidence.value(f"demo.{device}.answer") == (None if verdict is None else verdict.Option)
        assert evidence.value(f"demo.{device}.today_pct") == round(100 * table["Cuts fully covered"].iloc[0])
    ids = [r["id"] for r in evidence.records()]
    assert len(ids) == len(set(ids))
    assert evidence.value("alerts.P2") == int((pd.read_csv(a.OUT / "call_list.csv").priority == "P2 high").sum())


def test_cleaned_data_matches_platform_file():
    other = pd.read_parquet(p.DATA / "telemetry" / "all_devices.parquet", columns=["device_id", "timestamp", "load_power_w"],
                            filters=[("device_id", "==", "SV-0009")])
    other["timestamp"] = pd.to_datetime(other.timestamp)
    ours = p.load_unit("SV-0009", "2.3.1")
    both = ours.merge(other.drop_duplicates("timestamp"), on="timestamp", suffixes=("", "_platform"))
    assert len(both) == len(ours)
    assert (both.load_power_w.fillna(-1) == both.load_power_w_platform.astype("float").fillna(-1)).all()


def test_every_unit_is_clean():
    for d in a.devices().itertuples():
        df = p.load_unit(d.Index, d.gateway_fw)
        assert df.timestamp.is_monotonic_increasing and df.timestamp.is_unique, d.Index
        assert df.timestamp.min() >= pd.Timestamp("2025-05-01") and df.timestamp.max() < pd.Timestamp("2026-05-01"), d.Index
        assert not (df.battery_soc_pct > 100).any() and not (df.battery_temp_c < -30).any(), d.Index


def test_slides_show_the_same_figures_as_the_evidence():
    html = (a.OUT / "slides.html").read_text(encoding="utf-8")
    import slides
    for device in a.DEMO:
        answer = evidence.value(f"demo.{device}.answer")
        assert answer in html or slides.plain_name(answer).split(" <")[0] in html or device == "SV-0021", device
    for device in evidence.PANELS:
        assert f"replay {evidence.value(f'demo.{device}.today_pct')}%" in html
        for row in evidence.panel(device):
            assert row["payback"] in html and row["pay"] in html and row["verdict"] in html, (device, row)
    for key in ("energy.lead_acid.median_abs_error_pct", "energy.lfp.median_abs_error_pct", "past.baseline_max_pct"):
        assert f"{evidence.value(key)}%" in html, key
    assert f"{evidence.value('alerts.P2')} &quot;call first&quot;" in html or f'{evidence.value("alerts.P2")} "call first"' in html
    assert f"of {len(pd.read_csv(a.OUT / 'call_list.csv'))} alerts" in html and "false alarm" not in html.lower()
    assert html.count("<section") == 5
    assert "vercel.app" in html and "github.com" in html and "3,750 VA" in html and "1,04,000" in html


def test_every_option_shows_payback_or_says_why_not():
    for device in evidence.PANELS:
        rows = evidence.panel(device)
        assert len(rows) >= 4 and sum(r["verdict"].startswith("OUR PICK") for r in rows) == 1
        assert all(r["payback"].endswith(("month", "months")) or r["payback"] in ("Nothing to pay", "Price not in list", "Not known yet", "Does not pay back")
                   for r in rows), rows


def test_investigated_includes_visits_without_a_diagnosis_yet(client):
    log(client, "visit_scheduled", note="")
    cases = client.get("/api/proof").json()["cases"]
    assert cases["investigated"] == 1 and cases["confirmed"] == 0


def test_call_screen_gets_the_same_case_counts_as_the_proof_screen(client):
    assert client.get("/api/calls").json()["cases"]["confirmed"] == 0
    log(client, "diagnosis_fault_found")
    calls, proof = client.get("/api/calls").json()["cases"], client.get("/api/proof").json()["cases"]
    assert calls == proof and calls["confirmed"] == 1 and calls["investigated"] == 1


def test_online_copy_cannot_be_written_to(client, monkeypatch):
    monkeypatch.setattr(server, "READONLY", True)
    assert log(client, "escalate_p1", note="x").status_code == 403
    assert client.get("/api/units/SV-0025").json()["history"] == []
    meta = client.get("/api/meta").json()
    assert meta["readonly"] and "fictional" in meta["banner"]
