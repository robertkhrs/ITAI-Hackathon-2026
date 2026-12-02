# How to plug your solution into the visualizer

The visualizer is a single file, [`vizualizator.html`](vizualizator.html). It needs **two inputs**:

1. **Case JSON** — the task instance (city, roads, stations, vans, closures). Usually taken as-is from `benchmarks_v2/cases/*.json`.
2. **Solution JSON** — the output of your algorithm in a strict format.

If your code already solves the problem, you only need to **serialize the result into the Solution JSON format** (see below). The visualizer runs it through the same evaluator as `benchmarks_v2/benchmark.py` and animates the vans.

---

## 1. Solution format (the important part)

```json
{
  "routes": [
    {
      "truck_id": "v0",
      "stops": [
        { "station_id": "s005", "pickup": 6 },
        { "station_id": "s001", "drop": 6 }
      ]
    },
    {
      "truck_id": "v1",
      "stops": [
        { "station_id": "s004", "pickup": 3 },
        { "station_id": "s001", "drop": 3 }
      ]
    }
  ]
}
```

Format rules:

- The root object contains **only** the `"routes"` key.
- `routes` is a list of routes. One route = one van.
- A route contains **only** `"truck_id"` and `"stops"`.
- `truck_id` — a van id from `case.trucks[].id` (e.g. `v0`). Each van appears at most once.
- `stops` — an ordered list of stops. Each stop contains **only**:
  - `"station_id"` — a **station** id from `case.stations[].id` (e.g. `s005`), **not** a node id (`n005`);
  - `"pickup"` — integer ≥ 0 (scooters to pick up); default 0;
  - `"drop"` — integer ≥ 0 (scooters to drop off); default 0;
  - `"edge_ids"` — **optional**: list of road ids giving the exact path to this stop (see §6).
- A missing field means 0. Extra fields are not allowed.

### Execution semantics (how the evaluator replays it)
- A van starts at `truck.start_node_id` with load `truck.initial_load` (always `0` in v2) and capacity `truck.capacity` (always `10` in v2).
- At a stop the order is **drop first, then pickup**: `load = load - drop + pickup`.
- Checks: `drop ≤ current load`; `pickup ≤ available at station + drop`; `load ≤ capacity`.
- Movement is along the road graph (edges only). Edge travel time comes from `edge.travel_minutes[period]`.
- **Returning to a depot is not required** — a route ends at its last stop.
- The goal: by the end every station's `available` reaches `target` (no deficit), all stops are served, and all vans are empty.

---

## 2. Input case format (what you feed in)

```jsonc
{
  "version": 2,
  "id": "easy_morning_s11",
  "period": "morning",              // morning | daytime | evening | night
  "deadline_minutes": 180,          // finish by this minute
  "nodes":   [ { "id": "n000", "x_km": 0.0, "y_km": 0.0 }, ... ],
  "edges":   [ { "id": "n000_n001", "from": "n000", "to": "n001",
                 "distance_km": 0.93,
                 "travel_minutes": { "morning": 2.5, "daytime": 1.85, "evening": 2.68, "night": 1.94 } }, ... ],
  "stations":[ { "id": "s005", "node_id": "n005", "available": 12, "target": 9 }, ... ],
  "trucks":  [ { "id": "v0", "start_node_id": "n007", "capacity": 10, "initial_load": 0 }, ... ],
  "events":  [ { "at_minute": 1, "edge_ids": ["n005_n004", "n004_n005"] }, ... ]  // road closures
}
```

- **A station is not a node.** `station_id` (e.g. `s005`) is linked to a node via `node_id` (e.g. `n005`). In your solution always use `station_id`.
- `edges` are **directed**: the two directions have different `id`s and different `travel_minutes`.
- `events` are closures: at minute `at_minute` the listed roads close (usually both directions are listed). A closed road stays closed until the end.

---

## 3. How to import a solution into the visualizer

1. Open [`vizualizator.html`](vizualizator.html) in a browser.
2. In the **“1 · Benchmark input”** block:
   - **📂 Case JSON** → choose the case file;
   - **🚚 Solution JSON** → choose your solution file.
3. The map rebuilds immediately; the **“2 · Benchmark results”** block shows `Complete`, `Metric 1 · max van time`, `Metric 2 · total distance`, and **“5 · Route sheets”** shows the routes.
4. Press **▶ Start** — vans drive along the roads; on closures the reroute marker (⟳) is shown.

Note: the visualizer does **not** generate a solution by itself — it only shows the Solution JSON you load. So you always need to provide **both** files: a Case JSON and your Solution JSON. The **Solution** badge on the top bar shows the loaded solution file name.

---

## 4. What to change in your code (Python)

Add a function that builds the solution dict from the case and writes it to JSON.

```python
import json

def build_solution(case):
    """Return a dict like {"routes": [{"truck_id": ..., "stops": [...]}, ...]}."""
    routes = []
    # ... your algorithm ...
    # Example: one van picks up 6 at s005 and drops them at s001
    routes.append({
        "truck_id": case["trucks"][0]["id"],
        "stops": [
            {"station_id": "s005", "pickup": 6},
            {"station_id": "s001", "drop": 6},
        ],
    })
    return {"routes": routes}

if __name__ == "__main__":
    with open("benchmarks_v2/cases/easy_morning_s11.json", encoding="utf-8") as f:
        case = json.load(f)
    solution = build_solution(case)
    with open("my_solution.json", "w", encoding="utf-8") as f:
        json.dump(solution, f, ensure_ascii=False, indent=2)
    print("saved my_solution.json")
```

Key points:
- **Only** `{"routes": [...]}`; in each route **only** `truck_id` and `stops`; in each stop **only** `station_id`, `pickup`, `drop` (+ optional `edge_ids`).
- Use **station ids**, not node ids.
- `pickup`/`drop` are integers ≥ 0.

If you already have the solution in memory, just serialize it into this dict.

---

## 5. Verify before importing (mandatory)

Check the solution with the same evaluator the visualizer uses:

```bash
python benchmarks_v2/benchmark.py evaluate benchmarks_v2/cases/easy_morning_s11.json my_solution.json
```

It returns JSON with `unmet_target`, `makespan_minutes`, `distance_km`, `complete` and `routes`. If it raises (`ValueError`), the visualizer will also show it as a red banner. Fix it until `"complete": true`.

Tip: `python benchmarks_v2/benchmark.py solve <case> --output <file>` produces the reference greedy solution as a format sample.

---

## 6. Two path modes: with and without `edge_ids`

The evaluator (and the visualizer) supports two ways to define the path between stops:

- **Without `edge_ids`** — you provide only the stop order and amounts. The path is chosen by the **evaluator's router** (fastest, taking closures into account). The visualizer shows exactly that path.
- **With `edge_ids`** — you provide the actual sequence of roads for the leg up to this stop. The evaluator checks connectivity, timing, and that the road is not closed at entry time. If you list a closed road, the solution is rejected.

```json
{ "station_id": "s001", "drop": 6, "edge_ids": ["n007_n008", "n008_n001"] }
```

If a stop is at the current node, pass an empty list `"edge_ids": []`.

Per `uniform_rules_for_everyone.txt`: for comparing **full solutions** use explicit `edge_ids` on every leg; for comparing **stop plans only** use the mode without `edge_ids` with the evaluator's router. Do not mix the two modes in one table.

---

## 7. Notes

The visualizer never computes a solution on its own — the **▶ Start** button only plays the Solution JSON you loaded. If you want the browser to run your algorithm directly, you can still edit the code: [`vizualizator.html`](vizualizator.html) contains a `solveCase(caseData)` entry point (a reference greedy is included as `greedyV2`). It is no longer wired to any button, so to use it you would call it yourself and pass the result to `evaluateV2`.

---

## 8. Common mistakes

| Symptom / error | Cause | Fix |
|---|---|---|
| `Unknown station: ...` | `station_id` uses a **node** id (`n005`) instead of a **station** id (`s005`) | use `case.stations[].id` |
| `Unknown truck: ...` / `Repeated truck` | wrong `truck_id`, or the same van listed twice | use `case.trucks[].id`, each once |
| `insufficient stock or load at ...` | `drop > current load` or `pickup > available + drop` | drop before pickup; don't pick up more than is available |
| `capacity exceeded` | `load > capacity` (10 in v2) | limit the total load |
| `deadline exceeded` | a van arrives later than `deadline_minutes` | shorten the route / reorder stops |
| `invalid or closed edge ...` | `edge_ids` contains a road closed at that moment, or not from the current node | drop `edge_ids` (let the evaluator route) or provide a detour |
| `path does not reach ...` | `edge_ids` don't reach the station | add the missing edges or remove `edge_ids` |
| Banner “Infeasible solution: …” | the evaluator rejected the solution | read the message; see §8 |
| `complete: false` | remaining deficit / unserved stops / non-empty van | remove the deficit and empty the vans |
| JSON read error | this is a v1 solution (`low_battery`, `collection_required`, `depot`) | use the v2 format (§1) |

---

## 9. Full mini-example

**case** (fragment; `benchmarks_v2/reference/edge_closure_detour.json` is close in spirit): stations `a` (surplus 6), `b` (surplus 6), `d` (deficit 12); vans `v0` start `A`, `v1` start `B`; at minute 1 the road `X_D`/`D_X` closes.

**solution**:

```json
{
  "routes": [
    { "truck_id": "v0", "stops": [ {"station_id": "a", "pickup": 6}, {"station_id": "d", "drop": 6} ] },
    { "truck_id": "v1", "stops": [ {"station_id": "b", "pickup": 6}, {"station_id": "d", "drop": 6} ] }
  ]
}
```

Expected: `complete = true`, `makespan_minutes = 8`, `distance_km = 4.9`, `reroute_count = 1` (van `v0` reroutes via `X_C, C_D`). The visualizer shows the reroute with the ⟳ marker.

---

## 10. Checklist

- [ ] Root object is exactly `{"routes": [...]}`.
- [ ] Each route is exactly `truck_id` + `stops`; each `truck_id` is unique.
- [ ] Stops contain only `station_id` (station id!), `pickup`, `drop`, and optionally `edge_ids`.
- [ ] `pickup`/`drop` are integers ≥ 0; `drop ≤ load`, `pickup ≤ available`, `load ≤ 10`.
- [ ] Each van's time ≤ `deadline_minutes`.
- [ ] `python benchmarks_v2/benchmark.py evaluate <case> <solution>` yields `"complete": true`.
- [ ] The solution file is loaded into the visualizer via **🚚 Solution JSON**, and the numbers in “2 · Benchmark results” match the evaluator output.
