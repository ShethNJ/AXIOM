# Axiom frontend context

Axiom is decision intelligence for construction procurement and recovery. Its running example is **synthetic Project Alpha**, where a switchgear chain and a transformer delivery can put Hall 2 commissioning at risk. The deterministic scheduler finds the binding chain and the least-cost nominal recovery. The risk engine estimates reliability under stated duration distributions. The value-of-information engine compares buying, asking, reserving an expiring option and waiting in modeled dollars. These are distinct objectives with distinct assumptions.

## What the frontend can call

| Capability | Source | Interface |
| --- | --- | --- |
| Project network, source documents and facts | `cpath/project.py`, Project Alpha dataset | `GET /api/project` |
| Binding paths, deterministic recovery, stochastic risk and policy comparison | STN, recovery search, chance and VOI engines | `GET /api/card`, `POST /api/recompute` |
| Typed objectives, orchestration and persistent observations | `cpath/v6/{interpret,contracts,conductor,world}.py` | `/api/v6/missions`, with step, run, events, world and decision resources |
| Human authorization bound to a plan hash | `cpath/runtime/human.py`, `cpath/v6/certs.py` | `/api/session`, mission approval and certificate verification endpoints |
| Project policy boundaries and value of computation | `cpath/v6/meta.py` | `GET /api/v6/decision/sweep` |
| Research | `results/runs_ledger.json`, item-level evaluation files, `bench/research_lab` | Static checked-in records and `GET /api/benchmarks` |
| Agent integrations | `cpath/mcp_server.py` | Local MCP stdio service |

The product shell has four primary sections. Home introduces the business decision through the Intelligence Core and a guided Project Alpha mission. Try it yourself adds a copy-only, live Digital Twin and an engine-backed Decision Landscape. Research links headline figures to the benchmark explorer. Under the hood relates selectable architecture components to source modules and contextual workspace routes. Existing workspaces remain addressable through direct links and the command palette.

The normal mission API uses deterministic rules by default and supports bounded model routing through the provider registry. Provider availability depends on local configuration. A planned capability is distinct from one observed in the trace. REST step responses expose genuine recorded events. The API has no general-purpose event stream. The runtime gates commitments on human approval and external actions are simulated in this demo. A mathematical certificate covers the encoded constraints and scope. Evidence verification covers the source and interpretation that supplied those constraints.

## Landing page

The landing example applies the same hypothetical delay to the backup-power delivery or the switchgear fabrication. It uses the existing copy-only recompute endpoint to show the finish date and lowest-cost on-time recovery for each scenario.

The emerald bridge is a procedural Three.js model with beveled steel, emerald panels, braces and illuminated junctions. A diagonal spotlight lights the bridge and its surrounding haze. The GPU tracer uses the same light for single-bounce reflections and soft floor shadows, using simplified bridge geometry for ray intersections. The particles are sampled from the modeled surfaces and follow pointer movement before returning to those surfaces. The scene draws up to 44,000 particles at desktop widths and 24,000 in compact views. Touch and keyboard controls can open the particle view directly. Reduced-motion mode keeps the chosen view static, and the page supplies a rendered bridge image if WebGL is unavailable.

The frozen C7 arm has an evaluation-only composition and objective bridge. Its simulated completion score is not a production success rate. In the ordinary conductor, the typed deadline reaches the economic planner, while a requested reliability constraint is not independently enforced by that route. The Risk Lab exposes the separate fixed-policy reliability analysis. The specialist DAG shows planned capabilities and the trace is the evidence of execution.

## Run locally

From the extracted `criticalpath` directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[web,dev]"
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe -m cpath.cli serve --port 8877
```

Open `http://127.0.0.1:8877`. A local human session uses the one-time token printed by the server, plus the plan hash shown beside the approval. The Project Alpha runtime uses a simulated outbox. The website creates missions with a zero model budget.

For frontend development, keep the API running and start Vite with the same port assigned to the proxy:

```powershell
$env:CPATH_API = 'http://127.0.0.1:8877'
npm.cmd --prefix web run dev
```

## Reproduce the records and figures

```powershell
python -m web.scripts.record-flagship
python -m web.src.pages.flagship.architecture.capture_trace
python -m bench.research_lab.figures.build
npm.cmd --prefix web run sync:research
```

The demo recorders use isolated synthetic mission stores and ephemeral test sessions. The figure generator reads the checked-in runs and writes CSV, SVG, PNG, PDF and a source-hash manifest. The workbook-style Research Lab at `/research/lab` shows the figures, raw rows, splits, limitations and downloadable exports. The original worktree's plotting modules were brought into this checkout and rerun against this checkout's records.

All 16 figure sets matched the 606 unique source hashes and the declared counts of plotted rows. The separate aggregate cross-check found two discrepancies in the older `LIMITATIONS.md` prose. The C5 outlier accounts for about 70.5% of total regret. The C6 persistent and no-persistent-memory configurations each scored 100/100 in the stored floor-fix report. The Research page uses the recorded values and still reports the C6 tie and the inconclusive paired comparison against the C5 greedy policy.

## Verify

```powershell
npm.cmd --prefix web run build
npm.cmd --prefix web test
npm.cmd --prefix web run test:integration
npx.cmd --prefix web playwright install chromium
npm.cmd --prefix web run e2e
npm.cmd --prefix web run e2e:replay
python check.py
```

The Chromium suite serves the built site through an isolated FastAPI backend. It covers core selection, timeline playback, copy-only schedule changes, policy heatmap selection, research filters, architecture exploration, mobile touch and a WebGL-disabled fallback. The dedicated mission check also exercises a real local approval, simulated dispatch and subsequent replanning. Screenshots are under `web/screenshots/`.

The production build passed. Frontend verification recorded 121 unit passes with 1 skip, 48 integration passes, 13 live browser passes and 12 replay browser passes across the suite and a targeted rerun. The demo verification passed all 115 assertions. Focused backend checks passed for approvals, certificates and copy-only recomputation. The full `check.py` gate remained red in this Windows checkout, with access errors in legacy test scratch paths and Git ownership checks when running under a different account.
