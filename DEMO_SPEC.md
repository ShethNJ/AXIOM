# Demo spec: Project Alpha (synthetic). Single source of truth for data, engine tests, UI and deck

**Synthetic data.** Project Alpha and every company, person, email and price in it are fictional. Label it
synthetic everywhere.

All numbers here are DESIGNED. `python -m cpath.demo --verify` must re-derive every one of them from
`demo/project_alpha/project.json` (schema_version 2) with the engine. On master 5b57b5c it prints
`DEMO-VERIFY PASS (115/115 passed)`. If the engine disagrees, either the engine or the data is wrong: report it in
STATUS.md. The numbers below were copied from `project.json`, `cpath/demo.py` (`EXPECTED`, `verify()`) and the
`--verify` output. None were typed from memory.

- Project: **Project Alpha**, data center, **Hall 2 energization**.
- Day 0 = **2026-12-07** (`today` = 0). Milestone **ENERGIZE-H2** (finish of activity `ENERGIZE-H2`) is required
  by **day 95 = 2027-03-12**.
- Contents of `project.json`: 16 documents, 67 facts, 28 activities, 27 precedences, 7 levers, 10 submittals,
  2 questions.
- Duration convention: calendar days. Precedence: finish-to-start, lag 0 unless stated. The table's durations are
  the **nominal** values used by `diagnose` and `recover`. Some activities also have outcome distributions
  (see "Uncertainty").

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
- Joint relaxation: the smallest uniform deadline relaxation that makes the network feasible is **7**. Verify line:
  "joint relaxation 7 == 7, re-verified (relaxing by 6 leaves a cycle of weight -1 (infeasible); the schedule
  meets every deadline + 7: minimum relaxation = 7)".
- The independent oracle in `gen/` (it does not import `cpath`) reproduces Δ* = 7 and the $13,000 cheapest
  recovery.

## Levers (7)

| Lever id | Name | Kind / target | Effect (days) | Cost | valid_until_day | Price schedule (from day: $) | Reservation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| L-UPS-AIR | Air-freight the UPS | shorten UPS-SHIP | 12 | $40,000 | 10 | — | — |
| L-SWGR-OT | Switchgear factory overtime | shorten SWGR-FAB | 5 | $18,000 | — | — | — |
| L-SWGR-AIR | Air-freight the switchgear | shorten SWGR-SHIP | 9 | $26,000 | 10 | — | — |
| L-SWGR-CREW | Second switchgear install crew | shorten SWGR-INST | 3 | $9,000 | — | — | — |
| L-SD-FAST | Expedited engineer review: shop drawings | shorten SUB-SWGR-SD-REV | 4 | $2,500 | — | — | — |
| L-CS-FAST | Expedited engineer review: coordination study | shorten SUB-SWGR-CS-REV | 3 | $1,500 | — | — | — |
| L-XFMR-EXPRESS | Express heavy haul for the transformer (Ridgeline Heavy Haul) | shorten XFMR-SHIP | 6 | $22,000 | **3** | day 0: $22,000; day 2: $25,000; day 4: $30,000 | **$2,000, hold 14 days** |

No lever has `excludes` or `prerequisites`; all are flagged `monotone`.

Expected single-lever gains at nominal durations: L-UPS-AIR **0 (ZERO-IMPACT)**, L-SWGR-OT 5, L-SWGR-AIR 9 (alone it
restores the date: finish 93), L-SWGR-CREW 3, L-SD-FAST **3** (not 4: the coordination study becomes binding),
L-CS-FAST **0** alone (it pays off in combination with L-SD-FAST), L-XFMR-EXPRESS **0 (ZERO-IMPACT at nominal)**,
because the transformer chain has +3 days of float. The demo summary prints "zero-impact levers ['L-UPS-AIR',
'L-XFMR-EXPRESS']". `--verify` asserts the six original levers' gains. The L-XFMR-EXPRESS gain is shown in the
summary, but there is no dedicated verify line for it.

Expected cheapest certified recovery: **{L-SD-FAST, L-CS-FAST, L-SWGR-CREW} = $13,000 → finish day 95**. It is
unique. Optimality certificate verify line: "optimality certificate: 128 subsets, 7 no costlier than $13,000 each
fail with a reason; re-verified (cheapest among the 128 subsets of these 7 levers on day 0: 7 subsets costing <=
$13,000 re-checked and each fails)".
`days_gained` = old earliest finish − new earliest finish (not capped). L-SWGR-AIR alone: new finish 93, so
days_gained = 9.

## Uncertainty (V1): duration outcomes and shared factors (industry-informed synthetic assumptions)

Each range is quoted from a vendor email (`duration_outcomes` facts). The probabilities and factor activation
rates are our assumptions (PRIORS.md). Activities not listed are deterministic.

| Activity | Nominal | Outcomes (days) | Probs | Factors | Source fact (doc) |
| --- | --- | --- | --- | --- | --- |
| SWGR-FAB | 56 | 56, 60 | 0.75, 0.25 | FX-NB-CONGESTION | F-RANGE-SWGR-FAB (D-SWGR-02) |
| SWGR-FAT | 5 | 5, 8 | 0.85, 0.15 | — | F-RANGE-SWGR-FAT (D-SWGR-02) |
| SWGR-SHIP | 14 | — (fixed) | — | FX-ROUTE-WINTER | — |
| XFMR-FAB | 60 | 60, 67 | 0.75, 0.25 | — | F-RANGE-XFMR-FAB (D-XFMR-02) |
| XFMR-SHIP | 12 | — (fixed) | — | FX-ROUTE-WINTER | — |
| UPS-FAB | 30 | 30, 35 | 0.70, 0.30 | — | F-RANGE-UPS-FAB (D-UPS-02) |
| UPS-SHIP | 20 | 14, 20, 30 | 0.25, 0.45, 0.30 | — | F-RANGE-UPS-SHIP (D-UPS-02) |

Factor facts, in the two-state form of INTERFACES.md:
`{"kind": "factor", "name", "p_active", "shift": {activity: days added when active}}`.

| Fact | name | p_active | shift | Quote (doc) |
| --- | --- | --- | --- | --- |
| F-FACTOR-NB-CONGESTION | FX-NB-CONGESTION | 0.2 | SWGR-FAB +4 | "If a priority order is pushed onto your line, fabrication takes about 4 days longer" (D-SWGR-02) |
| F-FACTOR-ROUTE-WINTER | FX-ROUTE-WINTER | 0.15 | SWGR-SHIP +3, XFMR-SHIP +3 | "every road load to your site, including your switchgear and transformer, arrives about 3 days late" (D-HAUL-01) |

## Decision facts

| Fact | value | Quote (doc) |
| --- | --- | --- |
| F-CONTRACT-LD | `{"kind": "delay_cost", "milestone": "ENERGIZE-H2", "usd_per_day": 20000}` | "the Contractor shall pay the Owner liquidated damages of $20,000 per calendar day of delay beyond the Hall 2 Required Da…" (D-CONTRACT-01) |
| F-OWNER-RELIABILITY | `{"kind": "reliability_target", "milestone": "ENERGIZE-H2", "minimum": 0.9}` | "the plan must have at least a 90% chance of energizing Hall 2 on time" (D-OWNER-02) |

## Questions (V2)

| Id | Latent | Cost | Delay | Owner | Reliability P(answer j \| true outcome i) | Source facts (D-QA-01 cost/delay quotes) |
| --- | --- | --- | --- | --- | --- | --- |
| Q-UPS-ETA | UPS-SHIP (14 / 20 / 30) | $150 | 2 days | UPS vendor logistics desk (Halden Power Systems) | [[0.85, 0.10, 0.05], [0.075, 0.85, 0.075], [0.05, 0.10, 0.85]] | F-Q-UPS-ETA: "Cost about $150 of staff time; reply expected within 2 calendar days" |
| Q-XFMR-WITNESS | XFMR-FAB (60 / 67) | $3,000 | 5 days | general contractor QA inspector (Oakridge Build Group) | [[0.99, 0.01], [0.01, 0.99]] | F-Q-XFMR-WITNESS: "Cost $3,000 for inspector time and travel; written report within 5 calendar days of the request"; offer F-XFMR-WITNESS-OFFER (D-XFMR-02) |

## Expected risk and ask results (modeled, under the synthetic distributions; copied from `--verify`)

Risk (`risk` analyzer, Monte Carlo n = 10,000 validation samples; exact values from the `gen/` oracle's enumeration):
- Deterministic plan {L-SWGR-CREW, L-SD-FAST, L-CS-FAST} ($13,000): modeled P(on time) **0.3202** (exact
  **0.32513**). "risk: deterministic plan P(on time) 0.3202 within 4 SE of the oracle's exact 0.32513 (n=10000)".
- Cheapest plan whose one-sided 95% lower bound clears the owner's 0.90 target: **{L-SWGR-AIR, L-SWGR-CREW,
  L-SD-FAST, L-XFMR-EXPRESS} = $59,500**, P **0.9488**, LCB **0.9439** (exact **0.94459**).
- Judge mode, target 0.91 (`chance.recompute(state, 0.91, [])`, same cached tensor, no data change): the $59,500
  plan is still accepted (LCB 0.9439 ≥ 0.91). The **$66,000** set {L-SWGR-OT, L-SWGR-AIR, L-XFMR-EXPRESS} is
  reported **"not accepted"**. Its *search-sample* estimate is 0.9125 ≥ 0.91. Its fresh *validation* estimate is
  0.9056, with LCB 0.8992 < 0.91 (at master 5b57b5c; earlier builds printed 0.9082 / 0.9019; oracle exact 0.90847).
  The verify line prints the search estimate (0.9125), the validation estimate (0.9056) and the LCB.
  `cpath.analyzers.risk.demo_properties` counts a candidate when max(search, validation) ≥ target and the
  validated LCB < target. Note: at 0.91 this not-accepted set is a costlier alternative to the accepted $59,500
  plan, not the cheapest candidate.

Ask (`ask` analyzer, joint belief, delay cost $20,000/day from F-CONTRACT-LD). Expected total cost of each option:

| Option | Value ($) |
| --- | --- |
| act now ({L-SWGR-AIR, L-SD-FAST, L-CS-FAST}) | 56,273.75 |
| do nothing | 194,000.00 |
| ask (Q-XFMR-WITNESS, no reservation) | 57,147.76 |
| **reserve+ask** (hold L-XFMR-EXPRESS for $2,000, ask Q-XFMR-WITNESS) | **48,620.09** (chosen) |

- Q-XFMR-WITNESS net value **7,653.66** (= 56,273.75 − 48,620.09). Answer day 5; L-XFMR-EXPRESS offer ends day 3.
- Q-UPS-ETA: don't chase, reason **no_flip**. Even in the worst case, UPS-SHIP keeps 15 days of float with the
  best lever set.

## Demo properties 1–12 and how `--verify` checks each

Properties 1–6 come from KICKOFF_v3 §5, written for a 3-hall project, and are adapted here to Alpha.
Properties 7–12 come from KICKOFF_v5 §9. Quoted text is the PASS line printed by
`python -m cpath.demo --verify`.

| # | Property | Status on Alpha | Verify line(s) |
| --- | --- | --- | --- |
| 1 | Day 0 is feasible with slack (v3) | **Not met, by design**: Alpha is already 7 days late at day 0 (single hall). No verify line. | — |
| 2 | A loud red herring: the UPS path has slack and does not bind | met | "float UPS-FAB 30 == +30", "float UPS-SHIP 30 == +30", "float UPS-INST 30 == +30" |
| 3 | The real blow: infeasible, Δ* > 0, binding chain through the review | met | "earliest finish 102 == 102", "Δ* 7 == 7", "certificate total -7 == -7", "certificate re-verified by independent checker (13-edge cycle, total -7 < 0)" |
| 4 | A zero-impact trap: UPS air freight gains 0 days | met | "lever L-UPS-AIR gains (0, True) == (0, True) ZERO-IMPACT" |
| 5 | A unique cheapest plan, and a dearer alternative exists | met | "cheapest plan ['L-CS-FAST', 'L-SD-FAST', 'L-SWGR-CREW'] == …", "cheapest plan cost 13000.0 == 13000", "optimality certificate: 128 subsets, …" |
| 6 | A late surprise: after approval, a new email changes the plan hash; the approval is invalidated | met | "scene days: approval for 9d39a9f83c invalidated (1) after the plan changed", "scene days: stale approval never executed (7 sends, all under a1efb92a8b)" (hashes at master 5b57b5c), "scene days: killed after every step 1..21, each restart: …, 7 messages, 0 duplicates" |
| 7 | A high-variance item whose question has net value 0 because slack absorbs it | met | "prop 7: Q-UPS-ETA is not worth chasing (reason 'no_flip' == 'no_flip')" |
| 8 | A low-variance item whose question has net value > 0 | met | "prop 8: Q-XFMR-WITNESS net value 7653.66 > 0" |
| 9 | The deterministic plan has P(on time) < 0.70, and the cheapest plan with LCB ≥ 0.90 is a different plan | met | "prop 9: deterministic plan ['L-SWGR-CREW', 'L-SD-FAST', 'L-CS-FAST'] has modeled P(on time) 0.3202 < 0.70; reliable plan is a different set ['L-SWGR-AIR', 'L-SWGR-CREW', 'L-SD-FAST', 'L-XFMR-EXPRESS']", "risk: reliable plan LCB 0.9439031851628081 >= target 0.9" |
| 10 | The answer arrives after the lever expires, and hold + ask beats acting now | met | "prop 10: decision 'reserve+ask' holds ['L-XFMR-EXPRESS'] (offer ends day [3] < answer day 5), saves 7653.66", "ask: chosen option value 48620.09 is the minimum of the compared options [56273.75, 194000.0, 57147.76, 48620.09]" |
| 11 | One ambiguous fact that flips the decision, and ≥ 10 that don't | **Partly met.** The `verify` analyzer now values facts by decision impact: 5 facts can change today's decision (largest EVPI F-RANGE-XFMR-FAB, $15,008.75), and the ambiguous "03/04" (D-BUSWAY-02, Hall 3 attic stock) has EVPI $0 and is skipped. The property as written (an *ambiguous-reading* fact that flips the decision) is still not in the data: the decision-critical facts are uncertain durations, not ambiguous readings. | "prop 11: the ambiguous '03/04' fact has EVPI $0.0 and is skipped", "prop 11: 5 facts can change today's decision; largest EVPI is F-RANGE-XFMR-FAB ($15008.75)", "prop 11: verifying the transformer test via Q-XFMR-WITNESS nets 7653.66 == ask panel 7653.66 (one loss model)" (master 5b57b5c) |
| 12 | A candidate whose point estimate is ≥ target but whose LCB is below it, shown "not accepted" | met via judge mode at 0.91 (no data change) | "prop 12 (judge mode, target 0.91): a candidate with point estimate >= 0.91 but LCB < 0.91 is reported 'not accepted': ['L-SWGR-OT', 'L-SWGR-AIR', 'L-XFMR-EXPRESS'] search estimate 0.9125, validation estimate 0.9056, LCB 0.8992" (master 5b57b5c) |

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

## Documents (16; each fact's quote must be an exact substring; the builder computes spans)

Listed from `demo/project_alpha/project.json` (sender organisation, sent day relative to day 0, subject). All fictional.

| Doc id | Kind | From (fictional) | Sent day | Subject |
| --- | --- | --- | --- | --- |
| D-OWNER-01 | email | Owner's Project Manager, Halcyon Digital Infrastructure | -21 | Project Alpha - Hall 2 energization date |
| D-EOR-01 | email | Engineer of Record, Fennwick Engineering | -2 | Project Alpha - review turnaround for open Hall 2 submittals |
| D-SWGR-01 | email | Project Manager, Northbridge Switchgear | -1 | Project Alpha 480 V switchgear - schedule and expedite options |
| D-XFMR-01 | email | Order Manager, Kestrel Transformers | -3 | Project Alpha - 2.5 MVA pad-mount transformer delivery |
| D-UPS-01 | email | Account Manager, Halden Power Systems | -1 | Project Alpha - UPS manufacturing slot and freight options |
| D-ELEC-01 | email | Project Manager, Marlow Electrical, electrical subcontractor | -2 | Project Alpha Hall 2 - installation durations and energization |
| D-SCHED-01 | schedule | Oakridge Build Group project controls | -7 | Project Alpha - Hall 2 baseline schedule extract (rev 3) |
| D-SUBLOG-01 | submittal_log | Oakridge Build Group document control | 0 | Project Alpha - Hall 2 submittal log |
| D-BUSWAY-02 | email | Inside Sales, Corvane Busway, Ohio, USA | -1 | RE: Project Alpha busway - attic stock |
| D-CONTRACT-01 | note | Oakridge Build Group contracts team | -60 | Project Alpha - prime contract extract (Article 8, Hall 2) |
| D-OWNER-02 | email | Owner's Project Manager, Halcyon Digital Infrastructure | -1 | RE: Project Alpha - Hall 2 recovery plan |
| D-SWGR-02 | email | Project Manager, Northbridge Switchgear | -1 | RE: Project Alpha 480 V switchgear - how firm are these dates? |
| D-XFMR-02 | email | Order Manager, Kestrel Transformers | -1 | RE: Project Alpha - 2.5 MVA transformer, core and coil test |
| D-UPS-02 | email | Account Manager, Halden Power Systems | -1 | RE: Project Alpha - UPS freight timing |
| D-HAUL-01 | email | Dispatch Manager, Ridgeline Heavy Haul, carrier for Kestrel Transformers | -1 | Project Alpha - express heavy haul for the 2.5 MVA transformer |
| D-QA-01 | note | Oakridge Build Group project controls | 0 | Project Alpha - Hall 2: options to firm up uncertain dates |

D-BUSWAY-02 carries the ambiguous "03/04" (attic stock for Hall 3, so it is non-critical for Hall 2 either way). D-CONTRACT-01, D-OWNER-02, D-SWGR-02, D-XFMR-02, D-UPS-02, D-HAUL-01 and D-QA-01 hold the quotes behind the delay cost, the reliability target, the duration ranges, the factors, L-XFMR-EXPRESS and the two questions.
