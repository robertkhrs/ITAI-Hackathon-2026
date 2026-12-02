# ITAI-Hackathon-2026

Prototype for shared-scooter rebalancing: v2 benchmarks, router and visualizer.

## Router (participant 2)

The `router/` package builds paths over the directed weighted road graph with
period-specific traffic and road closures, returns `edge_ids`, kilometres and
minutes, and replans the remaining route when a road is closed. It has no
third-party dependencies.

```bash
python3 -m unittest discover -s tests -q          # 87 tests, ~13 s
python3 -m router demo Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json
python3 -m router route CASE.json --from A --to D --json
python3 -m router sheet CASE.json plan.json --out solution.json
python3 tools/run_validation.py                   # 1000 cases, ~19 s
```

Documentation: [router guide](docs/ROUTER_GUIDE.md),
[validation results](docs/RESULTS.md),
[team summary](docs/TEAM_SUMMARY.md).

## Benchmarks and visualizer

* `Benchmakrs/benchmarks_v2/` — 1000 inputs, reference answers, the evaluator
  (`benchmark.py`) and `baseline.csv`; see `Benchmakrs/benchmarks_v2/README.md`.
* `Vizualizer/` — the ready-made HTML visualizer; see
  `Vizualizer/VIZUALIZATOR_GUIDE.md`.
