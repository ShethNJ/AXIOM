# Related work, and what is (and is not) ours

Every reference below was checked on 6 Dec 2026 against a source page (DOI/Crossref, publisher or proceedings
page, arXiv abstract page or ACL Anthology). **Caveat** marks a detail we could not confirm from a primary page.
We make **no novelty claim**. Where we say we did not find something, that refers to a quick search, not a
systematic literature review.

## 1. Temporal networks and controllability

- **Dechter, Meiri, Pearl (1991). Temporal constraint networks.** *Artificial Intelligence* 49(1–3):61–95.
  https://doi.org/10.1016/0004-3702(91)90006-6. Introduces temporal constraint satisfaction over time points,
  including the Simple Temporal Problem (STP/STN). *Caveat:* the standard result we rely on is that an STN is
  consistent iff its distance graph has no negative cycle, with shortest-path distances giving the tightest bounds.
  We know it from the paper and the later literature; the pages we checked tonight did not restate it.
  **Our use:** `cpath/engine/stn.py` is an STN over activity start and finish nodes. The infeasibility certificate
  is a negative cycle (Bellman–Ford).
- **Vidal (with Fargier) (1999). Handling contingency in temporal constraint networks: from consistency to
  controllabilities.** *J. Experimental & Theoretical AI* 11(1):23–45. https://doi.org/10.1080/095281399146607.
  Widely cited as the origin of STNUs (contingent, uncontrollable durations) and of strong, weak and dynamic
  controllability. *Caveat:* Crossref lists only T. Vidal as author, while later papers cite "Vidal and Fargier".
  The summary is from secondary sources.
- **Morris, Muscettola, Vidal (2001). Dynamic control of plans with temporal uncertainty.** IJCAI-01, pp. 494–501.
  https://www.ijcai.org/proceedings/2001/69. Shows that checking dynamic controllability of networks with
  uncontrollable durations is tractable (polynomial time) and how to execute networks that pass the check.
  **Our use:** none yet. Our deterministic engine treats durations as fixed. The planned risk module samples
  durations instead of reasoning about controllability.

## 2. Probabilistic and chance-constrained temporal scheduling

- **Tsamardinos (2002). A probabilistic approach to robust execution of temporal plans with uncertainty.** SETN
  2002, LNCS 2308, pp. 97–108. https://doi.org/10.1007/3-540-46014-4_10. Introduces the Probabilistic Simple
  Temporal Problem (PSTP), which replaces interval bounds on uncontrollable events with probabilities, and
  schedules to maximize the probability of correct execution.
- **Fang, Yu, Williams (2014). Chance-constrained probabilistic simple temporal problems.** AAAI-14, 28(1).
  https://doi.org/10.1609/aaai.v28i1.9048. Bounds the risk of failure while maximizing timing utility, by
  reformulating the problem as a parameterized STNU/STN. *Caveat:* MIT's repository lists it as IAAI-14, the DOI
  record as AAAI-14.
  **Our use (planned, V1):** "cheapest lever set with modelled P(on time) >= target" is a chance-constrained
  problem of this family. We solve it by sampling and enumeration, not by their reformulation.

## 3. Stochastic project scheduling

- **Malcolm, Roseboom, Clark, Fazar (1959). Application of a technique for research and development program
  evaluation.** *Operations Research* 7(5):646–669. https://doi.org/10.1287/opre.7.5.646. The original PERT paper.
- **Van Slyke (1963). Letter to the Editor — Monte Carlo methods and the PERT problem.** *Operations Research*
  11(5):839–860. https://doi.org/10.1287/opre.11.5.839. Monte Carlo simulation of PERT networks; introduces the
  criticality index (the probability that an activity lies on the critical path).
- **Möhring, Radermacher, Weiss (1984). Stochastic scheduling problems I — General strategies.** *Zeitschrift für
  Operations Research* 28:193–260. https://doi.org/10.1007/BF01919323. Policies (strategies) for stochastic
  scheduling, their monotonicity and stability, and when optimal strategies exist. Part II, "Set strategies",
  appeared in 1985 (29:65–104).
- **Herroelen, Leus (2005). Project scheduling under uncertainty: Survey and research potentials.** *EJOR*
  165(2):289–306. https://doi.org/10.1016/j.ejor.2004.04.002. A survey of reactive, robust and stochastic
  project scheduling.
  **Our use (planned, V1):** Monte Carlo over activity durations, with common random numbers across lever sets.
  This is the Van Slyke approach applied to lever selection. KICKOFF_v5 §0 explains why we do not filter levers by
  criticality index.

## 4. Partial-order schedules

- **Policella, Cesta, Oddi, Smith (2007). From precedence constraint posting to partial order schedules: a CSP
  approach to robust scheduling.** *AI Communications* 20(3):163–180.
  https://content.iospress.com/articles/ai-communications/aic403. Compares two ways of building partial-order
  schedules (POSs) by precedence-constraint posting. Converting a fixed-time, resource-feasible schedule into a POS
  afterwards proves an effective way to get robust schedules. *Caveat:* no DOI found.
- Related, by the same group: **Generating robust partial order schedules** (CP 2004, LNCS,
  https://doi.org/10.1007/978-3-540-30201-8_37) and **Solve-and-robustify** (*J. Scheduling* 12(3):299–314, 2009,
  https://doi.org/10.1007/s10951-008-0091-7).
  **Our use (planned):** KICKOFF_v5 §3 handles shared resources by fixing a resource-feasible order on one scenario
  and adding it as precedence arcs (a POS). It then reports reliability *of that sequencing policy*. Not built.

## 5. Value of information

- **Howard (1966). Information value theory.** *IEEE Trans. Systems Science and Cybernetics* 2(1):22–26.
  https://doi.org/10.1109/TSSC.1966.300074. Values information by treating its probabilistic and economic aspects
  together.
- **Raiffa, Schlaifer (1961). Applied Statistical Decision Theory.** Division of Research, Harvard Business School
  (later MIT Press 1968; Wiley Classics 2000, ISBN 978-0-471-38349-9). The standard source for the expected value of
  sample information (EVSI) and of perfect information (EVPI).
  **Our use (planned, V2):** a question's "net value" is EVSI minus its cost. It is extended with response delays,
  lever expiry and reservations (act / ask / wait), and approximated one latent at a time (LIMITATIONS.md).
- **Lee et al. (2026). Not all information is worth asking for: decision-informed information seeking with LLMs
  (DIVA).** arXiv 2610.32181. https://arxiv.org/abs/2610.32181. Names an "information trap": LLMs pay for checks
  that cannot change their decision. DIVA has the LLM build a small decision model, value each check by its
  decision improvement net of cost, and stop when no check is worth its cost. The authors report lower regret than
  LLM baselines across 4 domains and 20 LLMs. **Closest to our V2 idea.** They frame it for LLM information seeking
  in general; ours is construction procurement with lever deadlines and reservations. We have not compared against
  it.

## 6. Real options

- **Dixit, Pindyck (1994). Investment under Uncertainty.** Princeton University Press, ISBN 978-0-691-03410-2.
- **Trigeorgis (1996). Real Options: Managerial Flexibility and Strategy in Resource Allocation.** MIT Press,
  ISBN 978-0-262-20102-5. Applies option pricing to capital budgeting to value managerial flexibility.
  **Our use (planned, V2):** paying a reservation (for example a freight-slot hold) to keep a lever open until a
  question is answered is buying an option. We value it by the same expected-cost comparison, not by option-pricing
  formulas.

## 7. Sample average approximation

- **Kleywegt, Shapiro, Homem-de-Mello (2002). The sample average approximation method for stochastic discrete
  optimization.** *SIAM J. Optimization* 12(2):479–502. https://doi.org/10.1137/S1052623499363220.
  *Caveat:* we did not read the abstract; this is the standard SAA reference.
- **Luedtke, Ahmed (2008). A sample approximation approach for optimization with probabilistic constraints.**
  *SIAM J. Optimization* 19(2):674–699. https://doi.org/10.1137/070702928. Sample problems with an adjusted risk
  level give lower bounds, or solutions feasible with high probability, for chance-constrained problems.
- **Pagnoncelli, Ahmed, Shapiro (2009). Sample average approximation method for chance constrained programming:
  theory and applications.** *J. Optim. Theory Appl.* 142(2):399–416. https://doi.org/10.1007/s10957-009-9523-6.
  **Our use (planned, V1):** search on one shared sample set, then accept a candidate only if a one-sided lower
  bound on fresh validation samples clears the target (KICKOFF_v5 §4).

## 8. LLMs, natural language and scheduling

- **Ding, Yan, Yuan, Hu, Lin, Vlachos (2025). TCP: a benchmark for temporal constraint-based planning.** EMNLP 2025
  (main), pp. 22452–22475. https://aclanthology.org/2025.emnlp-main.1142/. Dialogues about collaborative projects
  with explicit and implicit temporal constraints; the model must produce a schedule satisfying all of them. The
  strongest LLMs struggle.
- **Zheng et al. (2024). NATURAL PLAN: benchmarking LLMs on natural language planning.** arXiv 2406.04520.
  https://arxiv.org/abs/2406.04520. Trip planning, meeting planning and calendar scheduling. On trip planning the
  authors report GPT-4 at 31.1% and Gemini 1.5 Pro at 34.8%.
- **Sharma, Sharma (2026). Improving natural-language combinatorial-optimization accuracy in resource-constrained
  language models via formal abstractions (SDDL).** arXiv 2608.18409. https://arxiv.org/abs/2608.18409.
  Translates natural-language scheduling problems into a solver-aligned representation; a deterministic compiler
  and an external solver do the modelling and search. **This is prior work on compiling language to a solver: we do
  not claim that idea.**
- **Sharma, Sharma (2026). SCHEDBench: a benchmark for evaluating LLM constraint faithfulness in natural-language
  combinatorial scheduling.** arXiv 2608.00991. https://arxiv.org/abs/2608.00991. 1,132 instances (job shop, RCPSP,
  nurse rostering, timetabling) with equivalent rewordings; models are not reliably invariant to rewording.
  *Caveat:* "Findings of EMNLP 2026" appears only in the arXiv comments field.
- **Jain, Wetter (2025). R-ConstraintBench: evaluating LLMs on NP-complete scheduling.** arXiv 2508.15204.
  https://arxiv.org/abs/2508.15204. Layered RCPSP difficulty plus a data center migration scenario. Feasibility
  collapses when downtime, time windows and disjunctive constraints interact. (KICKOFF_v5 dropped it as a benchmark
  because no public data was found.)
- **Cao, Yuan, Liu (2026). DynaSchedBench: calibrated dynamic scheduling benchmarks and observability paradox in
  LLM-based scheduling agents.** ICML 2026, PMLR 306:11669–11695. https://proceedings.mlr.press/v306/cao26z.html
  (arXiv 2605.27566). Dynamic flexible job-shop scheduling. Reports that most LLM agents do not consistently beat
  strong dispatching heuristics, and that giving agents full structural information can make their policies worse.

## 9. Selective verification

- **Wan et al. (2025). FaStfact: faster, stronger long-form factuality evaluations in LLMs.** arXiv 2510.12839
  (comments: Findings of EMNLP 2025). https://arxiv.org/abs/2510.12839. Uses a confidence-based pre-check to decide
  which extracted claims to verify.
- **Yang (2026). Calibrated selective fact-checking via evidence chain evaluation.** arXiv 2607.18240.
  https://arxiv.org/abs/2607.18240. A tool-using verifier that may answer "uncertain". *Caveat:* the page's
  submission date (15 Apr 2026) does not match the 2607 identifier.
  **Relation to our planned V4:** these select what to verify by confidence or evidence quality. Our design selects
  by decision impact. We did not find prior work that does exactly that in a quick search, which is not a
  systematic review.

## 10. What is established, what is our engineering, what we propose, what is unverified

| Category | Items |
| --- | --- |
| **Established (not ours)** | STNs and negative-cycle infeasibility (Dechter et al.); critical path and float (PERT/CPM); Monte Carlo over project networks (Van Slyke); chance-constrained temporal problems (Tsamardinos; Fang et al.); SAA and sample-based chance constraints (Kleywegt et al.; Luedtke & Ahmed; Pagnoncelli et al.); EVSI and value of information (Raiffa & Schlaifer; Howard); real options (Dixit & Pindyck; Trigeorgis); partial-order schedules (Policella et al.); compiling natural-language scheduling to a solver (SDDL); decision-aware information seeking for LLMs (DIVA) |
| **Our engineering (built, tested in this repo)** | Certificates that an independent checker re-derives from quoted source spans (negative cycle, feasible schedule, zero-impact lever); exact enumeration of lever subsets for the cheapest certified recovery; a typed job language with one independent checker per primitive, where a missing checker counts as a failure; `needs_human` hand-off instead of guessing; a resumable job runtime (event log, idempotent two-phase outbox, approvals bound to a plan hash, kill-after-every-step test); an MCP server generated from the analyzer registry |
| **Proposed contribution, built and evaluated on our synthetic benchmark** | Act / ask / reserve / wait with time-dependent lever prices, reservations and imperfect answers in construction procurement (V2): built (`cpath/engine/voi.py`) and evaluated on CIB C5 against an exact expectimax reference (results below) |
| **Proposed contribution, not built** | Choosing which extracted facts to verify by decision impact (V4, CIB C8); one value-of-information engine for both supplier uncertainty and document ambiguity |
| **Tested, with mixed results** (sources below) | *Certified recovery vs direct LLM answers:* **no detectable difference.** Three frontier models (GPT-6.2-Astra xhigh, Gemini 4 Neon xhigh, Claude Opus 5.5) tie the engine on held-out samples of CIB C1 and C3 (20/20 each, all systems at ceiling) and of Natural Plan calendar (engine 28/30; Claude Opus 5.5 28/30, Gemini 4 Neon 27/30, GPT-6.2-Astra 6/30 official and 28/30 after a post-hoc format fix). *Global optimisation vs greedy lever choice:* supported on C3 (−19.5 pp vs `ablation-greedy-levers`). *Time-sensitive questioning (H2):* supported against −VOI and the one-step ablation, **not** against the independent greedy-one-step baseline (CI includes 0). *Reservations (H3):* supported on the reservation-available slice. *Persistent execution (H5):* untestable as designed (the ablation equals v5). |
| **Unverified hypotheses (no results yet)** | That certified recovery beats model-plus-sandbox baselines; that a lightweight model with CriticalPath matches stronger direct models at lower cost (H6); that decision-aware verification beats confidence-based selection under a fixed verification budget (C8); that the demo's behaviour carries over to real project data |

Sources for the "tested" row: `results/cli_runs/summary.json` (model rows; protocol `results/cli_runs/PLAN.md`,
amendments 1–5) and `results/runs/_report/leaderboard.md` (CIB held-out). Sample sizes, intervals and caveats are in
README.md "Results" and BENCHMARKS.md. No other benchmark number is reported in this file. Any result must come from
a committed run with its commit hash, sample size and interval (KICKOFF_v5 §15).

**Unverified figure.** The Wood Mackenzie Q2 2025 lead-time survey figures quoted in DATA.md and PRIORS.md
(switchgear about 44 weeks, power transformers about 128 weeks) come from the KICKOFF brief. No source URL or
document is in this repository and they were not verified, so they are not cited here and were removed from the
deck.
