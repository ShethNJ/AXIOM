# Tonight: Phase A build plan (6 Dec, 20:15 → 23:15 IST)

Goal: a **complete, honest Round 1 submission** by 23:15 IST (Devpost closes 23:45), built on a skeleton where every later v5 module (V1 risk, V2 ask, V3 job language, V4 verify, the benchmarks) **plugs in by adding files, without rewriting the core**.

Read with KICKOFF_v5 (what we're building) and v3 (contract, certificates, runtime).

---

## 1. Decide in 5 minutes: which branch?

| If… | Then |
| --- | --- |
| **v3 code already works end to end** (somewhere outside this folder) | **Branch W (wrap).** Don't refactor working code. Add the extension points as thin adapters around it (section 3), then do the MCP server, README, deck and video. |
| **v3 is partial or missing** (this folder has only markdown files) | **Branch B (build the slice).** Build the smallest vertical slice in section 4 on the skeleton. Cut everything else. |

Either way, the repo goes **outside OneDrive** (e.g. `C:\dev\criticalpath`), with `git init` and one worktree per worker.

---

## 2. The rule that makes later work easy

> **Stable core, plug-in modules.** Tonight we freeze *shapes*, not features. Every v5 module later is a new file plus a `register(...)` line. If a later module needs to edit a core file, the skeleton was wrong. Fix the skeleton, don't hack the module.

Five registries carry this. Tonight each holds only the v3 entries.

| Registry | Tonight registers | Later adds (no core edits) |
| --- | --- | --- |
| **Analyzers** (`cpath/analyzers/`) | `diagnose` (temporal network, certificate, Δ*), `recover` (counterfactual levers, zero-impact) | `risk` (V1), `ask` (V2), `verify` (V4) |
| **Primitives + checkers** (`cpath/ir/`) | `Deadline`, `Budget`, `ContactPolicy`, `ApprovalRequired`, `Scope` | `Probability`, `DelayCost`, `Buffer`, `ResourceCapacity`, typed `Trigger` |
| **Event kinds** (`cpath/runtime/events.py`) | `email_received`, `approval_given`, `approval_revoked`, `tool_failed`, `restart` | `answer_received`, `reservation_expired`, `fact_verified` |
| **Card panels** (`ui/panels/`) | Status, Why, Spend, Act | Ask, Verify (hidden while their analyzer isn't registered) |
| **Bench suites and systems** (`bench/`) | `demo` suite (asserts on-screen numbers); `cpath` system | `p1`–`p3`, `c1`–`c8`; `direct`, `sandbox` systems |

**The MCP server builds its tools from the analyzer registry.** When `risk` is registered next week, `risk` becomes an MCP tool automatically.

---

## 3. The contract (H1 writes it 20:15–20:45; frozen after that)

### 3.1 Project model: reserve the future fields now

Optional fields that later modules fill stay `None` tonight. Fields are only ever **added**, never renamed, and `schema_version` is bumped when they are.

```python
class Duration(BaseModel):            # tonight: nominal only
    nominal_days: int
    outcomes: Optional[list[int]] = None        # V1
    probs: Optional[list[float]] = None         # V1
    factors: list[str] = []                     # V1 (vendor/route latents)

class Lever(BaseModel):
    id: str; target: str; effect_days: int; cost_usd: float
    valid_until_day: Optional[int] = None       # V2 (timing)
    cost_schedule: Optional[list[tuple[int, float]]] = None   # V2
    reservation: Optional[Reservation] = None   # V2
    excludes: list[str] = []                    # V1 mutual exclusion

class Fact(BaseModel):                # every extracted fact
    id: str; value: Any; doc_id: str; span: tuple[int, int]; quote: str
    role: Literal["required", "committed", "forecast", "actual", "other"]
    confidence: float
    alternatives: list[Reading] = []            # V4

class Question(BaseModel):            # V2; model exists tonight, nothing creates them
    id: str; latent: str; cost_usd: float; delay_days: int; owner_role: str
    reliability: Optional[list[list[float]]] = None
```

### 3.2 One output envelope for every analyzer, MCP tool and job

```python
class Envelope(BaseModel):
    run_id: str
    result: dict                          # the analyzer's typed output, serialised
    sources: list[SourceRef]              # doc_id + span + quote (quote checked by code)
    confidence: float
    needs_human: bool = False
    reason: Optional[str] = None
    checks: list[Verdict] = []            # per-primitive checker results
    usage: list[ModelUsage] = []          # model, tokens, cost_usd, latency_ms
```

This envelope alone covers four of the official must-dos: JSON, sources, confidence with hand-off, and models with cost and latency.

### 3.3 Analyzer interface

```python
class Analyzer(Protocol):
    name: str
    needs: set[str]                       # e.g. {"durations.outcomes"}; skipped if absent
    def run(self, state: ProjectState, job: JobProgram) -> Envelope: ...

register_analyzer(DiagnoseAnalyzer()); register_analyzer(RecoverAnalyzer())
```

The dispatcher runs registered analyzers whose `needs` are present in the project. That is how V1 later activates only for projects that have distributions.

### 3.4 Job language: shape now, full V3 later

- Tonight, `compile(text) -> JobProgram` handles Kaya's three example jobs and close paraphrases. Use cached LLM calls with the small primitive set above.
- The structure is already V3: primitives, a checker per primitive, then the dispatcher.
- **An unknown primitive or a failed check returns `needs_human` with the reason.** This is also how the agent copes when judges type their own jobs.

### 3.5 One door to every model

`cpath/llm.py: call(prompt, model, **params)` is the **only** place a model is called. It handles:
- **cache**: a hash of the prompt, model and params; replays when `REPLAY=1`;
- **ledger**: tokens, cost, latency, appended to the envelope's `usage`;
- **vendor**: Claude, OpenAI or Gemini, chosen in `bench/models.yaml`.

Benchmarks, baselines and the cost table later all come free from this one function.

### 3.6 `make check`

- Lint, types and tests.
- **`gen/` and `bench/oracle*` must not import `cpath`.**
- `make demo-verify`.

---

## 4. Branch B: the smallest slice that wins points tonight

| In tonight | Cut tonight (later, as plug-ins) |
| --- | --- |
| Project Alpha demo data: 9 submittals, emails, 480 V switchgear chain to Hall 2 energization (synthetic, labelled) | live extraction on arbitrary documents (cached extraction for the demo only) |
| `diagnose`: longest path, Bellman–Ford negative-cycle certificate, Δ*, binding chain with quotes | stochastic V1 |
| `recover`: counterfactual levers, **ZERO-IMPACT** badge (the $40k act) | value-of-information V2 and reservations |
| Kaya job 1.1 "Chase every submittal more than a week late": chases all, with approvals; reports which put the schedule at risk, from float | ranking chases by value of information |
| Runtime: event log, outbox, approval bound to the plan hash, **kill/restart → no duplicate** (Kaya 1.3) | full multi-day event streams |
| MCP server (tools generated from the registry) + JSON envelope | conductor orchestration (1.2) |
| Decision Card: Status / Why / Spend / Act | Ask / Verify panels |
| `demo` bench suite: asserts every on-screen number | public benchmarks, CIB |

**Stretch, only if green by 22:00:** a mini C1 (30 generated items scored by an oracle Gemini wrote) for one real accuracy number. Otherwise the README says **"Benchmarks: in progress (protocol in PREREGISTRATION.md)"**. Never publish a placeholder number.

Act 1 needs a **real** wrong answer from a general model. Paste the demo question into ChatGPT, Gemini or Claude, then save the prompt, the answer, the model name and the date in `demo/act1_cached.json`. Show it with that label.

---

## 5. Workers tonight (5 at once, cut-off times are hard)

| Worker | Tool | 20:45 → 22:00 | Hand-off |
| --- | --- | --- | --- |
| **H1** (you + Claude Code, Opus 5.5, high) | main checkout | contract (20:15–20:45), then the MCP server from the registry, `make check`, merges every 30 min | — |
| **W-A** | Claude Code (Opus 5.5, high) | `analyzers/diagnose.py`, `analyzers/recover.py` + tests | green `make check` by 21:45 |
| **W-B** | Claude Code (Opus 5.5, high) | `runtime/`: event log, outbox, approvals with plan hash, chase job, restart test | 21:45 |
| **W-C** | Gemini CLI (Neon, extra high) | `demo/project_alpha/` data; `DATA.md`, `PRIORS.md`; **deck of 8–10 slides** (draft at 21:30, final at 22:15) | 22:15 |
| **W-F** | Claude Code (Opus 5.5, high) | `ui/` card with 4 panels, `REPLAY=1`, README skeleton (section 12 of v5) | 22:00 |
| **W-E** | Codex (GPT-6.2, extra high) | `cpath/llm.py` (cache + ledger), `bench/models.yaml`, `bench/` suite interface + `demo` suite, `act1_cached.json` | 21:30 |

**Fixed model settings for every session** (team rule): all Claude Code sessions use **Opus 5.5 at high effort**, Gemini CLI uses **Neon at extra-high thinking**, and Codex uses **GPT-6.2 at extra-high reasoning**. At these settings each turn is slower and uses more quota, so:
- give each worker **one bounded task with a clear finish line**;
- prefer one long prompt to many small back-and-forth turns;
- the four Claude sessions share one Max limit, so check usage at each merge.
- If a limit is hit, the next fallback is the same model in a *different* tool. Never drop to a weaker model without telling the coordinator.

**Launching each session:**
- Claude Code: `claude --model claude-opus-5-5 --effort high`. Opus 5.5 defaults to *medium*, so the flag is required. This needs Claude Code v2.1.280 or later; check with `claude --version`.
  - As a backup, commit `.claude/settings.json` containing `{"model": "claude-opus-5-5", "effortLevel": "high"}` **before** creating worktrees.
  - Confirm with `/status` in each session.
- Codex: `codex -m <GPT-6.2 Sol model ID> -c model_reasoning_effort="xhigh"`. `xhigh` is a documented value.
  - Take the exact model ID from the `/model` list; don't guess it. Recent changelogs say `/model` also takes the model and effort inline.
  - Backup: commit a project `.codex/config.toml` with `model = "<ID>"` and `model_reasoning_effort = "xhigh"`.
- Gemini CLI: `gemini -m <Neon model ID>`, or set `model.name` in a project `.gemini/settings.json`.
  - **The Gemini CLI docs list no thinking-level setting.** No flag exists, and `/model` can't set it: issue #21974 asking for that was closed as not planned in May 2026.
  - A third-party write-up says Neon defaults to **high**. So "extra high" may not be reachable in the CLI. Run `gemini --help` and `/model` once to check this version.
  - If it isn't available, run Neon at its default in the CLI. Do Gemini's writing tasks (deck, data narrative) in the Gemini app, if it offers a higher thinking setting.

Each worker's prompt: *"You own <files>. Read CONTRACT (schemas, registries, envelope). Don't edit core files; if the contract seems wrong, write it in STATUS.md. Done = `make check` green. Then stop."*

---

## 6. Timeline

| IST | Milestone |
| --- | --- |
| 20:15 | Pick a branch. Create the repo outside OneDrive. H1 starts the contract. W-C starts the demo data and deck now (no dependency). |
| 20:45 | **Contract frozen.** Worktrees created; W-A, W-B, W-F and W-E start. |
| 21:15 | First merge: the engine on demo data passes. |
| 21:45 | Second merge: runtime + MCP; the chase job runs end to end. |
| 22:00 | **Feature freeze.** Merge the UI. Run `make demo-verify`. Stretch C1 only if everything is green. |
| 22:00–22:30 | README final (models, cost, latency, data provenance, limits, "how to check us"). Fresh-clone test with `REPLAY=1`. |
| 22:30–22:50 | Record the video (≤ 5:00): acts 1, 2, then the restart part of act 5, then evidence and next steps. |
| 22:50 | **Save a complete draft on Devpost:** track 01, challenges 1.1 + 1.3, division, repo, video, deck, all team names and affiliations. |
| 23:15 | Final submit. Stop. |

**Cut order if late** (cut from the top first):
1. stretch C1;
2. Spend-panel polish;
3. UI (fall back to a CLI demo plus JSON in the video);
4. **never cut** MCP, the restart test, the README requirements, the video or the deck.

---

## 7. How next week's work snaps in

| v5 item | Added as | Touches core? |
| --- | --- | --- |
| V1 risk-aware recovery | `analyzers/risk.py` (needs `durations.outcomes`) + `Probability`/`DelayCost` primitives and checkers + Status-panel fields | no |
| V2 ask / reservations | `analyzers/ask.py` + `answer_received` event + Ask panel; fills `Question`, `Lever.cost_schedule`, `Lever.reservation` | no |
| V3 full job language | more primitives + checkers; the compiler prompt grows; typed `Trigger` via the event registry | no |
| V4 decision-critical verification | `analyzers/verify.py`; fills `Fact.alternatives`; Verify panel | no |
| Benchmarks P1–P3, C1–C8 | `bench/suites/*.py`; `direct` and `sandbox` systems through `llm.call` | no |
| Demo acts 3–4, properties (7)–(12) | new events in `demo/project_alpha/events.jsonl` + new asserts in `demo` suite | no |
