# Demo spec: Project Alpha (synthetic). Single source of truth for data, engine tests, UI and deck

All numbers here are DESIGNED; `python -m cpath.demo --verify` must re-derive every one of them from
`demo/project_alpha/project.json` with the engine. If the engine disagrees, the engine or the data is wrong: report it in STATUS.md.

- Project: **Project Alpha**, data center, **Hall 2 energization**. All companies and people are fictional. Label it synthetic everywhere.
- Day 0 = **2026-12-07**. Milestone **ENERGIZE-H2** (finish of activity `ENERGIZE-H2`) required by **day 95 = 2027-03-12**.
- Duration convention: calendar days. Precedence: finish-to-start, lag 0 unless stated.

## Network

| Activity id | Name | Duration | Release (not before) | Predecessors |
| --- | --- | --- | --- | --- |
| SUB-SWGR-SD-REV | Engineer review: 480 V switchgear shop drawings | 10 | 0 | — |
| SUB-SWGR-CS-REV | Engineer review: breaker coordination study | 7 | 0 | — |
| SWGR-FAB | 480 V switchgear fabrication | 56 | — | SUB-SWGR-SD-REV, SUB-SWGR-CS-REV |
| SWGR-FAT | Switchgear factory acceptance test | 5 | — | SWGR-FAB |
| SWGR-SHIP | Ship switchgear to site | 14 | — | SWGR-FAT |
| SWGR-INST | Install and terminate switchgear | 10 | — | SWGR-SHIP |
| SUB-XFMR-REV | Engineer review: 2.5 MVA pad-mount transformer submittal | 7 | 0 | — |
| XFMR-FAB | Transformer fabrication | 60 | — | SUB-XFMR-REV |
| XFMR-SHIP | Ship transformer to site | 12 | — | XFMR-FAB |
| XFMR-INST | Set and terminate transformer | 6 | — | XFMR-SHIP |
| UPS-FAB | UPS manufacturing (submittal already approved) | 30 | 0 | — |
| UPS-SHIP | Ship UPS to site | 20 | — | UPS-FAB |
| UPS-INST | Install UPS | 8 | — | UPS-SHIP |
| SUB-BUSWAY-REV | Engineer review: busway | 5 | 0 | — |
| BUSWAY-FAB | Busway fabrication | 25 | — | SUB-BUSWAY-REV |
| BUSWAY-INST | Install busway | 6 | — | BUSWAY-FAB |
| SUB-TRAY-REV | Engineer review: cable tray | 5 | 0 | — |
| TRAY-INST | Install cable tray | 15 | — | SUB-TRAY-REV |
| SUB-LIGHT-REV | Engineer review: lighting fixtures | 5 | 0 | — |
| LIGHT-INST | Install lighting | 10 | — | SUB-LIGHT-REV |
| SUB-FA-REV | Engineer review: fire alarm | 5 | 0 | — |
| FA-INST | Install fire alarm | 12 | — | SUB-FA-REV |
| SUB-BMS-REV | Engineer review: BMS points list | 5 | 0 | — |
| BMS-INT | BMS integration | 10 | — | SUB-BMS-REV |
| SUB-GEN-REV | Engineer review: standby generator | 7 | 0 | — |
| GEN-FAB | Generator manufacturing | 40 | — | SUB-GEN-REV |
| GEN-INST | Set generator | 5 | — | GEN-FAB |
| ENERGIZE-H2 | Hall 2 energization and commissioning | 7 | — | SWGR-INST, XFMR-INST, UPS-INST, BUSWAY-INST, TRAY-INST, LIGHT-INST, FA-INST, BMS-INT, GEN-INST |

## Expected results (engine must reproduce)

- Earliest finish of ENERGIZE-H2 = **102** → **Δ* = 7 days late**. Binding chain: SUB-SWGR-SD-REV(10) → SWGR-FAB(56) → SWGR-FAT(5) → SWGR-SHIP(14) → SWGR-INST(10) → ENERGIZE-H2(7); infeasibility certificate total = 95 − 102 = **−7**.
- Total float (vs required day 95): SUB-SWGR-SD-REV **−7**, SUB-SWGR-CS-REV **−4**, SUB-XFMR-REV **+3**, UPS chain **+30**.

## Levers

| Lever id | Name | Kind / target | Effect | Cost | valid_until_day |
| --- | --- | --- | --- | --- | --- |
| L-UPS-AIR | Air-freight the UPS | shorten UPS-SHIP | 12 | $40,000 | 10 |
| L-SWGR-OT | Switchgear factory overtime | shorten SWGR-FAB | 5 | $18,000 | — |
| L-SWGR-AIR | Air-freight the switchgear | shorten SWGR-SHIP | 9 | $26,000 | 10 |
| L-SWGR-CREW | Second switchgear install crew | shorten SWGR-INST | 3 | $9,000 | — |
| L-SD-FAST | Expedited engineer review: shop drawings | shorten SUB-SWGR-SD-REV | 4 | $2,500 | — |
| L-CS-FAST | Expedited engineer review: coordination study | shorten SUB-SWGR-CS-REV | 3 | $1,500 | — |

Expected single-lever gains: L-UPS-AIR **0 (ZERO-IMPACT, the "$40k mistake")**, L-SWGR-OT 5, L-SWGR-AIR 9 (alone it restores the date: finish 93), L-SWGR-CREW 3, L-SD-FAST **3** (not 4: the coordination study becomes binding), L-CS-FAST **0** (zero-impact alone).
Expected cheapest certified recovery: **{L-SD-FAST, L-CS-FAST, L-SWGR-CREW} = $13,000 → finish day 95** (unique cheapest; check by enumerating all 64 subsets).
`days_gained` = old earliest finish − new earliest finish (not capped). L-SWGR-AIR alone: new finish 93 → days_gained 9.

## Submittals (10 records; 9 overdue, 7 more than a week late, 3 put the schedule at risk)

| Id | Title | Vendor (fictional) | Due day | Status | Gates | Days late at day 0 |
| --- | --- | --- | --- | --- | --- | --- |
| SUB-SWGR-SD | 480 V switchgear shop drawings | Northbridge Switchgear | −12 | open | SUB-SWGR-SD-REV | 12 |
| SUB-SWGR-CS | Breaker coordination study | Northbridge Switchgear | −9 | open | SUB-SWGR-CS-REV | 9 |
| SUB-XFMR | 2.5 MVA pad-mount transformer | Kestrel Transformers | −10 | open | SUB-XFMR-REV | 10 |
| SUB-UPS | UPS product data | Halden Power Systems | −30 | approved | UPS-FAB | 0 |
| SUB-BUSWAY | Busway | Corvane Busway | −15 | open | SUB-BUSWAY-REV | 15 |
| SUB-TRAY | Cable tray | Linfield Tray | −8 | open | SUB-TRAY-REV | 8 |
| SUB-LIGHT | Lighting fixtures | Brightmoor Lighting | −11 | open | SUB-LIGHT-REV | 11 |
| SUB-FA | Fire alarm | Sentra Life Safety | −20 | open | SUB-FA-REV | 20 |
| SUB-BMS | BMS points list | Axiom Controls | −4 | open | SUB-BMS-REV | 4 |
| SUB-GEN | Standby generator | Tarn Generators | −3 | open | SUB-GEN-REV | 3 |

- Kaya job 1.1 "Chase every submittal more than a week late" → chases exactly **7**: SD, CS, XFMR, BUSWAY, TRAY, LIGHT, FA (BMS 4 days and GEN 3 days are not > 7; UPS is approved).
- **At risk** rule: total float of the gated activity **≤ 5 days** → SD (−7), CS (−4), XFMR (+3) = **3 at risk**. The other 4 chased have float ≥ 20 → "cannot change the plan" (reason shows the float).

## Documents (each fact's quote must be an exact substring; builder computes spans)

D-OWNER-01 (owner: required date 12 March 2027), D-EOR-01 (engineer of record: review periods 10/7/7/5/7 days, expedited review offers), D-SWGR-01 (switchgear vendor: 8 weeks = 56 days fabrication after approved drawings AND coordination study, 5-day FAT, 14-day transit, overtime and air-freight offers with booking deadline 17 December 2026 = day 10), D-XFMR-01, D-UPS-01 (incl. air-freight offer $40,000 saving 12 days, booking by 17 December 2026), D-ELEC-01 (electrical subcontractor: install durations, second crew, energization 7 days), D-SCHED-01 (baseline durations for busway/tray/lighting/fire alarm/BMS/generator), D-SUBLOG-01 (submittal log with due dates and status). Optional for Phase B: D-BUSWAY-02 with an ambiguous "ships 03/04" (non-critical either way).
