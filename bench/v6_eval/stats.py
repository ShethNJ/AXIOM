"""Inference on benchmark items, with clusters kept intact in paired resampling."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import NormalDist

import numpy as np
from scipy.stats import binomtest

BOOTSTRAP_REPLICATES = 10_000
BOOTSTRAP_SEED = 20261208


def wilson(successes: int, attempts: int, confidence: float = 0.95) -> tuple[float, float] | None:
    if not 0 <= successes <= attempts or not 0 < confidence < 1:
        raise ValueError("invalid binomial count or confidence")
    if not attempts:
        return None
    p = successes / attempts
    z = NormalDist().inv_cdf((1 + confidence) / 2)
    correction = z**2 / attempts
    center = (p + correction / 2) / (1 + correction)
    radius = z * sqrt((p * (1 - p) + correction / 4) / attempts) / (1 + correction)
    return (0.0 if successes == 0 else center - radius,
            1.0 if successes == attempts else center + radius)


@dataclass(frozen=True)
class McNemar:
    pairs: int
    left_only: int
    right_only: int
    p_value: float | None


def mcnemar(pairs: Iterable[tuple[bool, bool]]) -> McNemar:
    n = left_only = right_only = 0
    for left, right in pairs:
        n += 1
        left_only += left and not right
        right_only += right and not left
    discordant = left_only + right_only
    p = float(binomtest(left_only, discordant, 0.5).pvalue) if discordant else (1.0 if n else None)
    return McNemar(n, left_only, right_only, p)


@dataclass(frozen=True)
class ClusterInterval:
    pairs: int
    clusters: int
    mean: float | None
    interval: tuple[float, float] | None


def paired_cluster_bootstrap(samples: Iterable[tuple[str, float]], *, replicates: int = BOOTSTRAP_REPLICATES,
                             seed: int = BOOTSTRAP_SEED) -> ClusterInterval:
    if replicates < 1:
        raise ValueError("replicates must be positive")
    groups: dict[str, list[float]] = defaultdict(list)
    for cluster, difference in samples:
        if not cluster or not isfinite(difference):
            raise ValueError("cluster and finite paired difference are required")
        groups[cluster].append(difference)
    if not groups:
        return ClusterInterval(0, 0, None, None)
    keys = sorted(groups)
    sums = np.array([sum(groups[key]) for key in keys])
    counts = np.array([len(groups[key]) for key in keys])
    pair_count = int(counts.sum())
    estimate = float(sums.sum() / pair_count)
    if len(keys) < 2:
        return ClusterInterval(pair_count, len(keys), estimate, None)
    rng = np.random.default_rng(seed)
    means = np.empty(replicates)
    for start in range(0, replicates, 256):
        stop = min(start + 256, replicates)
        sample = rng.integers(0, len(keys), size=(stop - start, len(keys)))
        means[start:stop] = sums[sample].sum(axis=1) / counts[sample].sum(axis=1)
    lo, hi = np.quantile(means, [0.025, 0.975])
    return ClusterInterval(pair_count, len(keys), estimate, (float(lo), float(hi)))
