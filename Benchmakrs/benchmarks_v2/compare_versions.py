"""Compare pinned ITAI implementations with the shared v2 evaluator."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager, nullcontext
import csv
import gzip
from hashlib import sha256
import io
import json
from math import fsum, isclose
import multiprocessing
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory


SUITE = Path(__file__).resolve().parent
ROOT = SUITE.parents[1]
# Snapshots contain only code used by the benchmark; all use the same v2 inputs.
VERSIONS = {
    "feat/planner": ("f174adbb80a4a90869ee6eb2bbdc9d39cabc295a", ()),
    "feat/router": ("d627212d6d462fc0ce4b0cd40b2ff3627fd61614", ("router",)),
    "feat/simulator": ("e0b64aa4e9d66ad1bac7cf4cb4098333eeffc713", ("router", "simulator")),
    "feat/visualizer-live-demo": ("5fd3ea1ef6221bb52e6ab06ca69299c2b489f28c", ("Vizualizer/live_engine.js",)),
    "main": ("4f52ebd949c5c11ecc5a0b2827427db8803c3556", ("Vizualizer/live_engine.js",)),
}
METRICS = ("complete", "unmet_target", "distance_km", "makespan_minutes")
ALGORITHMS = ("dijkstra", "astar")
MODES = ("reactive", "anticipative")
NODE_DRIVER = r"""
const readline = require('node:readline');
const {LiveSimulation} = require(process.argv[1]);
readline.createInterface({input: process.stdin}).on('line', line => {
    try {
        const {caseData, plan, closure} = JSON.parse(line);
        const run = new LiveSimulation(caseData, plan);
        if (closure) {
            run.advanceTo(closure.at_minute);
            run.closeRoad(closure.edge_ids);
        }
        run.advanceTo(caseData.deadline_minutes);
        const metrics = run.metrics();
        console.log(JSON.stringify({metrics, stock: run.stock,
            solution: metrics.complete ? run.exportSolution() : null,
            journal: closure ? run.log : undefined}));
    } catch (error) {
        console.log(JSON.stringify({error: error.message}));
    }
});
"""


def read_json(path):
    return json.loads(path.read_bytes())


def load_cases(suite, case_id):
    manifest = read_json(suite / "manifest.json")
    entries = manifest["cases"]
    if manifest["version"] != 2 or not (
            len(entries) == len({entry["id"] for entry in entries}) == manifest["total_cases"]):
        raise ValueError("Invalid v2 manifest or duplicate case IDs")
    for entry in entries:
        if case_id is not None and entry["id"] != case_id:
            continue
        payload = (suite / entry["file"]).read_bytes()
        if sha256(payload).hexdigest() != entry["sha256"]:
            raise ValueError(f"Manifest checksum mismatch for {entry['id']}")
        case = json.loads(payload)
        if case["id"] != entry["id"]:
            raise ValueError(f"Manifest ID mismatch for {entry['file']}")
        yield case


def shared_evaluator(suite):
    sys.path.insert(0, str(suite.parents[1]))
    from Benchmakrs.benchmarks_v2 import benchmark
    return benchmark


def explicit_solution(replay):
    routes = []
    for route in replay["routes"]:
        start = 0
        stops = []
        for visit in route["visits"]:
            end = visit["edges_traversed"]
            stops.append({"station_id": visit["station_id"], "pickup": visit["pickup"],
                          "drop": visit["drop"], "edge_ids": route["edge_ids"][start:end]})
            start = end
        routes.append({"truck_id": route["truck_id"], "stops": stops})
    return {"routes": routes}


def assert_metrics(actual, expected):
    for field, value in expected.items():
        result = actual.get(field)
        if field in ("distance_km", "makespan_minutes") and result is not None:
            matches = isclose(result, value, rel_tol=0, abs_tol=1e-8)
        else:
            matches = result == value
        if not matches:
            raise ValueError(f"{field}: expected {value}, got {result}")


def assert_visits(plan, solution):
    def stops_by_truck(value):
        return {
            route["truck_id"]: [(stop["station_id"], stop.get("pickup", 0), stop.get("drop", 0))
                                for stop in route["stops"]]
            for route in value["routes"] if route["stops"]
        }
    if stops_by_truck(plan) != stops_by_truck(solution):
        raise ValueError("Exported stops differ from the planned stops")


@contextmanager
def live_visualizer(source):
    with subprocess.Popen(["node", "-e", NODE_DRIVER, str(source / "Vizualizer/live_engine.js")],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        def run(case, plan, closure=None):
            process.stdin.write(json.dumps({"caseData": case, "plan": plan, "closure": closure}) + "\n")
            process.stdin.flush()
            response = process.stdout.readline()
            if not response:
                raise RuntimeError("Node visualizer returned no result")
            result = json.loads(response)
            if "error" in result:
                raise ValueError(result["error"])
            return result
        yield run
        process.stdin.close()
        if process.wait():
            raise RuntimeError("Node visualizer exited unsuccessfully")


def simulator_output(case, plan, algorithm, mode, closure=None):
    from simulator import Simulator

    sim = Simulator(case, plan, algorithm=algorithm, mode=mode)
    if closure:
        sim.advance_to(closure["at_minute"], include_at=False)
        sim.add_closure(closure["edge_ids"])
    metrics = sim.run()
    return {"solution": sim.solution(), "metrics": metrics, "stock": sim.snapshot()["stock"],
            "error": " | ".join(metrics["errors"]), "journal": sim.journal() if closure else None}


def solve(case, branch, algorithm, mode, visualizer, evaluator):
    if branch == "greedy":
        plan = evaluator.greedy(case)
        if mode == "stops":
            return plan, None
        replay = evaluator.evaluate(case, plan)
        solution = explicit_solution(replay)
        assert_visits(plan, solution)
        return solution, replay

    from planner import plan_routes

    if branch == "feat/router":
        from router import Case, Router, build_solution

        open_router = Router(Case.load({**case, "events": []}), algorithm=algorithm)
        plan = plan_routes(case, lambda start, end, _minute: open_router.travel_cost(start, end))
        build = build_solution(case, plan, algorithm=algorithm, strategy=mode)
        if build.errors:
            raise ValueError(" | ".join(build.errors))
        assert_visits(plan, build.solution)
        return build.solution, build.metrics

    if branch in ("feat/simulator", "final"):
        from simulator import plan_with_router

        plan = plan_with_router(case, algorithm=algorithm)
        result = simulator_output(case, plan, algorithm, mode)
        if result["error"]:
            raise ValueError(result["error"])
    else:
        plan = plan_routes(case)
        if mode == "stops":
            return plan, None
        result = visualizer(case, plan)

    if result["solution"] is not None:
        assert_visits(plan, result["solution"])
    return result["solution"], result["metrics"] | {"final_stock": result["stock"]}


def evaluate_submission(case, solution, mode, evaluator, reported=None):
    if solution is None:
        raise ValueError(f"No exportable solution (deficit {reported['unmet_target']})")
    for route in solution["routes"]:
        for stop in route["stops"]:
            if ("edge_ids" in stop) != (mode != "stops"):
                raise ValueError(f"{mode} mode violated edge_ids requirement at {stop['station_id']}")
    replay = evaluator.evaluate(case, solution)
    if reported is not None:
        fields = (*METRICS, "final_stock")
        assert_metrics(replay, {key: reported[key] for key in fields if key in reported})
    return replay


def variants(branch, final_algorithm):
    if branch == "final":
        return [("reactive", final_algorithm)]
    if branch in ("feat/router", "feat/simulator"):
        return [(mode, algorithm) for mode in MODES for algorithm in ALGORITHMS]
    if branch in ("feat/planner", "greedy"):
        return [("stops", "evaluator")] + ([("reactive", "evaluator")] if branch == "greedy" else [])
    return [("stops", "evaluator"), ("reactive", "demo-dijkstra")]


def check_live(suite, branch, visualizer, evaluator, final_algorithm):
    name = "edge_closure_detour"
    case = read_json(suite / "cases" / f"{name}.json")
    reference = read_json(suite / "reference" / f"{name}.json")
    plan, closure = reference["solution"], case["events"][0]
    open_case = {**case, "events": []}
    algorithms = (final_algorithm,) if branch == "final" else (
        ALGORITHMS if branch == "feat/simulator" else ("demo-dijkstra",)
    )
    checks = []
    for algorithm in algorithms:
        if visualizer:
            run = visualizer(open_case, plan, closure)
        else:
            run = simulator_output(open_case, plan, algorithm, "reactive", closure)
        expected = reference["expected"]
        assert_metrics(run["metrics"], expected)
        assert_visits(plan, run["solution"])
        replay = evaluate_submission(case, run["solution"], "reactive", evaluator,
                                     {**run["metrics"], "final_stock": run["stock"]})
        reroutes = [entry for entry in run["journal"] if entry["type"] == "reroute"]
        if [(e["truck_id"], e["at_minute"], e.get("new_route", e.get("new_edge_ids")))
                for e in reroutes] != [("v0", 2, ["X_C", "C_D"])]:
            raise ValueError(f"Unexpected reroute in {branch}/{algorithm}: {reroutes}")
        checks.append({"branch": branch, "algorithm": algorithm, "closure": closure,
                       "reroutes": reroutes, "metrics": replay})
    return checks


def run_branch(branch, source, suite, output, case_id, final_algorithm):
    if source:
        sys.path.insert(0, str(source))
    if branch == "final" and final_algorithm is None:
        from simulator import DEFAULT_ALGORITHM

        final_algorithm = DEFAULT_ALGORITHM
    evaluator = shared_evaluator(suite)
    live = branch in ("main", "feat/visualizer-live-demo")
    filename = branch.replace("/", "_")
    commit = VERSIONS[branch][0] if branch in VERSIONS else None
    if branch == "final":
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source,
                                  capture_output=True, text=True, check=False)
        if revision.returncode == 0:
            commit = revision.stdout.strip()
    rows = []
    with (live_visualizer(source) if live else nullcontext()) as visualizer, \
            gzip.open(output / f"{filename}.jsonl.gz", "wt", encoding="utf-8") as details:
        for case in load_cases(suite, case_id):
            for mode, algorithm in variants(branch, final_algorithm):
                row = {"branch": branch, "commit": commit,
                       "mode": mode, "algorithm": algorithm, "case_id": case["id"],
                       "difficulty": case["difficulty"], "period": case["period"]}
                record = {}
                try:
                    solution, reported = solve(case, branch, algorithm, mode, visualizer, evaluator)
                    record.update(solution=solution, reported=reported)
                    replay = evaluate_submission(case, solution, mode, evaluator, reported)
                    row.update({field: replay[field] for field in METRICS})
                    record["replay"] = replay
                except (KeyError, TypeError, ValueError) as error:
                    row.update(complete=False, error=str(error))
                finally:
                    evaluator.RoadGraph.path.cache_clear()
                details.write(json.dumps(row | record, ensure_ascii=False) + "\n")
                rows.append(row)
        checks = []
        if live or branch in ("feat/simulator", "final"):
            checks = check_live(suite, branch, visualizer, evaluator, final_algorithm)
    return rows, checks


def snapshot_sources(destination, supplied):
    for branch, (commit, extra) in VERSIONS.items():
        label = branch.replace("/", "_")
        if supplied:
            source = supplied / label
        else:
            source = destination / label
            source.mkdir()
            archive = subprocess.check_output(["git", "archive", commit, "planner.py", *extra], cwd=ROOT)
            with tarfile.open(fileobj=io.BytesIO(archive)) as files:
                files.extractall(source, filter="data")
        yield branch, source


def summarize(rows):
    groups = {}
    for row in rows:
        groups.setdefault((row["mode"], row["branch"], row["algorithm"]), []).append(row)
    summary = []
    for (mode, branch, algorithm), group in groups.items():
        complete = [row for row in group if row["complete"]]
        summary.append({"mode": mode, "branch": branch, "algorithm": algorithm,
                        "cases": len(group), "complete": len(complete),
                        "errors": sum("error" in row for row in group),
                        **{metric: round(fsum(row[metric] for row in complete), 8)
                           for metric in ("distance_km", "makespan_minutes")}})
    return sorted(summary, key=lambda row: (row["mode"], -row["complete"], row["errors"],
                                            row["distance_km"], row["makespan_minutes"]))


def winners(results):
    def score(row):
        return row["distance_km"], row["makespan_minutes"]

    by_mode = {}
    for mode in ("stops", *MODES):
        eligible = [row for row in results if row["mode"] == mode and row["branch"] != "greedy"
                    and row["complete"] == row["cases"] and not row["errors"]]
        best_score = min(map(score, eligible), default=None)
        by_mode[mode] = [row for row in eligible if score(row) == best_score]
    return by_mode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--suite", type=Path, default=SUITE, help="v2 suite directory in a repository checkout")
    parser.add_argument("--snapshots", type=Path, help="use local copies of the pinned snapshots")
    parser.add_argument("--final", action="store_true", help="compare the current Python demo with greedy")
    parser.add_argument("--algorithm", choices=ALGORITHMS, help="override the routing algorithm for --final")
    parser.add_argument("--case", help="run one manifest case for a quick check")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if args.algorithm and not args.final:
        parser.error("--algorithm requires --final")
    suite, output = args.suite.resolve(), args.output.resolve()
    if args.case and not any(load_cases(suite, args.case)):
        parser.error(f"unknown manifest case: {args.case}")
    evaluator = shared_evaluator(suite)
    controls = {}
    for path in sorted((suite / "reference").glob("*.json")):
        reference = read_json(path)
        replay = evaluator.evaluate(read_json(suite / "cases" / path.name), reference["solution"])
        assert_metrics(replay, reference["expected"])
        controls[path.stem] = {field: replay[field] for field in reference["expected"]}
    output.mkdir(parents=True, exist_ok=True)
    rows, checks = [], []
    supplied = args.snapshots.resolve() if args.snapshots else None
    with TemporaryDirectory() as temp, ProcessPoolExecutor(
            max_workers=args.jobs, mp_context=multiprocessing.get_context("spawn"),
            max_tasks_per_child=1) as pool:
        sources = [("final", ROOT)] if args.final else list(snapshot_sources(Path(temp), supplied))
        sources.append(("greedy", None))
        tasks = [pool.submit(run_branch, branch, source, suite, output, args.case, args.algorithm)
                 for branch, source in sources]
        for (branch, _), task in zip(sources, tasks):
            branch_rows, branch_checks = task.result()
            rows.extend(branch_rows)
            checks.extend(branch_checks)
            print(f"{branch}: {sum(row['complete'] for row in branch_rows)}/{len(branch_rows)} complete", flush=True)
    fields = ("branch", "commit", "mode", "algorithm", "case_id", "difficulty", "period", *METRICS, "error")
    with (output / "cases.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    results = summarize(rows)
    summary = {"manifest_sha256": sha256((suite / "manifest.json").read_bytes()).hexdigest(),
               "evaluator_sha256": sha256((suite / "benchmark.py").read_bytes()).hexdigest(),
               "controls": controls, "live_checks": checks, "results": results,
               "winners": winners(results)}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Results written to {output}")
    return int(any("error" in row for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
