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

An agent Amber can call over MCP · built for Kaya's construction procurement jobs

---

# The problem: everything is late, few things matter

- Electrical equipment lead times are long: Wood Mackenzie's Q2 2025 survey puts average lead times at **~44 weeks for switchgear** and **~128 weeks for power transformers**.
- So at any moment a data-center job has **dozens of late submittals and deliveries**, and a pile of expedite offers with prices and booking deadlines.
- The hard question is not *"what is late?"* but:
  - which late items actually move the **energization date**,
  - which offer **buys days** and which buys nothing,
  - and how to show that to the owner, the engineer and the vendor **with evidence**.
- Spending on the wrong item is real money for **zero days**.

---

# The $40k mistake

**Project Alpha, Hall 2 energization** (synthetic). Owner requires **12 March 2027**. The network says the earliest finish is **7 days late** (Δ* = 7).

Six offers are on the table. We asked a general chat model which to buy (prompt and real cached answer, with model name and date, are in the repo).

| Offer | Cost | Days gained on Hall 2 |
| --- | --- | --- |
| Air-freight the UPS | **$40,000** | **0: ZERO-IMPACT, certified** (the UPS chain has 30 days of float) |
| **Cheapest certified fix:** expedite both engineer reviews + second switchgear install crew | **$13,000** | **7: back on 12 March** |

Every row comes with a certificate: the binding chain of quoted constraints, re-checked by an independent checker.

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

| Model | Used for | Cost / run | Latency |
| --- | --- | --- | --- |
| [model id] | [extraction / job compiler] | [from run ledger] | [from run ledger] |
| [model id] | [act-1 baseline] | [from run ledger] | [from run ledger] |

---

# Results

**In progress.** Protocol preregistered; demo numbers verified by `python -m cpath.demo --verify`.

- Benchmark results will be reported only from committed runs, with intervals.
- No benchmark numbers are claimed in this deck.

---

# Roadmap for the finale

- **V1 Risk-aware recovery:** duration distributions; accept a plan only if the lower bound of P(on time) clears the target.
- **V2 Value of information:** act / ask / wait; ask only questions whose answer can change the plan before the offer expires; reservations to hold a slot.
- **V3 Typed job language:** Kaya's jobs compiled to typed primitives, each with an independent checker; no `eval` of model text.
- **V4 Decision-critical verification:** spend checking effort on the extracted facts that can flip the decision (e.g. a vendor's "03/04").
- **Benchmarks:** TCP, SCHEDBench, Natural Plan (cost and latency), plus our **ConstructionIntervene-Bench** with an independent oracle.

---

# Team

- [names, affiliations]
- [names, affiliations]
- [names, affiliations]

Division: [division] · Track: [track] · Repo: [link] · Video: [link]

*Project Alpha is sample data we prepared ourselves; see `DATA.md`.*
