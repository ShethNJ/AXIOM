# Priors (Phase B placeholder)

**Status: not used yet.** Tonight's demo (Phase A) is deterministic: every activity has a single nominal duration taken from a quoted document. No probability shown in Phase A comes from this file.

## What Phase B will add

Risk-aware recovery (V1) and value of information (V2) need duration *distributions*, not single numbers. These will be **industry-informed synthetic assumptions**, labelled as such everywhere they appear:

| Quantity | Planned form | Informed by |
| --- | --- | --- |
| Vendor fabrication / manufacturing time | discrete outcomes around the quoted duration, right-skewed (late more likely than early) | published lead-time surveys (e.g. Wood Mackenzie Q2 2025: switchgear ~44 weeks, power transformers ~128 weeks average) for scale only |
| Freight / transit time | discrete outcomes, wider for sea/road than for air | our own assumption |
| Engineer review turnaround | small spread around the stated period | our own assumption |
| Shared factors | latent factors (vendor congestion, route disruption) that move several durations together | our own assumption |
| Answer reliability (V2 questions) | probability that a vendor's answer is right | our own assumption |
| Ambiguous readings (V4, e.g. "03/04") | probabilities over the alternative readings | our own assumption |

## Why "assumptions" and not "data"

- A published **average** lead time gives a centre, not a **variance**, and says nothing about **correlation** between items (e.g. two orders at one congested factory).
- So every spread and correlation in Phase B is a modelling choice. We will state each one, its source if any, and the seed used.

## Planned checks

- **Misspecification tests:** re-run the recommended plans under deliberately wrong priors (wider, narrower, shifted, correlated vs independent) and report how often the decision changes and what it would cost.
- Results will be reported with intervals and only from committed runs. No results are claimed here.
