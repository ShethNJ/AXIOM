Worker H remaining work: the backend now exists (mission API by E over H1's conductor; run
`python -m cpath.api` per `docs/v6/RUNTIME.md`). Finish Mission Control, Digital Twin, Decision Intelligence (use
`/api/v6/decision/sweep`), Risk Lab, Evidence & Trust (`/api/v6/missions/{id}/world`), Judge Mode (events:
document_ingested, supplier_delay {activity, days}, option_expired {lever_id}, tool_failed {tool}, restart,
day_advanced {days}, question_answered {question_id, answer}) against the real backend; show the frozen C7 held-out
aggregate from `results/v6/c7-heldout-frozen-v1/report.json` labelled "simulated benchmark, held-out, frozen
protocol v1.0". Fix the web guard failure, run `npm run build`, the web tests and the Python gate, and write
`orchestration/v6/handoffs/H.md`.
