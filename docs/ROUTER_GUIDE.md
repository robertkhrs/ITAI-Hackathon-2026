# Scooter routing module (participant 2)

The module reads the directed weighted road graph from a v2 benchmark, builds
routes between nodes taking the period (traffic) and road closures into account,
returns `edge_ids`, kilometres and minutes (or reports that no path exists), and
replans the remaining route when a road is closed.

Everything the other participants need is the **benchmark input JSON** and a
**stop plan**. The router does not assign stops, does not compute van loads and
does not draw the map — those belong to Robert, participant 3 and participant 4.

```
Benchmakrs/benchmarks_v2/cases/*.json ──┐
                                        ├──> Router ──> RoutePath / RoutePlan
plan.json (stops from the planner) ─────┘                │
                                                          └──> BuildResult
                                                               (solution + metrics)
```

## 1. Quick start

Run from the repository root with Python 3.9+ (tested on 3.14). There are no
external dependencies — only the standard library.

```bash
# short case summary
python3 -m router info Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json --strict --verbose

# a single route
python3 -m router route Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json \
    --from A --to D --depart 2 --json

# attach edge_ids to a stop plan and produce an evaluator-ready solution
python3 -m router sheet CASE.json plan.json --out solution.json --report

# stop-plan-only mode: no edge_ids, the evaluator chooses the path
python3 -m router sheet CASE.json plan.json --out solution-no-edges.json --no-edge-ids

# replay a solution and print the official metrics
python3 -m router simulate CASE.json solution.json --verbose

# closure demo and reroute (defense rehearsal)
python3 -m router demo Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json

# compare Dijkstra and A* by time and number of expanded nodes
python3 -m router bench Benchmakrs/benchmarks_v2/cases/hard_morning_s11.json --all-pairs

# strict evaluator-style validation of an input file
python3 -m router validate CASE.json
```

Example `route` output:

```
A -> D | A_X -> X_C -> C_D
  depart 0 min, arrival 8 min, 8 min, 3.400 km
  algorithm=dijkstra, expanded=4, period=morning
```

Example `demo` output (control case `edge_closure_detour`):

```
planned before the event is known: A -> D | A_X -> X_D        (4 min, 2.0 km)

! closure hit at minute 2 before edge X_D
X -> D | X_C -> C_D                                            (6 min, 2.4 km)

arrived at D at minute 8, travelled 3.400 km, replans 1
...
metric                  expected      router
makespan_minutes               8         8.0
distance_km                  4.9         4.9
unmet_target                   0           0
complete                    True        True
```

## 2. Data contract

### Input

The `benchmarks_v2/README.md` schema is used:

| Field | Meaning |
|---|---|
| `nodes[]` | `id`, optional `x_km`, `y_km` (only needed by A* and plots) |
| `edges[]` | `id`, `from`, `to`, `distance_km`, `travel_minutes.{morning,daytime,evening,night}` |
| `stations[]` | `id`, `node_id`, `available`, `target` |
| `trucks[]` | `id`, `start_node_id`, `capacity`, `initial_load` |
| `events[]` | `at_minute`, `edge_ids[]` — roads close from that minute |
| `period`, `deadline_minutes` | period and slot deadline |

Aliases from the team README are also accepted: `zones` for `stations`, `current`
for `available`, `vans` for `trucks`, `day` for `daytime`, `u`/`v` for
`from`/`to`, `length_km`/`length_m`, etc. Normalisation lives in
`router/model.py`, `Case.load()`.

Rules the module follows exactly like the evaluator:

* a closure is active from `at_minute` **inclusive**
  (`at_minute <= minute + 1e-9`, constant `EPS`);
* roads only close and never reopen;
* if a van has already entered a road before it closes, it finishes the road to
  the next node;
* loading and unloading are instantaneous; at a stop, drop happens before pickup;
* the travel time of an edge is `travel_minutes[period]` and does not depend on
  the time of day within the slot.

### Output: `RoutePath` (one leg)

```python
RoutePath(
    ok=True,                     # False -> see error
    source="A", target="D",
    edge_ids=("A_X", "X_C", "C_D"),
    node_ids=("A", "X", "C", "D"),
    distance_km=3.4,
    minutes=8.0,                 # travel time, no waiting
    depart_minute=0.0,
    arrival_minute=8.0,
    period="morning", algorithm="dijkstra", expanded=4,
    error=None,
)
```

`path.to_dict()` returns a JSON-ready dictionary (numbers rounded to 1e-6).
Every leg also carries `traversals` — the entry and exit minute of every edge
(see `router/algorithms.py`) for animation.

`RoutePlan` is a sequence of legs: `legs`, total `distance_km`, `minutes`,
`arrival_minute`, flag `ok`, and the index of the failed leg `failed_leg`.

### Output: evaluator-ready solution

`build_solution()` produces exactly the format accepted by
`benchmarks_v2/benchmark.py`:

```json
{
  "routes": [
    {"truck_id": "v0", "stops": [
      {"station_id": "a", "pickup": 6, "edge_ids": []},
      {"station_id": "d", "drop": 6, "edge_ids": ["A_X", "X_C", "C_D"]}
    ]},
    {"truck_id": "v1", "stops": []}
  ]
}
```

Rules:

* every van appears exactly once, even with no stops;
* `edge_ids` of a stop is the path from the previous stop (or the start node) to
  this stop; an empty list means "the van is already at this node";
* `edge_ids` contain real case edges valid at entry time, so the evaluator checks
  our route instead of choosing its own;
* metrics in `BuildResult.metrics` come from an independent replay (`simulate`)
  and match the evaluator (covered by tests).

## 3. API

```python
from router import Case, Router, ClosureSchedule, build_solution, simulate

case = Case.load("Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json", strict=True)
router = Router.from_case(case, period="morning", algorithm="dijkstra")

leg = router.route("A", "D", depart_minute=0.0)
assert leg.ok and leg.edge_ids == ("A_X", "X_C", "C_D")
print(leg.minutes, leg.distance_km, leg.arrival_minute)

# several stops in sequence (travel times add up)
plan = router.route_legs(["A", "X", "D"], depart_minute=0.0)
print(plan.arrival_minute, plan.distance_km)

# one-to-many: planner look-ahead over candidate stops
distances = router.route_many("A", ["B", "C", "D"])

# closure while driving: the van is at node X at minute 2
replan = router.replan("X", ["D"], current_minute=2.0, closed=["X_D"])
print(replan.legs[0].edge_ids)        # ('X_C', 'C_D')

# the van already entered a road that just closed: finish it first
after = router.replan_after_edge("X_D", ["B"], entry_minute=2.0, closed=["X_D", "D_X"])
```

Verifying a path built elsewhere:

```python
problems = router.verify(leg)   # [] if the path is connected, open and reaches target
```

Static closures and an arbitrary event schedule:

```python
schedule = ClosureSchedule.from_case(case).with_static(["A_X"])
router = Router(case, schedule=schedule)          # A_X closed from the start
router = Router(case, schedule=ClosureSchedule.at_minute(["X_D"], 5.0))  # closes at minute 5
```

### Building a solution

```python
plan = {"routes": [
    {"truck_id": "v0", "stops": [
        {"station_id": "a", "pickup": 6},
        {"station_id": "d", "drop": 6},
    ]},
    {"truck_id": "v1", "stops": [
        {"station_id": "b", "pickup": 6},
        {"station_id": "d", "drop": 6},
    ]},
]}

result = build_solution(case, plan, strategy="anticipative")
result.solution    # ready for benchmark.py evaluate
result.metrics     # makespan_minutes, distance_km, unmet_target, complete, ...
result.feasible    # no errors and complete == True
result.errors      # human-readable reasons (capacity, deadline, no path, ...)
```

### Planner integration

`planner.py` (Robert) accepts a cost function
`travel_cost(from_node, to_node, departure_minute) -> (minutes, km) | None`.
The router provides it as a ready method:

```python
import planner
from router import Case, Router, build_solution

case = Case.load("Benchmakrs/benchmarks_v2/cases/easy_morning_s11.json", strict=True)
router = Router(case)
plan = planner.plan_routes(case.raw, router.travel_cost)
result = build_solution(case, plan)          # adds edge_ids and computes metrics
```

Verified on 33 cases (24 random + 9 reference): every plan is `complete` after
the evaluator. If the planner changes its signature, only this adapter breaks.

### Strategies

`strategy`:

| Value | Behaviour | When to use |
|---|---|---|
| `anticipative` (default) | every leg is planned against all known events | final submission: never later than reactive and usually shorter |
| `reactive` | drive the naive path and replan from the current node when a road closes | checking evaluator semantics and demonstrating replanning |

`include_edge_ids=False` (CLI: `--no-edge-ids`) removes the field from stops, so
the evaluator chooses the path. This is the "stop plans only" mode from
`uniform_rules_for_everyone.txt`, and a convenient option for the visualizer:
with explicit `edge_ids` there is nothing to reroute, so the ⟳ marker never
appears; without the field the evaluator detours around a closure and shows the
reroute.

In that mode the metrics in `BuildResult.metrics` come from our `simulate`: on
8 of 1000 cases its distance is 0.03–0.84 km lower than the evaluator's because
of a different choice among equally fast paths (float tie-break). `makespan` and
`complete` always match; for the "stop plans only" table use the evaluator's
numbers.

Both strategies on the 1000-case corpus are in `docs/RESULTS.md`.

## 4. How the search works

### Criterion

The router minimises the lexicographic pair **(arrival time, kilometres)** — the
same order as the evaluator (`RoadGraph.path` pushes `(minutes, km)` into the
heap). In other words, it finds the **fastest** path and, on equal time, the
**shortest** one. That is the fixed criterion: "time with traffic; if tied,
fewer kilometres".

![Traffic flips the fastest direction between periods](figures/ring_periods.png)

### Dijkstra (UCS)

The primary algorithm. Labels are `(arrival_minute, distance_km)`, and an edge
`e` relaxes as:

```
arrive' = arrive + e.travel_minutes[period]
km'     = km + e.distance_km
```

An edge is skipped when `schedule.is_closed(e.id, arrive)`. Complexity is
`O((V + E) log V)` with a binary heap and `O(V)` memory.

Correctness with closures: travel times are constant and closures only remove
edges, so leaving earlier is never worse (FIFO). Therefore the label-setting
search over arrival time stays optimal even with time-dependent restrictions.
Waiting at a node does not help and is not modelled.

### A*

The heuristic is `h(v) = euclid(v, target) / v_max`, where `v_max` is the maximum
speed (km/min) among the period's edges. It is admissible and consistent when
coordinates agree with lengths: for every edge `euclid(u, v) <= length_km`. That
condition is checked once when the graph is built (`RoadGraph.geometry_ok`). If
coordinates are missing or contradict lengths (for example, a test graph drawn
by eye), the heuristic is disabled and A* degenerates to Dijkstra — the result
does not change, only the speed.

Measurements on this machine (Python 3.14):

| Case | Pairs | Dijkstra | A* | Expanded nodes | Arrival matches |
|---|---:|---:|---:|---:|---|
| `hard_morning_s11` (64 nodes, 224 edges) | 4096 | 322 ms | 267 ms | 133,056 → 73,375 (1.81×) | 4096/4096 |
| `medium_morning_s11` (24 nodes) | 576 | 25.5 ms | 19.2 ms | 7,176 → 4,434 (1.62×) | 576/576 |
| 60×60 grid (3600 nodes, 14,160 edges) | 200 | 1715 ms | 630 ms | 372,971 → 125,954 (2.96×) | 200/200 |

A* pays off on large maps and when the planner iterates over candidates; by
default Dijkstra is used as the reference mode (and by `reactive`, to mirror the
evaluator exactly).

### A note on floats

The evaluator compares `(minutes, km)` without a tolerance. Because of floating
point accumulation, `7.5200000000000005 > 7.52` sometimes makes it treat a
shorter equal-time path as "later". Our search uses a `1e-9` tolerance and picks
the path with fewer kilometres in such cases. In a sample of 15,360 pairs this
happened 4 times, and every time our path was no worse (same time, fewer km). For
metrics this is a plus, but when comparing paths byte-for-byte with the evaluator
those pairs may differ.

## 5. Closures and replanning

`ClosureSchedule` stores, for every edge, the first minute at which it is closed
(`-inf` — closed from the start). Hence:

```python
schedule.is_closed("X_D", 0.99)   # False
schedule.is_closed("X_D", 1.0)    # True  (event applied when minute + EPS >= 1)
schedule.closed_at(2.0)           # frozenset({'X_D', 'D_X'})
```

The "van is already on the road" scenario:

```python
# the van entered X_D at minute 2; the road closed at minute 3
plan = router.replan_after_edge("X_D", remaining_nodes=["B"], entry_minute=2.0,
                                closed=["X_D", "D_X"])
plan.legs[0].edge_ids   # ('X_D',)  — the edge is completed
plan.legs[1].edge_ids   # ('D_B',)  — the rest starts from the next node
```

The "news arrived, the van is at node X at minute 2" scenario:

```python
plan = router.replan("X", ["D"], current_minute=2.0, closed=["X_D"])
```

The `closed` argument is the simulator's current state: those roads are treated
as closed from the start (statically). Case events keep their own minutes.

![Closure detour on the control case](figures/detour_closure.png)

The `reactive` strategy in `build_solution` works like the evaluator's automatic
mode: at every edge it recomputes the path from the current node with the
closures that have already happened. Therefore its kilometres match the `greedy`
baseline (992 of 1000 cases exactly, 8 slightly lower because of tie-breaks) and
`makespan` is never worse.

`anticipative` (default) knows the event schedule in advance and therefore
sometimes passes before a closure or picks a different detour: on the corpus this
gives 37 cases with lower `makespan` (mean −2.2 min, maximum −4.9 min) and 71
cases with lower distance; 5 cases have slightly more distance (mean +0.15 km,
maximum +0.93%) — the price of earlier arrival.

## 6. Code structure

| File | Responsibility |
|---|---|
| `router/model.py` | `Case`, `Node`, `Edge`, `Station`, `Truck`, `Closure`; loading, aliases, evaluator-style validation, `parse_plan` |
| `router/graph.py` | `RoadGraph`: adjacency indices, period speed bounds, coordinate consistency check |
| `router/schedule.py` | `ClosureSchedule`: events → "edge closed from minute", merging, static closures |
| `router/algorithms.py` | time-dependent Dijkstra and A*, `check_path`, one-to-many |
| `router/engine.py` | `Router`: `route`, `route_many`, `route_legs`, `replan`, `replan_after_edge`, cache, `verify`, `travel_cost` |
| `router/sheet.py` | `build_solution`, `simulate` (independent replay), strategies, summary |
| `router/cli.py` | commands `info`, `route`, `sheet`, `simulate`, `bench`, `demo`, `validate` |
| `tests/` | 87 tests, including evaluator cross-checks and the `planner.py` integration |
| `tools/make_custom_cases.py` | generates custom inputs in `tests/fixtures/` |
| `tools/run_validation.py` | full-corpus run, path and metric cross-checks, report in `reports/` |
| `tools/make_figures.py` | documentation figures (matplotlib, optional) |

### Extending

* **A new criterion (for example, minimum kilometres).** Add a `criterion`
  parameter to `Router.route` and pass different weight pairs to `_search`.
  Important: minimising kilometres under an entry-time restriction makes the
  problem resource-constrained, so simply swapping the components is not enough —
  a dedicated algorithm (Pareto search or MILP) is needed.
* **A new algorithm.** Implement a function with the signature
  `(graph, source, target, period, schedule, depart_minute) -> SearchResult | None`
  and register it in `ALGORITHMS`.
* **Another traffic model.** All weights live in `Edge.travel_minutes`; fill them
  from any source (hourly profile, speed, noise).
* **More events.** `ClosureSchedule` handles any number of events and static
  closures; the input format is the benchmark `events`.

## 7. Checks and reproducibility

```bash
python3 -m unittest discover -s tests -v          # 87 tests, ~13 seconds
python3 tools/run_validation.py                   # 1000 cases, ~19 seconds
python3 tools/make_custom_cases.py                # regenerate fixtures
python3 tools/make_figures.py                     # regenerate docs/figures
```

The tests do not require pytest: they use the standard-library `unittest`.
Files and responsibilities:

| File | What it checks |
|---|---|
| `tests/test_model.py` | loading all 1000 cases, aliases, schema errors, strict validation |
| `tests/test_schedule.py` | `at_minute` boundary, static and merged schedules |
| `tests/test_algorithms.py` | brute-force cross-check, tie-breaks, A* vs Dijkstra, `check_path` |
| `tests/test_engine.py` | legs, cache, static closures, `replan`, `replan_after_edge` |
| `tests/test_sheet.py` | 9 reference cases, `greedy` plan → solution → metrics, capacity/deadline errors, strategies |
| `tests/test_evaluator_equivalence.py` | paths and simulation against `benchmark.py` on a case sample |
| `tests/test_custom_cases.py` | custom inputs: ring, bridge, one-way, parallel roads |
| `tests/test_perf.py` | 3600-node grid, all pairs for a `hard` case |
| `tests/test_cli.py` | CLI commands, exit codes, JSON |
| `tests/test_planner_integration.py` | `planner.plan_routes(case, router.travel_cost)`, visualizer solution format |

## 8. Limitations and agreements

* One period per query. A period change inside a route is not modelled: the
  simulation must create a new `Router`/`Case.with_period()` at the slot boundary.
* No waiting at stops; arrival time = departure time + the sum of edges.
* Parking capacity, charging and multiple trips are not handled here
  (planner and simulation).
* Closures are only added; "reopening" a road via an event is not supported
  (the benchmark has no such events).
* `edge_ids` must be valid at entry time. If the evaluator rejects a path as a
  "closed edge", the path was built without the event — use `Router.route`, not a
  custom heuristic.
* The cache is bounded (`cache_size`, 4096 by default); its key includes the
  schedule version, so event changes never produce stale hits.
* `route_many` always uses Dijkstra (the A* heuristic is for a single target).

## 9. Handover to the team

| Participant | What they get | How to use it |
|---|---|---|
| Robert (planner) | `router.travel_cost` (a ready `travel_cost` for `planner.plan_routes`) | cost out trips between zones with traffic and closures |
| Participant 3 (simulation) | `RoutePlan`, `traversals`, `replan`, `replan_after_edge` | drive vans along edges and replan the remainder on an event |
| Participant 4 (visualization) | `edge_ids`, `traversals` (entry/exit minutes), `node_ids` | draw movement and highlight the detour |
| Participant 5 (benchmarks) | `build_solution(...).solution` + `.metrics` | feed `benchmark.py evaluate` and build the results table |

Branch with the module: `feat/router`. Every check above is reproducible on this
branch.
