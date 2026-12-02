# Validation results: router (participant 2)

Everything is reproducible on branch `feat/router` with the commands in the
"How to reproduce" section. Measurements were taken on 2 December 2026 on the
author's machine: Linux, Python 3.14.10, 8 cores; no third-party libraries were
used (standard library only).

## 1. Summary

| Check | Result |
|---|---|
| Unit tests | **87/87**, ~13 s |
| Full v2 corpus (1000 cases) | **1000/1000 complete**, 0 errors |
| Metrics match the evaluator | **1000/1000** (makespan and km, 1e-6 precision) |
| Path cross-check against `benchmark.RoadGraph.path` | **24,000 checks, 0 mismatches** |
| 9 reference cases | **9/9** match `expected` on time, distance and `complete` |
| Full validation run | **≈19 s** for 1000 cases (including `greedy` and path checks) |
| Building a solution (`build_solution`) | **3.0 ms** mean, p95 ≈8 ms per case |

Per-case data: `reports/validation.json`.
Reactive-strategy report: `reports/validation_reactive.json`.
Stop-plan-only report: `reports/validation_no_edges.json`.

## 2. What is checked

1. **Schema.** All 1000 inputs load and pass strict validation according to
   `benchmark.validate_case` (150–200 scooters, 2–5 vans, capacity 10, matching
   `available`/`target` totals, events within the deadline).
2. **Paths.** For every case, 12 random node pairs and two minutes (0 and 2) are
   compared with `RoadGraph.path`: reachability, arrival time, kilometres. Every
   path is also checked for connectivity, open edges at entry time, and the final
   node.
3. **Full solution.** The `greedy` stop plan is turned into a solution with our
   `edge_ids` and replayed by the official evaluator: `complete`, deadline,
   capacity, residual deficit, `makespan_minutes`, `distance_km`.
4. **Independent replay.** Our `simulate` is compared with `benchmark.evaluate`
   (the same metrics, including `vehicle_minutes` and `reroute_count`).
5. **Custom inputs.** Four cases in `tests/fixtures/` cover graph shapes the
   generator does not produce: ring, bridge, one-way streets, parallel roads.

## 3. Reference cases

The stop plan comes from `reference/*.json`; the paths are built by our router
(no pre-filled `edge_ids`); the metrics come from the independent replay and from
the official evaluator.

| case | expected time | router time | expected km | router km | complete |
|---|---:|---:|---:|---:|---|
| `edge_balanced` | 0 | 0.00 | 0 | 0.00 | True |
| `edge_capacity_multiple_trips` | 12 | 12.00 | 6 | 6.00 | True |
| `edge_closure_at_junction` | 8 | 8.00 | 3.4 | 3.40 | True |
| `edge_closure_detour` | 8 | 8.00 | 4.9 | 4.90 | True |
| `edge_closure_during_traversal` | 4 | 4.00 | 2 | 2.00 | True |
| `edge_parallel_vans` | 4 | 4.00 | 3.5 | 3.50 | True |
| `edge_single_transfer` | 4 | 4.00 | 2 | 2.00 | True |
| `edge_submitted_detour` | 8 | 8.00 | 3.4 | 3.40 | True |
| `edge_traffic_changes_path` | 8 | 8.00 | 3.4 | 3.40 | True |

Key closure scenarios:

* `edge_closure_detour` — the first van drives `A_X`, then `X_C → C_D` because
  `X_D` is closed from minute 1; it arrives at minute 8, the second van takes
  3 minutes, 4.9 km in total. Matches the README control numbers.
* `edge_closure_during_traversal` — the van entered `X_D` at minute 2 and the road
  closed at minute 3; the van finishes the edge and arrives at minute 4 (2 km)
  without a detour. This checks the "already entered — finish it" rule.
* `edge_closure_at_junction` — the event at minute 2 applies before entry, so the
  route switches to `X_C → C_D` (8 minutes, 3.4 km).
* `edge_traffic_changes_path` — the evening weights (`X_D` = 10 min) change the
  route to the detour through `C`: 8 minutes, 3.4 km.

![Control case edge_closure_detour](figures/detour_closure.png)

`reroute_count` in the reference answers refers to the evaluator's automatic
mode. When a solution contains explicit `edge_ids`, there is nothing to reroute
and the evaluator reports `reroute_count = 0` — this is expected and described in
`Benchmakrs/uniform_rules_for_everyone.txt`. Our tests compare time, distance,
deficit and `complete`, not that field.

### 3.1. Planner integration

`planner.py` on `main` accepts `travel_cost`; we pass `Router.travel_cost`.
On 24 random cases (8 easy/medium/hard each) and 9 reference cases:

| Check | Result |
|---|---:|
| Planner plans with our `travel_cost` | 33 |
| Passed the evaluator (`complete`) | 33/33 |
| Solution build errors | 0 |

The reference cases still give the same 8 min / 4.9 km and 4 min / 2 km as
before. Metrics of regular cases depend on the planner's heuristic and are not
compared here: that is Robert's area, while our job is a correct adapter and
valid paths.

## 4. The 1000-case corpus

### 4.1. Completeness and correctness

| Metric | Value |
|---|---:|
| Cases | 1000 |
| `complete = true` after the evaluator | 1000 |
| Build/replay errors | 0 |
| Metric mismatches with the evaluator | 0 |
| Path mismatches with the evaluator | 0 |
| Minimum deadline margin | 4.38 min |
| Mean `makespan` | 65.63 min |
| Mean distance | 101.15 km |

The 4.38-minute margin is the tightest case in the corpus, not the typical one:
most cases have hundreds of minutes of margin (slots are 180–540 minutes).

### 4.2. Comparison with `baseline.csv` (same stop plans)

Two ways to obtain paths for the same `greedy` plan are compared: the evaluator's
automatic search (`baseline.csv` columns) and our explicit `edge_ids`.

| Strategy | complete | km better | km equal | km worse | makespan better | equal | worse | Total distance |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `reactive` | 1000 | 8 | 992 | 0 | 0 | 1000 | 0 | 101,237.2 km |
| `anticipative` | 1000 | 71 | 924 | 5 | 37 | 963 | 0 | 101,152.7 km |

Baseline for comparison: 101,239.6 km. The 86.9 km difference (−0.086%) comes
from the router knowing the closure schedule in advance and sometimes passing
before an event or choosing a shorter detour.

`anticipative` details:

* 71 cases with shorter distance: mean −1.23 km;
* 37 cases with lower `makespan`: mean −2.23 min, maximum −4.9 min;
* 5 cases with slightly more distance: mean +0.15 km, maximum +0.93%
  (the price of earlier arrival; `makespan` is never worse);
* no case with worse `makespan`.

`reactive` essentially reproduces the evaluator: 992 cases match to the
kilometre, 8 are slightly lower because of the kilometre tie-break, 0 are worse.
This is the convenient mode when we need to show that metrics are not tuned.

### 4.3. Stop-plan-only mode (`--no-edge-ids`)

| Check | Result |
|---|---:|
| Cases | 1000 |
| `complete = true` after the evaluator | 1000 |
| Match with `baseline.csv` | 1000/1000 (both km and `makespan`) |
| Path mismatches | 0 |

In 8 cases our `simulate` reports 0.03–0.84 km less than the evaluator (a
different choice among equally fast paths, see §7.1). `makespan` and `complete`
match. For the "stop plans only" table use the evaluator's numbers: in this mode
the solution has no `edge_ids`, so the evaluator chooses the path.
Report: `reports/validation_no_edges.json`.

### 4.4. Timing

| Stage | Time |
|---|---:|
| Full 1000-case run (greedy + build + evaluator + path checks) | ≈19 s |
| Building one solution (`anticipative`) | 3.0 ms mean, p95 ≈8 ms |
| Building one solution (`reactive`, recompute per edge) | 11.6 ms mean, p95 33.2 ms |

For comparison, `benchmark.greedy` itself takes longer on the corpus than our
router; the bottleneck is not path search.

## 5. Algorithm performance

| Case | Pairs | Dijkstra | A* | Expanded nodes | Arrival mismatches |
|---|---:|---:|---:|---:|---:|
| `hard_morning_s11` (64 nodes, 224 edges) | 4096 | 322 ms | 267 ms | 133,056 → 73,375 (1.81×) | 0 |
| `medium_morning_s11` (24 nodes, 76 edges) | 576 | 25.5 ms | 19.2 ms | 7,176 → 4,434 (1.62×) | 0 |
| synthetic 60×60 grid (3600 nodes, 14,160 edges) | 200 | 1715 ms | 630 ms | 372,971 → 125,954 (2.96×) | 0 |

A* gives the same arrival time with fewer expansions; on small maps the absolute
difference is negligible, on large maps it is almost 3× fewer expansions.

## 6. Custom inputs

Created by `tools/make_custom_cases.py`, stored in `tests/fixtures/`, accepted by
`benchmark.validate_case` and covered by tests.

| file | nodes | edges | what it checks | result |
|---|---:|---:|---|---|
| `custom_ring_traffic.json` | 6 | 12 | clockwise is faster in the morning and counter-clockwise at night; `n1–n2` closes at minute 4 | the route flips direction; the detour respects entry time |
| `custom_bridge_cut.json` | 6 | 10 | a single bridge between clusters, closed at minute 1 | no path from the left to the right cluster after the closure; entering before the closure is allowed |
| `custom_one_way.json` | 5 | 5 | one-way ring and a dead end | `e → a` is unreachable; `d → e` goes through `d → a → e` |
| `custom_parallel_roads.json` | 4 | 5 | equal time with different distance; period switch | the short road is chosen in the morning, the fast one in the evening |

All four cases are also replayed by the official evaluator in
`tests/test_custom_cases.py`.

## 7. Observations and limitations

1. **Floats in the evaluator.** The evaluator compares `(minutes, km)` without a
   tolerance; floating point accumulation sometimes makes it prefer a longer
   equal-time path. Our search uses `EPS = 1e-9`, so 4 of 15,360 pairs (0.026%)
   differ, but our variant is no worse: same time, fewer kilometres.
2. **`reroute_count`.** For solutions with explicit `edge_ids` the evaluator
   always reports 0 reroutes: the path is fixed. Dynamic replanning must be shown
   separately (`router demo` or participant 3's simulation) — this is also noted
   in `uniform_rules_for_everyone.txt`.
3. **Five cases with +0.93% distance.** `anticipative` sometimes takes a longer
   path to arrive earlier. If the team decides distance matters more, switch to
   `strategy="reactive"` and the metrics match the baseline.
4. **One period per route.** A slot change is modelled by creating a new
   `Router`/`Case.with_period`; weights are constant within a leg.
5. **No waiting or stops.** Arrival time = departure + the sum of edges; this
   matches the evaluator.

## 8. How to reproduce

```bash
# 1. tests (87, ~13 seconds)
python3 -m unittest discover -s tests -v

# 2. full corpus: 1000 cases, report in reports/validation.json
python3 tools/run_validation.py

# 3. a single case: route, solution, metrics, demo
python3 -m router route Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json --from A --to D
python3 -m router demo Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json
python3 tools/make_custom_cases.py
python3 tools/make_figures.py
```
