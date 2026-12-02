"""Check simulator runs with the v2 evaluator and save one row per case."""

import argparse
import csv
import json
from math import isclose
from pathlib import Path
from time import perf_counter

from Benchmakrs.benchmarks_v2.benchmark import evaluate
from simulator import Simulator, plan_with_router

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "Benchmakrs" / "benchmarks_v2"
FIELDS = ("case_id", "difficulty", "complete", "distance_km", "makespan_minutes",
          "unmet_target", "reroute_count", "runtime_ms", "error")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_replay(sim, metrics):
    replay = evaluate(sim.case_for_replay(), sim.solution())
    state = sim.snapshot()
    if replay["final_stock"] != state["stock"] or replay["unmet_target"] != metrics["unmet_target"]:
        raise ValueError("Evaluator stock or deficit differs")
    for route in replay["routes"]:
        van = state["trucks"][route["truck_id"]]
        journal_edges = van["traveled_edge_ids"]
        if route["edge_ids"] != journal_edges[:len(route["edge_ids"])]:
            raise ValueError(f"{route['truck_id']}: evaluator path differs")
        if route["load"] != van["load"]:
            raise ValueError(f"{route['truck_id']}: evaluator load differs")
    # A failed leg can end between stations. Only served stops fit in v2.
    if not metrics["errors"]:
        if replay["complete"] != metrics["complete"]:
            raise ValueError("Evaluator completion differs")
        for field in ("distance_km", "makespan_minutes"):
            if not isclose(replay[field], metrics[field], rel_tol=0, abs_tol=1e-8):
                raise ValueError(f"Evaluator {field} differs")


def run_case(item, mode):
    row = {"case_id": item["id"], "difficulty": item["difficulty"], "complete": False}
    expected = None
    case = read(BENCHMARK / item["file"])
    if item["difficulty"] == "edge":
        reference = read(BENCHMARK / "reference" / f"{item['id']}.json")
        plan = reference["solution"]
        expected = reference["expected"] if mode == "reactive" else None
    start = perf_counter()
    try:
        if item["difficulty"] != "edge":
            plan = plan_with_router(case)
        sim = Simulator(case, plan, mode=mode)
        metrics = sim.run()
        row.update({field: metrics[field] for field in FIELDS if field in metrics})
        row["error"] = " | ".join(metrics["errors"])
    except (ValueError, KeyError, TypeError) as error:
        row["error"] = str(error)
        return row, True
    finally:
        row["runtime_ms"] = round((perf_counter() - start) * 1000, 3)

    try:
        check_replay(sim, metrics)
        if expected:
            for field, value in expected.items():
                actual = metrics[field]
                same = actual == value
                if type(value) is not bool and type(actual) is not bool:
                    same = isclose(actual, value, rel_tol=0, abs_tol=1e-8)
                if not same:
                    raise ValueError(f"Reference {field}: expected {value}, got {actual}")
    except (ValueError, KeyError, TypeError) as error:
        row["error"] = " | ".join(filter(None, (row["error"], str(error))))
        return row, True
    return row, False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "reports" / "simulator_benchmark.csv")
    parser.add_argument("--mode", choices=("reactive", "anticipative"), default="reactive")
    parser.add_argument("--difficulty", choices=("edge", "easy", "medium", "hard"))
    args = parser.parse_args()
    manifest = read(BENCHMARK / "manifest.json")
    cases = [item for item in manifest["cases"]
             if not args.difficulty or item["difficulty"] == args.difficulty]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    failures = completed = 0
    with args.out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for index, item in enumerate(cases, 1):
            row, failed = run_case(item, args.mode)
            writer.writerow(row)
            failures += failed
            completed += row["complete"]
            if index % 100 == 0:
                stream.flush()
                print(f"Checked {index}/{len(cases)} cases", flush=True)
    print(f"{completed}/{len(cases)} complete, {failures} verification failures. Saved {args.out}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
