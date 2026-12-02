# Scooter simulator

The planner gives each van a list of stops and scooter amounts. The Router
finds roads between stops. The simulator drives all vans on one virtual clock.
It can pause, take a new road closure, and continue from the same state.
The module uses the Python standard library and the team code.

## Run from the project root

```powershell
python -m simulator run Benchmakrs/benchmarks_v2/cases/easy_morning_s11.json --out-dir "$env:TEMP/itai-run"
python -m simulator demo --out-dir "$env:TEMP/itai-demo"
python Benchmakrs/benchmarks_v2/benchmark.py evaluate "$env:TEMP/itai-demo/case.json" "$env:TEMP/itai-demo/solution.json"
```

`run` uses the team planner by default. Pass `--plan plan.json` to read a stop
plan instead. The simulator accepts `--algorithm dijkstra` (default) or
`--algorithm astar`. Use `--mode anticipative` to let the Router see closures
that are in the input case. In the default `reactive` mode it sees only roads
that have already closed. New closures sent through the API are reported at
their event time in both modes.

The demo starts from the reference stop plan with an empty closure list. At
minute 1, `v0` is on `A_X` with six scooters. The demo sends a closure for
`X_D` and `D_X`. At minute 2, the van arrives at `X` and changes its path to
`X_C`, `C_D`. The two vans finish in 8 minutes with a total of 4.9 km and
zero scooters missing from the target. The event log contains one reroute.
With the same closure given to the anticipative Router at the start, it
chooses the detour before driving and records zero reroutes.

## Python API

```python
import json
from pathlib import Path

from simulator import Simulator, plan_with_router

path = Path("Benchmakrs/benchmarks_v2/cases/easy_morning_s11.json")
case = json.loads(path.read_text(encoding="utf-8"))
plan = plan_with_router(case)
sim = Simulator(case, plan, mode="reactive", algorithm="dijkstra")

for event in sim.step():
    print(event)
print(sim.snapshot()["trucks"])
print(sim.run())

Path("solution.json").write_text(json.dumps(sim.solution()), encoding="utf-8")
```

`plan_with_router` calls `planner.plan_routes` with costs from
`Router.travel_cost`. Planner costs use the open road graph for the case period.
If you already have a plan, pass it directly to `Simulator`. Use v2 stop
lists or the truck-to-stops map accepted by `router.parse_plan`.
When a stop gives `edge_ids`, the simulator checks that the path connects
the start node to the stop. A reported closure can still change that path.

| Method or property | What it gives you |
|---|---|
| `step()` | Apply the next time with an event and return its log entries, or return an empty list if all vans are done. |
| `advance_to(minute)` | Apply events through this minute and return new log entries. |
| `advance_to(minute, include_at=False)` | Pause at a minute before events at that time. |
| `add_closure(edge_ids, at_minute=None)` | Queue a closure for the current minute or a later minute. |
| `run()` | Run until each van finishes or fails, then return metrics. |
| `done` | All vans have finished or failed. |
| `snapshot()` | Get a JSON-ready copy of the current simulation state. |
| `journal(start=0)` | Get log entries from an index in the event list. |
| `metrics()` | Get the time, distance, deficit, completion, reroute count and errors. |
| `solution()` | Get strict v2 Solution JSON data for served stops, with all `edge_ids`. |
| `case_for_replay()` | Get a copy of the input case with the new closures added. |

To insert a closure at the same time as a new road entry, pause with
`include_at=False`, add the closure, then call `advance_to(minute)` again.
If a van already entered one of those roads at that time, `add_closure`
raises `ValueError`. This keeps the live run and v2 replay in the same order.
The v2 closure time must be greater than zero and before the deadline.

## Event order and road changes

1. Two heaps hold the next van actions and road closures. The simulator jumps
   to the earliest time. Closures come first at the same time. Vans with
   equal times act in truck ID order, as in the v2 evaluator.
2. A van at a node serves its stop or enters the first road on its path.
   The simulator uses the edge travel time for the case period to set the
   arrival event. Other vans can move or serve stops in that time.
3. If a closure cuts a future edge of the current leg, the van keeps driving
   until it reaches the next node. At that node, the simulator asks
   `Router.replan` for a new path to the same stop. The in-progress edge,
   load, completed stops and traveled roads are kept.
4. The simulator checks a stop before it moves any scooters. It drops
   scooters first, then picks them up. It checks the total stock in vans
   and at stations after every transfer.
5. If there is no path, the next edge would arrive too late, or a stop
   breaks a stock or capacity rule, the van stops with an error. The other
   vans continue.

`reroute_count` counts new paths installed after an active path is cut.
A search with no path still adds a `reroute` event with `new_route: null`.
An edge that closes after entry can still be finished. If the rest of the
path is open, it stays in use.

`distance_km` counts completed edges. `makespan_minutes` is the latest
finish or failure time at the end of a run. `unmet_target` is the total
number of scooters below station targets. `complete` is true when all
stops are served, all vans are empty, and there is no shortage or van error.

## Visualizer

Open `Vizualizer/vizualizator.html` and load `case.json` and
`solution.json` from the run directory. The supplied HTML replays the
explicit paths. The actual reroute count and old and new paths are in the
separate `trace.json` file. The HTML only adds its reroute marker when it
finds the path itself, so the marker is absent for this explicit-path replay.

For a live view, call `snapshot()` after stepping or moving the clock.
Draw a van at `node_id` or use `traversal.from_node`, `to_node` and
`progress` to place it between nodes. Use `stock` for station counts and
`closed_edge_ids` to draw closures. Get fresh events with
`journal(previous_snapshot["journal_size"])`. The log has an `at_minute`
and a `type` on each record. It records `route`, `edge_departure`,
`edge_arrival`, `pickup`, `drop`, `stop`, `road_closure`, `reroute`,
and `finish`. A `reroute` record contains `old_route` and `new_route`.

## Test and measure

```powershell
python -m unittest tests.test_simulator -v
python -m unittest discover -s tests -q
python -m tools.run_simulator_benchmark
python -m tools.run_simulator_benchmark --mode anticipative --difficulty edge --out "$env:TEMP/itai-anticipative.csv"
```

The benchmark runs the nine reference plans and the team planner on all
991 other cases. After simulation, `benchmark.evaluate` checks the
exported paths, stock and metrics. It reads a copy of the case with any new
closures. With explicit paths, the evaluator counts zero reroutes. The
CSV uses the simulator's count. The default output is
`reports/simulator_benchmark.csv`. The runtime covers planning and
simulation for normal cases and simulation for reference plans. It excludes
the evaluator.

| Reactive cases | Complete | Mean km | Mean makespan (min) | Actual reroutes |
|---|---:|---:|---:|---:|
| Easy | 331/331 | 15.10 | 22.83 | 25 |
| Medium | 330/330 | 51.37 | 57.61 | 9 |
| Hard | 330/330 | 133.47 | 104.16 | 11 |
| Reference | 9/9 | 3.18 | 6.22 | 2 |

All 1,000 cases had zero unmet scooters and passed the independent replay.
The nine reference plans also completed in anticipative mode with zero
reroutes. On a Windows checkout with CRLF line endings, the benchmark's
SHA-256 test can fail on the raw files. The original hashes match after
the case files are read with LF line endings.

## Limits

Closures stay in place until the end of the run. The simulator keeps the
stop order and amounts from the planner. It can change roads within a leg.
The v2 Solution format can only store roads that end at a served stop.
For a failed leg, any travel since the last served stop remains in the
trace and simulator metrics.

## Short defense script

My part is the scooter simulator. The planner tells each van where to stop
and how many scooters to move. The Router finds a path. My simulator drives
all the vans on one virtual clock. It drops scooters before picking them up
and checks the load and station stock.

At minute one, van zero is already on the road from A to X. It carries six
scooters. I close the next road. The van finishes the road it is on. At
node X, it gets a new path through C and keeps the same six scooters.
The last van finishes at minute eight. The vans travel 4.9 kilometres in
total and reach all station targets. The log shows one reroute.

I export the roads that the vans used and check them with the official
benchmark. All one thousand cases were complete in our test run.
