# Role 4: visualizer and live demo

This change connects the existing planner's stops to the supplied map and adds live road closures, before/after route history, actual-path export, and a single-file offline demo. The underlying map comes from the team's original `vizualizator.html`; it is not original work by participant 4.

The main branch used for this change does not contain the separate routing and simulation modules. The demo therefore explicitly identifies its built-in Demo Dijkstra router and demonstration runtime. Both can be replaced through the adapters below.

## Run without installation

Open `role4_demo.html` in a normal browser. No internet connection, server, or Python installation is needed for the presentation. The file embeds the current HTML, JavaScript modules, and demo inputs.

For development, open `vizualizator.html` with `live_engine.js` and `demo_data.js` alongside it. The build regenerates the embedded stop plans using `planner.py`:

```bash
python3 Vizualizer/build_demo.py
```

## Presentation script: 60–90 seconds

1. Select **Small · 2 vans**. Stations A and B have six surplus scooters each, and D needs 12. The case contains 150 scooters and two initially empty vans with capacity 10. Instant loading at t=0 appears in the log.
2. Show the assignments: `v0: a → d`, `v1: b → d`. Each van carries six scooters. Before the closure, the forecast is four minutes and 3.5 km; v0 plans to use X–D.
3. Click **Step +1 min**, then click the X–D road on the map. The closure takes effect at the current time and preserves cargo and completed actions.
4. Click **Step +1 min** again. At t=2, v0 reaches X. The log shows `X_D ⇒ X_C → C_D`, and the map shows the detour and dashed previous remaining path. Its load stays 6/10.
5. Click **Start**, or step six more times. v1 delivers six scooters at t=3; v0 delivers six at t=8. Final result: Complete yes, zero deficit, empty vans, eight minutes, 4.90 km, and one reroute.
6. Click **Download result** to export the case, actual `edge_ids`, metrics, and event log. Solution export requires a complete solution; it does not silently truncate unfinished journeys.

The **Scenario** selector starts a fresh manual run. **Scheduled demo** reloads the selected scenario with its benchmark closures. **Manual demo** removes those scheduled events, and **Reset** restarts the current mode.

| Scenario | Manual road to click at t=1 | Reroute | Final time | Distance |
|---|---|---|---:|---:|
| Small (`edge_closure_detour`) | X–D | `v0` at t=2.00 | 8.00 min | 4.90 km |
| Medium (`medium_evening_s98`) | n006–n007 | `v2` at t=2.54 | 56.12 min | 48.77 km |
| Hard (`hard_evening_s45`) | n050–n051 | `v2` at t=2.10 | 107.51 min | 142.99 km |

Clicking a road during a live run closes both directions at the current time. If a van occupies either direction, the road stays open and the demo shows which van is on it. If a scheduled benchmark event closes an occupied edge, the van finishes that traversal and routes from the next node.

Until execution finishes, the metrics card is a forecast using only known closures. Actual current deficit and travelled distance appear above the event log. Future scheduled closures do not influence this forecast. Final metrics replace the forecast when the run finishes.

## Load team inputs

Load Case JSON, then Solution JSON in the Benchmark input block. **Run JSON live** executes the supplied stops through the selected adapter. It computes paths during execution and does not replay input `edge_ids`.

**Verify JSON** uses the original evaluator/replay mode, preserving explicit `edge_ids`. Where paths are omitted, this mode uses the evaluator's router. For full-solution comparisons, export the actual live paths and evaluate all legs with explicit edges.

## Connect the team router

Define `window.teamRouter` in a script after `live_engine.js` and before starting a live run:

```js
window.teamRouter = {
  name: "Team router · algorithm name",
  path({caseData, source, target, closed, departure_minute}) {
    // closed is a Set of closed edge IDs.
    // caseData.events is empty: future closures are not exposed.
    // Return {edge_ids: [...]} or null if no path exists.
    return myTeamRouter(source, target, caseData, closed, departure_minute);
  }
};
```

Replace `myTeamRouter` with the actual implementation. Disconnected paths, closed edges, and paths ending at the wrong node are rejected. The adapter is synchronous; a Python or asynchronous API implementation needs an additional bridge. Router calls used to calculate forecasts should not mutate simulation state.

The built-in adapter implements Dijkstra on the directed graph. It minimizes travel time for the current period, breaking ties by distance, and recalculates at reached junctions. It does not call the visualizer's `fastestPath` or the Python evaluator. Minimizing each leg's travel time does not guarantee minimum total fleet distance.

## Connect the team simulator

`window.teamSimulation` can replace `ScooterLive.LiveSimulation`. Its constructor accepts `(caseData, solution, router)`. Required properties are `time`, `states`, `stock`, `log`, `closed`, `closures`, and `finished`. Required methods are `advanceTo(t)`, `closeRoad(edgeIds)`, `forecast()`, `metrics()`, `exportCase()`, and `exportSolution()`. State formats are documented by `live_engine.js`.

The demonstration runtime preserves completed stops, travelled edges, and cargo. A scheduled closure at a junction applies before the next departure. If no path exists, the van remains at the reached node, retains its cargo, and reports an incomplete result. Global reassignment between vans is outside this runtime's scope.

## Reproduce verification

Run from the repository root:

```bash
node Vizualizer/tests/test_live_engine.cjs
python3 -m unittest discover -s Benchmakrs/benchmarks_v2 -p 'test_*.py' -v
python3 Vizualizer/tests/check_corpus.py
python3 Vizualizer/export_run.py ~/Downloads/role4-run.json --output work/demo-run
python3 Benchmakrs/benchmarks_v2/benchmark.py evaluate work/demo-run/case.json work/demo-run/solution.json
```

Verification passed: 15 live-runtime tests, 12 existing benchmark tests, and all 1000 published cases using stops generated by `planner.py`. Every case completed. Live metrics, final stocks, and exported explicit paths matched the shared evaluator with zero discrepancies. This is a compatibility check, not an algorithm-performance comparison for participant 5.

The nine reference cases cover closures at junctions and during traversal, parallel vans, capacity, repeated trips, and traffic weights. Manual closure tests verify preservation of time, completed actions, active edges, and cargo. Invalid quantities, zero-time manual closures, invalid router paths, and incomplete solution export are rejected.

`export_run.py` validates the downloaded bundle and writes separate Case, Solution, and Metrics JSON files. The exported case contains events that actually occurred, including manual closures. Evaluate a manual run with this exported case, rather than an original case lacking those events. The evaluator does not reconstruct `reroute_count` from explicit paths; actual reroutes remain in the bundle's event log.

`demo/verified_run` contains a browser-exported run accepted by the evaluator: eight minutes, 4.9 km, Complete true, and zero remaining deficit. `demo/solution.json` was generated by the existing `planner.py`.

## Explain the contribution

“My contribution connects the team's output to the supplied visualizer and prepares the live demonstration. I added runtime closure injection without resetting time, before/after route history, node and stock labels, actual-edge export, and verification against the shared evaluator. We reused the original map. The routing and simulation modules connect through adapters; this version explicitly runs the Demo Dijkstra adapter.”

Strengths: offline operation, reproducible presentation, visible cargo and preserved history, verifiable paths. Limitations: a simplified road graph, instantaneous station actions, synchronous adapters, and no global reassignment after a zone becomes unreachable. Future work: final team module integration, a shared event-stream format, an asynchronous Python bridge, and real road data.

## Review and merge

All role 4 changes are contained in `Vizualizer/`, on `feat/visualizer-live-demo`. Follow the team agreement: open a PR into main and obtain another contributor's approval before merging. Do not overwrite newer planner, router, or simulator work with files from an older project archive.
