# C7 simulated workflow report

| Agent | Completed / scored | Wilson 95% | Mean modeled regret (USD) |
| --- | ---: | ---: | ---: |
| act-immediately | 0 / 60 | 0.0% to 6.0% | 75,291.67 |
| axiom-v6-deterministic | 60 / 60 | 94.0% to 100.0% | -37.50 |
| do-nothing | 0 / 60 | 0.0% to 6.0% | 70,741.67 |
| v5 | 0 / 60 | 0.0% to 6.0% | 70,741.67 |

Paired comparisons use shared scored items. Differences are A minus B.

| A | B | Shared | Completion difference | Exact McNemar p | Modeled regret difference (95% CI) |
| --- | --- | ---: | ---: | ---: | ---: |
| act-immediately | axiom-v6-deterministic | 60 | -100.0% | 1.735e-18 | +75,329.17 (+48,914.58 to +103,658.33) |
| act-immediately | do-nothing | 60 | +0.0% | 1 | +4,550.00 (+0.00 to +9,104.17) |
| act-immediately | v5 | 60 | +0.0% | 1 | +4,550.00 (+0.00 to +9,104.17) |
| axiom-v6-deterministic | do-nothing | 60 | +100.0% | 1.735e-18 | -70,779.17 (-94,537.81 to -48,914.58) |
| axiom-v6-deterministic | v5 | 60 | +100.0% | 1.735e-18 | -70,779.17 (-94,537.81 to -48,914.58) |
| do-nothing | v5 | 60 | +0.0% | 1 | +0.00 (+0.00 to +0.00) |
