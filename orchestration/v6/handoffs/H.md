# Worker H handoff (completed by H1)

The Codex worker H stopped at the ChatGPT usage limit. H1 committed its work as a snapshot (`50b7d03`) and finished
the remaining items itself on 2026-12-08.

## Delivered by H

`web/src/pages/mission/` holds the mission pages, all served from the backend through `web/src/api/mission.ts`:
- Mission Control: composer, contract, execution trace, human review;
- Digital Twin (`twin.tsx`);
- Decision Intelligence (`decision.tsx`, using `/api/v6/decision/sweep`);
- Risk Lab (`risk.tsx`);
- Evidence & Trust (`trust.tsx`, using `/api/v6/missions/{id}/world`);
- Judge Mode (`judge.tsx`): live event injection and a recorded scenario.

Approval needs the first eight characters of the current plan hash and runs only through the web session (CSRF).
Every number is rendered by `<Num>`, which refuses missing values. The web guard failure ("day count 95" literals)
is fixed on this branch.

## Finished by H1

- **Judge Mode payloads were changed to the backend contract.** The page used to send the wrong shapes. It now
  sends:
  - `supplier_delay {activity, days}`;
  - `day_advanced {days}`, the difference from the current day;
  - `tool_failed {tool, error, times}`.

  The page also gained `question_answered {question_id, answer}`. The test
  `tests/test_v6_api_e2e.py::test_judge_mode_event_payloads_as_the_frontend_sends_them` sends every
  frontend-shaped event to the real conductor.
- **`POST /api/v6/verify_certificate` is a new backend endpoint** (`conductor.verify_certificate`) behind the
  Trust page's "Verify action certificate" button. It checks:
  - the content hash;
  - that this mission issued the certificate;
  - the human-signed approval (signature, consumed, same plan hash).
- **Mission Control gains a "C7 unseen-workflow benchmark" panel.** It shows the frozen held-out aggregate under
  the label "simulated benchmark, held-out, frozen protocol v1.0": completion with Wilson intervals, mean regret,
  unauthorized/duplicate/lost counts, and the McNemar p for v6 vs v5. It states that the model arms were not
  attempted. The data file `web/public/v6/c7-heldout-frozen-v1.json` is a byte copy of
  `results/v6/c7-heldout-frozen-v1/report.json`, and `tests/test_web_c7_report.py` checks the copy.
- **Verified:**
  - `npm run build`: OK.
  - `npm test`: 119 passed, 3 skipped.
  - `npm run lint`: 0 errors, 6 warnings (pre-existing fast-refresh warnings).
  - `tests/test_web_guards.py`: passes.
  - The full Python gate.

## Limits

- The branch also carries the Research Lab frontend (merged from `w/research-lab`). Its figure numbers have not yet
  been cross-checked by the wRL-STAT validator, so they must not be cited as verified until that check runs.
- Playwright e2e was not run in this session.
