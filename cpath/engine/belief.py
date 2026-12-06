"""Belief over latent duration outcomes after answers to questions (D3; consumed by cpath.engine.voi).

Model facts this relies on (cpath.engine.stochastic): in the prior, each uncertain activity's outcome index is
independent of every other activity's and of the shared factors (factors add shifts on top). A question's answer
depends only on its latent activity's TRUE outcome index i: P(answer j | i) = Question.reliability[i][j]
(None = perfectly reliable: j == i). Consequently the exact posterior after any set of answers changes only the
asked activities' outcome distributions:  p_post(i) ∝ p(i) * prod_answers reliability[i][j].

STABLE API (keep signatures; wE-voi depends on them):
    likelihood(state, answers, outcome_idx) -> np.ndarray
        P(all answers | latents) per sample, given Draws.outcome_idx / SampleSet.outcome_idx.
    posterior_weights(state, draws, answers) -> np.ndarray
        normalised weights over the SAME samples (works on a cached tensor's draws: no re-simulation).
        For exact-enumeration draws the prior weights are included, so the result is the exact posterior.
    posterior_probs(state, answers) -> dict[activity_id, list[float]]     exact posterior of each asked latent
    posterior_state(state, answers) -> ProjectState                       copy with those probs replaced (exact)
    posterior(state, answers, n, seed, lever_ids=(), stream=0, min_ess=500) -> SampleSet
        Importance reweighting of the prior samples: `.weights` (sum 1), `.ess` = (sum w)^2 / sum w^2,
        `.kind == "exploration"`, `.label == "exploration"`. If ESS < min_ess the posterior is RESAMPLED exactly
        from posterior_state (fresh unweighted draws, stream RESAMPLE_STREAM + stream): `.resampled = True`,
        `.weights = None`, `.kind == "mc"`, `.ess = n`, `.label == "modeled (posterior)"`.
    revalidate(state, answers, lever_ids, milestone, minimum, n=10000, seed=0, stream=VALID_STREAM, z=...) -> dict
        An acceptance claim re-validated on n FRESH, UNWEIGHTED posterior samples with a one-sided Wilson lower
        bound (the only way a posterior reliability claim may be stated).
`answers` is a list of (question_id, answer_index) pairs; answer_index indexes the latent activity's outcomes.

Rules: weighted (exploration) estimates are for interactive exploration only and are never given a Wilson
interval or lower bound (cpath.engine.stochastic.milestone_stats(kind="exploration") returns none, and the
probability checker refuses weighted validation records). Invalid answers raise ValueError (callers turn it into
needs_human). All probabilities are MODELED under the stated synthetic distributions.
"""
from __future__ import annotations

from typing import Optional, Sequence

import numpy as np

from cpath.engine import stochastic as st
from cpath.schemas import ProjectState

MIN_ESS = 500
RESAMPLE_STREAM = 3000
VALID_STREAM = 4000

Answer = tuple[str, int]


def _question(state: ProjectState, qid: str):
    q = next((q for q in state.questions if q.id == qid), None)
    if q is None:
        raise ValueError(f"unknown question {qid!r}")
    try:
        act = state.activity(q.latent)
    except StopIteration:
        raise ValueError(f"question {qid}: latent {q.latent!r} is not an activity") from None
    if not act.duration.outcomes:
        raise ValueError(f"question {qid}: latent {q.latent} has no duration outcomes")
    return q, act


def reliability_matrix(state: ProjectState, qid: str) -> np.ndarray:
    """R[i, j] = P(answer j | true outcome i); identity when Question.reliability is None."""
    q, act = _question(state, qid)
    k = len(act.duration.outcomes)
    if q.reliability is None:
        return np.eye(k)
    R = np.asarray(q.reliability, dtype=float)
    if R.ndim != 2 or R.shape[0] != k:
        raise ValueError(f"question {qid}: reliability must have {k} rows (one per outcome of {q.latent})")
    if np.any(R < 0) or np.any(np.abs(R.sum(axis=1) - 1.0) > st.PROB_TOL):
        raise ValueError(f"question {qid}: each reliability row must be a probability distribution")
    return R


def _check(state: ProjectState, answers: Sequence[Answer]) -> list[tuple[str, np.ndarray, int]]:
    out = []
    for qid, a in answers:
        q, _ = _question(state, qid)
        R = reliability_matrix(state, qid)
        if not (0 <= int(a) < R.shape[1]):
            raise ValueError(f"question {qid}: answer index {a} out of range 0..{R.shape[1] - 1}")
        out.append((q.latent, R, int(a)))
    return out


def likelihood(state: ProjectState, answers: Sequence[Answer], outcome_idx: dict) -> np.ndarray:
    parts = _check(state, answers)
    n = len(next(iter(outcome_idx.values()))) if outcome_idx else 1
    w = np.ones(n)
    for latent, R, a in parts:
        w = w * R[np.asarray(outcome_idx[latent]), a]
    return w


def posterior_weights(state: ProjectState, draws, answers: Sequence[Answer]) -> np.ndarray:
    w = likelihood(state, answers, draws.outcome_idx)
    if getattr(draws, "weights", None) is not None:
        w = w * draws.weights
    s = float(w.sum())
    if s <= 0:
        raise ValueError("the answers have zero probability under the model on these samples")
    return w / s


def posterior_probs(state: ProjectState, answers: Sequence[Answer]) -> dict[str, list[float]]:
    out: dict[str, np.ndarray] = {}
    for latent, R, a in _check(state, answers):
        prior = out.get(latent, np.asarray(state.activity(latent).duration.probs, dtype=float))
        out[latent] = prior * R[:, a]
    res = {}
    for latent, v in out.items():
        if v.sum() <= 0:
            raise ValueError(f"the answers about {latent} have zero probability under the model")
        res[latent] = [float(x) for x in v / v.sum()]
    return res


def posterior_state(state: ProjectState, answers: Sequence[Answer]) -> ProjectState:
    post = posterior_probs(state, answers)
    new = state.model_copy(deep=True)
    for a in new.activities:
        if a.id in post:
            a.duration.probs = post[a.id]
    return new


def posterior(state: ProjectState, answers: Sequence[Answer], n: int, seed: int, lever_ids: Sequence[str] = (),
              stream: int = 0, min_ess: float = MIN_ESS) -> st.SampleSet:
    draws = st.draw(state, n, seed, stream)
    w = posterior_weights(state, draws, answers)
    e = st.ess(w)
    if e < min_ess:
        ps = posterior_state(state, answers)
        ss = st.evaluate(ps, st.draw(ps, n, seed, RESAMPLE_STREAM + stream), lever_ids)
        ss.kind, ss.resampled, ss.ess, ss.label = "mc", True, float(n), "modeled (posterior)"
        return ss
    ss = st.evaluate(state, draws, lever_ids)
    ss.weights, ss.kind, ss.ess, ss.label = w, "exploration", e, "exploration"
    return ss


def revalidate(state: ProjectState, answers: Sequence[Answer], lever_ids: Sequence[str], milestone: str,
               minimum: float, n: int = 10000, seed: int = 0, stream: int = VALID_STREAM,
               z: float = st.Z95_ONE, required_day: Optional[int] = None) -> dict:
    ps = posterior_state(state, answers)
    m = ps.milestone(milestone)
    req = m.required_day if required_day is None else int(required_day)
    ss = st.evaluate(ps, st.draw(ps, n, seed, stream), lever_ids)
    x = int(ss.on_time(m.id, req).sum())
    lcb = st.wilson_lower(x, n, z)
    return {"label": "modeled (posterior)", "milestone_id": m.id, "lever_ids": list(lever_ids),
            "answers": [list(a) for a in answers], "posterior_probs": posterior_probs(state, answers),
            "validation": {"seed": seed, "stream": stream, "n": n, "successes": x, "p_hat": x / n, "lcb": lcb,
                           "z": z, "weighted": False, "posterior": True, "required_day": req},
            "passed": lcb >= minimum, "minimum": minimum}
