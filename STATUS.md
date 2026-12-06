# STATUS (append one line per update: time, worker, state, notes / contract requests)
20:35 W-C started: demo data builder, tests, DATA/PRIORS, act1 prompt, deck
20:37 W-A done: engine (cpath/engine/stn.py STN+Bellman-Ford+CPM floats+apply_levers; cpath/engine/checker.py independent verify_certificate), analyzers diagnose+recover, checkers deadline+budget, tests/test_engine.py (8 tests) reproduce DEMO_SPEC exactly (102, delta 7, cert -7, floats -7/-4/+3/+30, gains 0/5/9/3/3/0, plan SD-FAST+CS-FAST+CREW $13,000 -> 95); check GREEN
20:37 W-C demo/project_alpha/project.json built (9 docs, 49 facts, 28 activities, 27 precedences, 6 levers, 10 submittals; deterministic)
20:37 W-C tests/test_demo_data.py green (13 tests; incl. independent data-only cross-check of DEMO_SPEC numbers: 102, floats, 7 chased/3 at risk, lever gains, unique $13,000 plan)
