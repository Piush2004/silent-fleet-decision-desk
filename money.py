"""Tariffs fail closed: no verified, current, matching entry means no rupee figure."""
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

CONFIG = Path(__file__).parent / "config" / "assumptions.json"


@lru_cache
def config():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def current(entry, on):
    if entry["status"] not in config()["usable_statuses"]:
        return f"{entry['id']} is not verified"
    if not date.fromisoformat(entry["effective_from"]) <= on <= date.fromisoformat(entry["effective_to"]):
        return f"{entry['id']} does not cover {on}"
    if on > date.fromisoformat(entry["review_by"]):
        return f"{entry['id']} is past its review date"
    return None


def tariff(discom, code, on=None):
    """(entry, None) when usable, else (None, reason)."""
    on = on or date.today()
    if not discom or not code:
        return None, "DISCOM and tariff code not given: copy them from the bill"
    for e in config()["tariffs"]:
        if e["tariff_code"] == code and discom in e["discoms"]:
            problem = current(e, on)
            return (None, problem) if problem else (e, None)
    return None, f"No sourced tariff for {discom} {code}"


def export_rate(code, on=None):
    on = on or date.today()
    for e in config()["export"]:
        if code in e["tariff_codes"] and not current(e, on):
            return e["inr_per_kwh"]
    return None


def inr(x):
    """Indian digit grouping: 104000 -> 1,04,000."""
    neg, s = x < 0, str(abs(int(round(x))))
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        tail, head = head[-2:] + "," + tail, head[:-2]
    return ("-" if neg else "") + (head + "," + tail if head else tail)
