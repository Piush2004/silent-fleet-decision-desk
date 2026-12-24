# Silent Fleet | Telemetry Decision Desk

A Python/FastAPI hackathon prototype for prioritizing service follow-up from historical power-backup telemetry. It turns device readings into screening alerts, area-level pilot views and replay-based buying scenarios for a fictional operations team.

**Evidence and scope:** Historical data through 30 April 2026; not live monitoring or confirmed equipment diagnoses. See [EVIDENCE.md](EVIDENCE.md) for figures, sources and formulas, and [ASSUMPTIONS.md](ASSUMPTIONS.md) for limitations.

## Quick start

```powershell
pip install pandas pyarrow fastapi uvicorn httpx pytest
```

```powershell
python pipeline.py
```

```powershell
python server.py
```

Open http://127.0.0.1:8000. It runs on this computer only. To rehearse without writing to the real case log:

```powershell
python server.py --db outputs/test_visits.db
```

```powershell
python slides.py
```

```powershell
python -m pytest -q
```

| File | Does |
|---|---|
| pipeline.py | cleans 54 units; screening alerts, area view, data-quality report |
| advisor.py | replays each option; checks it; validates the energy model |
| money.py, config/assumptions.json | tariffs that switch off when unmatched or expired |
| server.py, web/ | backend and four screens |
| evidence.py, EVIDENCE.md | every headline figure with source and formula |
| slides.py | five-slide PDF |

## What is in this repository

Code, the device list, the price list and computed summaries. **The raw 5-minute telemetry is not included**, so
`pipeline.py` and the data tests need the original files placed in `silent_fleet_data/silent_fleet_data/telemetry/`.
`python server.py` runs from the included summaries.

On Vercel the app starts read-only (also with `SILENT_READONLY=1`): the case log cannot be written to.

Hackathon prototype. Suryavolt Power Systems, its staff and its customers are fictional. Historical data, not live advice.
