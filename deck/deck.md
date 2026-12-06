---
marp: true
theme: default
paginate: true
size: 16:9
footer: "CriticalPath · Project Alpha is synthetic sample data · all companies and people are fictional"
---

# CriticalPath

### Decides what to learn, what to spend and when to act, and proves why.

> Most tools tell you what's late. CriticalPath tells you **which late items matter**, which question is worth asking, and **which fix is worth paying for**, and it proves each answer.

A proposed enhancement to Amber: an agent Amber can call over MCP, built for Kaya's construction procurement jobs

---

# The problem: everything is late, few things matter

- Electrical equipment lead times are long, often many months for switchgear and transformers **[source needed]**.
- So at any moment a data-center job has **dozens of late submittals and deliveries**, and a pile of expedite offers with prices and booking deadlines.
- The hard question is not *"what is late?"* but:
  - which late items actually move the **energization date**,
  - which offer **buys days** and which buys nothing,
  - and how to show that to the owner, the engineer and the vendor **with evidence**.
- Spending on the wrong item is real money for **zero days**.

---

# The $40k trap: a plausible spend with zero impact

**Project Alpha, Hall 2 energization** (synthetic). Owner requires **12 March 2027**. The network says the earliest finish is **7 days late** (Δ* = 7).

Six offers are on the table. Air-freighting the UPS looks like a sensible way to buy time. **CriticalPath proves it buys nothing, and the recorded model answer agreed:** Claude Opus 5.5, asked 3 times in fresh sessions, chose the $13,000 plan each time and rejected the air freight (`demo/act1_samples/`). What the model's answer lacks is the proof, the odds and the plan that meets the owner's target.

| Offer | Cost | Days gained on Hall 2 |
| --- | --- | --- |
| Air-freight the UPS | **$40,000** | **0: ZERO-IMPACT, certified** (the UPS chain has 30 days of float) |
| **Cheapest certified fix:** expedite both engineer reviews + second switchgear install crew | **$13,000** | **7: back on 12 March** |

Every row comes with a certificate: the binding chain of quoted constraints, re-checked by an independent checker. Under the stated (synthetic) uncertainty the $13,000 plan lands on time with modelled probability **0.32**; the cheapest plan that clears the owner's 90% target costs **$59,500** (validated lower bound 0.944).

---

# Kaya's own job 1.1, word for word

> "Chase every submittal more than a week late … report which ones put the schedule at risk."

- **Chases exactly 7** submittals, as told: one draft per vendor, each **waiting for human approval** before it is sent.
- Reports **3 at risk**: switchgear shop drawings, breaker coordination study, transformer, because their float is 5 days or less.
- The other 4 **cannot change the plan**, and it says why (the float it found for each).
- It does **not** quietly drop the low-risk chases: an explicit instruction is never overridden.
- Kaya's job 1.2 ("get the 480 V switchgear package … ordered by … within budget X") maps to a typed `Deadline` + `Budget` job.

---

# How it works

```
emails, logs, schedules
   │  extraction: every fact = value + quote + character span (checked by code)
   ▼
evidence ──► temporal network (activities, precedences, releases, required dates)
   │
   ▼
certificate ── why the date binds (negative cycle) or why a plan works (feasible schedule)
   │
   ▼
counterfactuals ── each offer: days gained, cost, ZERO-IMPACT; cheapest certified plan
   │
   ▼
approvals + outbox ── drafts bound to the plan hash; nothing irreversible without a human
   │
   ▼
MCP server ── diagnose · recover · verify_certificate · run_job  (JSON envelopes)
```

---

# Why you can trust it

- **Quotes are checked by code:** a fact whose quote is not an exact substring of its source is rejected.
- **Certificates with an independent checker:** the checker does not import the solver; the "verify" button re-checks any number.
- **Never overrides instructions:** "chase every submittal" means every one; risk is reported, not used to skip work.
- **Asks before acting:** approvals are bound to the plan hash; new evidence invalidates them.
- **`needs_human` with a reason** whenever something is unsupported, ambiguous or unverifiable, instead of a guess.
- Every answer returns **sources, confidence and checks** in one JSON envelope.

---

# Build quality

- **One command** to run the demo; **`REPLAY=1`** runs fully offline from cached model calls.
- **`python -m cpath.demo --verify`** re-derives every number on screen from the project data.
- **Kill and restart at any step:** persisted job state, idempotent outbox, **no duplicate e-mails**.
- Append-only event log of every action and every model call.
- Plug-in core: new analyzers, checkers and panels register without touching the contract.

| Model | Used for | Cost | Latency |
| --- | --- | --- | --- |
| none | the demo path, extraction and the job compiler (rule-based) | $0 | no model call |
| Claude Opus 5.5 (Claude Code subagents) | Act 1 answer (3 samples); benchmark rows | subscription quota | not recorded |
| GPT-6.2-Astra xhigh (Codex CLI), Gemini 4 Neon xhigh (Antigravity CLI) | benchmark rows | subscription quota | wall clock in each record |

---

# Results (held-out, committed runs)

- **Frontier models tie the engine** on every comparable sample (`results/cli_runs/summary.json`, Wilson 95%):
  - Natural Plan calendar, n = 30: engine 28/30; Claude Opus 5.5 28/30; Gemini 4 Neon 27/30; GPT-6.2-Astra 6/30 official, 28/30 after a post-hoc format fix. A tie, not an accuracy win.
  - CIB C1 and C3, n = 20: every system 20/20, at ceiling, so these do not separate systems.
- **Where the engine is measurably better** (`results/runs/_report/leaderboard.md`):
  - C3, n = 200: global optimisation vs greedy lever choice, **−19.5 pp** [−25.0, −14.5] for greedy.
  - C5, n = 150: asking before acting vs never asking (−VOI), regret **+$353.8** [+168.1, +595.9] for −VOI; holding options vs no reservations, **+$408.0** [+169.9, +695.2] on the 133 items where a reservation is available.
- **Not shown:** better than an independent greedy one-step asker (+$135.4 [−107.8, +302.7], CI includes 0); persistent execution (H5; the ablation equals v5).
- SCHEDBench model rows: pending (partial). Details and caveats: README "Results", BENCHMARKS.md, LIMITATIONS.md.

---

# Roadmap for the finale

- **Built:** V1 risk-aware recovery (accept a plan only if the lower bound of P(on time) clears the target); V2 act / ask / reserve / wait; V3 typed job language with one independent checker per primitive.
- **Next:**
  - V4 decision-critical verification (spend checking effort on the facts that can flip the decision, e.g. a vendor's "03/04");
  - harder CIB C1/C3 text (distractors, superseded dates) so that models and engine can separate;
  - an H5 ablation that removes the dedup mechanism;
  - API-key model rows with $ cost, and the lightweight-model + CriticalPath system (H6).

---

# Team

- [names, affiliations]
- [names, affiliations]
- [names, affiliations]

Division: [division] · Track: [track] · Repo: [link] · Video: [link]

*Project Alpha is sample data we prepared ourselves; see `DATA.md`.*
