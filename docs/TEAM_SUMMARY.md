# Participant 2 router — short summary for the team

Branch: `feat/router` (pushed, not merged). Code, tests, custom inputs and a
full-corpus check are ready. Below: what is done, how to verify it in two
minutes, and what needs confirmation before merging into `main`.

## What is ready

| Artifact | Where |
|---|---|
| Router (Dijkstra/UCS + A*, traffic, closures, replan) | `router/` |
| Evaluator-ready solution with `edge_ids` and independent metric replay | `router/sheet.py` |
| CLI for demos and debugging | `python3 -m router …` |
| 87 tests, including evaluator cross-checks and the `planner.py` integration | `tests/`, `python3 -m unittest discover -s tests` |
| Full 1000-case run and report | `tools/run_validation.py`, `reports/validation.json` |
| Custom inputs (ring, bridge, one-way, parallel roads) | `tests/fixtures/` |
| Guide and results | `docs/ROUTER_GUIDE.md`, `docs/RESULTS.md` |

## Verify in two minutes

```bash
cd <repo>
python3 -m unittest discover -s tests -q          # expected: 87 tests, OK, ~13 s
python3 -m router demo Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json
```

The demo should show: plan `A_X → X_D` (4 min) → `X_D` closes at minute 1 →
replan `X_C → C_D` → arrival at 8 minutes, 3.4 km for the first van, and the
overall `8 min / 4.9 km`, as in the control README.

Full corpus (~19 s):

```bash
python3 tools/run_validation.py
# 1000/1000 complete, 0 errors, 0 metric and path mismatches with the evaluator
```

## Contract with the other modules

**Input** — the v2 benchmark JSON as is (`nodes`, `edges` with `travel_minutes`
per period, `stations`/`available`/`target`, `trucks`/`start_node_id`,
`events`/`at_minute`/`edge_ids`, `period`, `deadline_minutes`). Aliases are
supported (`zones`, `current`, `vans`, `day`), but the official names are the
default.

**Output per leg** — `RoutePath`: `edge_ids`, `node_ids`, `distance_km`,
`minutes`, `depart_minute`, `arrival_minute`, `traversals` (entry/exit time per
edge), or `ok=False` and `error` ("no path"). `traversals` go to participant 4
for animation.

**Evaluator output** — `build_solution(...).solution`:

```json
{"routes": [{"truck_id": "v0", "stops": [
  {"station_id": "a", "pickup": 6, "edge_ids": []},
  {"station_id": "d", "drop": 6, "edge_ids": ["A_X", "X_C", "C_D"]}
]}]}
```

`edge_ids` of a stop is the path from the previous stop (or the start); an empty
list means the van is already at this node. Every van is present, even with an
empty `stops` list.

**Replanning** — `router.replan(node, remaining_stops, current_minute,
closed=[...])` and `router.replan_after_edge(edge_id, remaining_stops,
entry_minute)`: the latter covers the "already entered a closing road — finish it
to the next node" rule.

## Key decisions (please confirm)

1. **Search criterion:** minimise arrival time; on a tie, minimise kilometres.
   This is exactly the evaluator's order `(minutes, km)`. We state it at the
   defense as "fastest path with traffic; if tied, shorter".
2. **Closures:** an edge is closed from `at_minute` inclusive
   (`minute + 1e-9 >= at_minute`), as in `benchmark.py`. An edge already entered
   is completed.
3. **`edge_ids` on every stop** (an empty list when already at the node), as in
   the benchmark README. The evaluator then checks our path instead of choosing
   its own.
4. **Two solution-building strategies.** `anticipative` (default) knows the
   closure schedule in advance; `reactive` drives the naive path and replans from
   the current node — exactly the evaluator's automatic mode. For the comparison
   with `greedy` we use `reactive` (metrics match); for the final submission,
   `anticipative` (never later and usually shorter).
5. **We compute metrics ourselves** (`simulate`) and cross-check them with the
   official evaluator; no mismatches on 1000 cases.
6. **`reroute_count = 0` with explicit `edge_ids`** is not a bug: the path is
   fixed. Dynamic replanning is shown by a separate demo.

## Results (brief)

* 1000/1000 cases `complete`, 0 errors, 0 path and metric mismatches with
  `benchmark.py`; 9/9 reference cases match `expected`.
* `anticipative` versus `baseline.csv` (same stop plans): 71 cases with shorter
  distance, 37 with lower `makespan` (mean −2.2 min), 5 cases with +0.93%
  distance, 0 cases with worse `makespan`. −86.9 km over the corpus.
* `reactive` reproduces the baseline: 992/1000 to the kilometre, 0 worse.
* A*: same arrival time, fewer expansions (2.96× on a 3600-node grid). Dijkstra
  is the default; A* is enabled with `algorithm="astar"`.
* Building a solution: 3.0 ms mean per case (p95 7.9 ms).

## What we need from each participant

* **Robert:** `planner.py` already has the integration point — pass
  `planner.plan_routes(case, router.travel_cost)` and the planner will cost trips
  with traffic and closures. Verified on 33 cases: all plans `complete`.
  `route_many` is available if you need to iterate over candidates.
* **Participant 3:** use `replan` / `replan_after_edge`; `traversals` already
  contain entry/exit minutes to drive the van along edges.
* **Participant 4:** the solution has `edge_ids` and `traversals`; for the map use
  `node_ids` and `traversals`. To make the visualizer show a reroute (⟳), build
  the solution without `edge_ids`:
  `python3 -m router sheet <case> plan.json --no-edge-ids`. Console demo:
  `python3 -m router demo <case>`.
* **Participant 5:** use `build_solution(...).solution` and
  `build_solution(...).metrics`; for the `greedy` table use
  `strategy="reactive"`, for the final one `strategy="anticipative"`. For the
  "stop plans only" table use `--no-edge-ids`, but take metrics from the
  evaluator (in 8/1000 cases our `simulate` shows 0.03–0.84 km less because of
  the tie-break). Full run: `tools/run_validation.py` (writes
  `reports/validation.json`).

## Limitations (intentional)

One period per route (a slot change means a new `Router`), no waiting or stops,
no parking capacity or charging, closures are only added. This matches the
simplifications from the slides and the evaluator's logic.

## Questions to validate

1. Do we keep the "time, then km" criterion? If a single "km + time" score is
   needed, its formula must be agreed before the run (there is none in
   `uniform_rules`).
2. Is `strategy="anticipative"` as the default acceptable, given the 5 cases with
   +0.93% distance? The alternative is `reactive` (baseline one-to-one).
3. Do we confirm that `edge_ids` are passed on every leg, including empty lists
   when already at the node?
4. Should `node_ids`/`station_id` be added to the report for the visualizer, or
   are `traversals` enough for participant 4?
5. Do we merge `feat/router` through a PR after your review? Do the file names
   (`router/`, `tests/`, `tools/`, `docs/`) conflict with your plans?

Code and numbers: `docs/ROUTER_GUIDE.md` (guide), `docs/RESULTS.md` (full
results), `reports/validation.json` (per-case data).
