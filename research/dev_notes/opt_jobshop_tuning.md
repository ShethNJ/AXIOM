# wOPT-A dev notes: tabu-search restart settings (cpath/engine/opt/heuristics.py `tabu_search`)

These are development records, not results. Gaps were computed against `bks` only after solving, as a tuning
signal. Each figure is a single run per item: tabu search alone, starting from the best Giffler-Thompson rule,
with 5 s per item. All runs used the process-level EcoQoS opt-out (see the wOPT-A handoff).

## 1. Earlier comparison (EXPOSED: includes v2 held-out ids)

The items were chosen as "v1 JSPLib outside the 40-item eval subset", before the v2 split existed. Items:
287 ft10, 286 la40, 200 ta48, 394 ta63, 69 dmu59, 2 la36, 712 dmu39, 576 ta70. Of these, 2, 69, 200, 576
and 712 are v2 held-out. Mean gap, 5 s, seed 0:

| setting | mean gap |
|---|---|
| kick 2-6 from best, stall max(500, 4n) (initial) | 0.0631 |
| kick 2-6 from current, stall max(500, 4n) | 0.0548 |
| kick 4-12 from best, stall max(500, 4n) | 0.0517 |
| kick 2-6 from best, stall 2000 | 0.0522 |
| kick 4-12 from best, stall 2000 | 0.0564 |
| kick 4-12 from best, stall 1000 | 0.0570 |

Choice made then: kick 4-12 from best, stall max(1000, 2n).

Also seen on exposed items: a 10 s tabu-only run (287, 394, 286, 200, 69) and one 10 s hybrid `cpsat-jobshop` run
on 12 items (606, 70, 659, 775, 295, 386, 328, 799, 378, 729, 423, 899). Of those, 70, 295, 378, 386, 606 and
200, 69 are held-out. No parameter was chosen from these runs.

## 2. Re-pick on v2 DEV-split JSPLib items only

Items, a seeded pick by size from `splits_v2.json` "dev" (each asserted to be dev and not held-out): 358 ta12,
286 la40, 1093 ta08, 262 abz6, 17 ta35, 483 ta28, 521 dmu60, 1062 dmu20, 960 dmu34, 959 dmu37, 363 ta25,
339 swv20, 659 ta65. Mean gap, 5 s:

| setting | seed 0 | seed 1 |
|---|---|---|
| kick 2-6 from best, stall max(500, 4n) (initial) | 0.0451 | |
| kick 2-6 from best, stall max(1000, 2n) | 0.0502 | |
| kick 4-12 from best, stall max(1000, 2n) (earlier choice) | 0.0483 | 0.0391 |
| kick 4-12 from best, stall 2000 | 0.0485 | |
| **kick 4-12 from current, stall max(1000, 2n)** | **0.0423** | **0.0378** |

Seed-to-seed noise is about 0.009, which is larger than most of the differences above.

Dev-only choice: kick 4-12 from the current sequence, with stall max(1000, 2n). It was best under both seeds.
Compared with the earlier choice, only one setting changed: the kick now starts from the current sequence
instead of the best one. The kick size and the stall limit match the earlier choice. In the exposed comparison,
kicking from the current sequence also beat kicking from the best one at the same kick size and stall limit
(0.0548 vs 0.0631). Tenure was not tuned. It stays at the literature-style default U[10 + jobs/machines, 1.5x].
