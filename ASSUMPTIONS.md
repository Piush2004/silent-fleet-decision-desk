# Assumptions and limits

Figures with source and formula: EVIDENCE.md. Tariffs and engineering values: config/assumptions.json.

## Data
- Historical: 1 May 2025 to 30 April 2026. "Screening window" means 1 February to 30 April 2026.
- Raw files are never changed. Left out of analysis: exact copies (one kept), every version of a conflicting timestamp, year-2000 rows.
- Blank fault code is "not reported", never "no fault". Codes 17 and 33 stay unmapped.
- Coverage is measured between each unit's own first and last reading, so a late start is not counted against it.
- No mains = voltage below 50 V with no grid power, in a 5-minute snapshot. Silence is never a cut.

## Screening rules (ours, not maker limits)
- P1: only a named person. P2: 3+ run-outs or switch-offs separated by observed mains, or cell gap up 15 mV in 14 days.
- P3: overload, settings, cell gap 45 mV+, reported health down 6+ points, low lead-acid capacity. P4: heat, reporting gaps.
- A battery change is inferred from a cycle-count reset. It is not confirmed.

## Look back and comparisons
- Past test: 3+ separate run-outs or switch-offs in the 90 days before a date; trouble = output lost in a cut in the next 56 days.
  Every date has the full 56 days. Exploratory: the same units recur.
- The fast cell-gap rise is exploratory only: 4 unconfirmed battery changes, threshold chosen after seeing them.
- A new or bigger lithium battery is assumed to be run down the same way as today unless a reserve is set.
- Pilot measures: alerts investigated = visit scheduled or diagnosis logged.

## Energy
- Existing unit: registry Ah x bank volts (series layout assumed) x measured share x (100 - 7)% x 85% efficiency.
- Share is amp-hours per 100 charge points against label Ah. No second depth-of-discharge factor.
- New battery: catalogue usable kWh x 85%. The lower fleet-observed figure is checked beside it.
- Replaying last year is a scenario for the coming year, not a forecast. Lithium starts each cut at the recorded charge.

- Changing a unit to solar-first makes the battery cycle daily. Each cut is then replayed from the charge other
  solar-first lithium hybrids had at that hour (their median), with and without a 50% reserve. Other homes' habits, not this one's.

## Money
- Avoided base energy charges only. No fixed charge, surcharge, FPPCA, tax or true-up. Not a bill forecast.
- KERC FY2026-27 figures were checked by the project reviewer; the build could not open the order.
- Export rate (KERC order of 25 August 2026) applies to domestic LT-1 only.
- No subsidy deducted. Installation extras not priced. Rs 600 is a settings audit only.
- Units from a bill (when not given) assume 3 kW sanctioned load.
- Solar 4.0 units per kWp a day, 10 m2 per kWp. Battery life 3.5 years lead-acid, 8 lithium. Motor start-up 3x running watts.

## Not established
Inverter charging profile and current limits, surge ratings, panel voltage range, parallel battery support, whether a
reserve setting exists, roof condition, grid approval, Hindi and Kannada wording.
