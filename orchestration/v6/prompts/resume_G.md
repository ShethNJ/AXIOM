Worker G remaining work: (1) the v6 arm in its deterministic configuration (model budget 0, rules interpreter, no
model calls) must be runnable in `--mode live` without model authorization and labelled `deterministic` (today
`bench.v6_eval.run` marks it pending "no authorization"); the production service now supports
`evaluation_context` and emits `env_actions` in trace details (see `cpath/v6/c7agent.py` for a minimal adapter).
(2) Report the v6 C5 track as not attempted (not implemented at freeze). (3) Run C7 **dev** only for v5 and v6
deterministic through your harness and check your report agrees with `bench.c7.run` on dev. Update
`docs/v6/EVALUATION.md` and `orchestration/v6/handoffs/G.md`.
