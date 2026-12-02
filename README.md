# ITAI-Hackathon-2026

Prototype for shared-scooter rebalancing with a Python planner, router and simulator.

## Live demo

From the repository root, run:

```bash
python3 -m Vizualizer.serve
```

Open `http://127.0.0.1:8000` and select Small, Medium or Hard. Advance the clock,
then click an unoccupied road on the map. The Python simulator applies the closure
and reports the reroute when a van reaches its next junction. Python routing
uses A* by default. Launch with `--algorithm dijkstra` to compare or use Dijkstra.

For a standalone browser demo, open [role4_demo.html](Vizualizer/role4_demo.html).
It uses the embedded JavaScript simulator. The [demo guide](Vizualizer/ROLE4_DEMO.md)
contains the steps for the defense and the expected results.

## Final benchmark

```bash
python3 Benchmakrs/benchmarks_v2/compare_versions.py --final --output /tmp/itai-final
```

The Python demo finished 1,000/1,000 v2 scenarios. Its total distance was
66,021.91 km, down 34.79% from greedy, and the mean last-van time was 60.99 min,
down 7.19%. See the [benchmark report](Benchmakrs/benchmarks_v2/BENCHMARK_COMPARISON.md).

## Router (participant 2)

The `router/` package builds paths over the directed weighted road graph with
period-specific traffic and road closures, returns `edge_ids`, kilometres and
minutes, and replans the remaining route when a road is closed. It has no
third-party dependencies.

```bash
python3 -m unittest discover -s tests -q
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
