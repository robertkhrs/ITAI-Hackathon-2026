"""Full-corpus validation of the router + route sheets.

For every case in ``Benchmakrs/benchmarks_v2/cases``:

1. load and validate the case;
2. take the evaluator's ``greedy`` stop plan and turn it into a route sheet with
   *our* explicit ``edge_ids`` (:func:`router.sheet.build_solution`);
3. replay the sheet with the official evaluator and check ``complete``, the
   deadline, capacity and the two metrics;
4. cross-check our paths against ``benchmark.RoadGraph.path`` on random pairs
   and closure snapshots;
5. compare with the published ``baseline.csv`` (same stop plans, evaluator
   routing).

Usage:

    python3 tools/run_validation.py --limit 100
    python3 tools/run_validation.py --json-out reports/validation.json
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
BENCHMARKS = ROOT / "Benchmakrs" / "benchmarks_v2"
CASES = BENCHMARKS / "cases"
BASELINE = BENCHMARKS / "results" / "baseline.csv"


def load_benchmark():
    if str(BENCHMARKS) not in sys.path:
        sys.path.insert(0, str(BENCHMARKS))
    import benchmark

    return benchmark


def read_baseline() -> Dict[str, Dict[str, str]]:
    if not BASELINE.exists():
        return {}
    with BASELINE.open(encoding="utf-8-sig") as stream:
        return {row["case_id"]: row for row in csv.DictReader(stream) if row["method"] == "greedy"}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--limit", type=int, default=0, help="0 means all cases")
    parser.add_argument("--sample-pairs", type=int, default=12)
    parser.add_argument("--seed", type=int, default=5)
    parser.add_argument("--json-out", type=Path, default=ROOT / "reports" / "validation.json")
    parser.add_argument("--skip-equivalence", action="store_true")
    parser.add_argument("--strategy", default="anticipative",
                        choices=["anticipative", "reactive"])
    parser.add_argument("--no-edge-ids", action="store_true",
                        help="stop-plan mode: let the evaluator route every leg")
    args = parser.parse_args(argv)

    benchmark = load_benchmark()
    from router import Case, ClosureSchedule, Router, build_solution

    paths = sorted(args.cases.glob("*.json"))
    if args.limit:
        paths = paths[:args.limit]
    baseline = read_baseline()
    rng = random.Random(args.seed)
    rows: List[dict] = []
    failures = 0
    started = time.perf_counter()

    for path in paths:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        row: Dict[str, object] = {"case_id": raw.get("id"), "difficulty": raw.get("difficulty"),
                                  "period": raw.get("period"), "file": path.name}
        case = Case.load(raw, strict=True)
        graph = benchmark.RoadGraph(raw)
        plan = benchmark.greedy(raw)
        phase = time.perf_counter()
        result = build_solution(case, plan, strategy=args.strategy,
                                include_edge_ids=not args.no_edge_ids)
        row["build_ms"] = round((time.perf_counter() - phase) * 1000, 3)
        row["errors"] = list(result.errors)
        try:
            checked = benchmark.evaluate(raw, result.solution)
            row["complete"] = checked["complete"]
            row["makespan_minutes"] = checked["makespan_minutes"]
            row["distance_km"] = checked["distance_km"]
            row["unmet_target"] = checked["unmet_target"]
            row["vehicle_minutes"] = checked["vehicle_minutes"]
            row["deadline"] = case.deadline_minutes
            row["metrics_match"] = (
                abs(checked["distance_km"] - float(result.metrics["distance_km"])) < 1e-6
                and abs(checked["makespan_minutes"] - float(result.metrics["makespan_minutes"])) < 1e-6
            )
            if not checked["complete"]:
                failures += 1
        except (ValueError, KeyError) as error:
            row.update({"complete": False, "error": str(error)})
            failures += 1

        if baseline.get(case.id):
            base = baseline[case.id]
            try:
                row["baseline_distance_km"] = float(base["distance_km"])
                row["baseline_makespan_minutes"] = float(base["makespan_minutes"])
                row["baseline_complete"] = base["complete"] == "True"
            except (KeyError, ValueError):
                pass

        if not args.skip_equivalence:
            nodes = sorted(case.nodes)
            pairs = [(rng.choice(nodes), rng.choice(nodes)) for _ in range(args.sample_pairs)]
            bad = 0
            for minute in (0.0, 2.0):
                closed = frozenset(
                    edge for event in raw["events"] if event["at_minute"] <= minute + 1e-9
                    for edge in event["edge_ids"]
                )
                router = Router(case, schedule=ClosureSchedule.at_minute(closed, -1e18))
                for source, target in pairs:
                    expected = graph.path(source, target, closed)
                    actual = router.route(source, target)
                    if expected is None:
                        bad += int(actual.ok)
                        continue
                    if not actual.ok:
                        bad += 1
                    elif actual.arrival_minute > expected[1] + 1e-6:
                        bad += 1
                    elif (abs(actual.arrival_minute - expected[1]) <= 1e-9
                          and actual.distance_km > expected[2] + 1e-9):
                        bad += 1
            row["path_mismatches"] = bad
            failures += bad
        rows.append(row)

    elapsed = time.perf_counter() - started
    complete = [row for row in rows if row.get("complete")]
    with_baseline = [row for row in rows if "baseline_distance_km" in row and row.get("complete")]
    improved = [row for row in with_baseline
                if row["distance_km"] < row["baseline_distance_km"] - 1e-9]
    equal = [row for row in with_baseline
             if abs(row["distance_km"] - row["baseline_distance_km"]) <= 1e-9]
    worse = [row for row in with_baseline
             if row["distance_km"] > row["baseline_distance_km"] + 1e-9]
    speedups = [row["baseline_distance_km"] / row["distance_km"]
                for row in with_baseline if row["distance_km"] > 0]

    summary = {
        "cases": len(rows),
        "complete": len(complete),
        "failures": failures,
        "seconds": round(elapsed, 2),
        "metrics_mismatches": sum(1 for row in rows if row.get("metrics_match") is False),
        "path_mismatches": sum(int(row.get("path_mismatches", 0)) for row in rows),
        "strategy": args.strategy,
        "edge_ids": not args.no_edge_ids,
        "build_ms_mean": round(statistics.mean(row["build_ms"] for row in rows), 3),
        "build_ms_p95": round(sorted(row["build_ms"] for row in rows)[int(0.95 * len(rows))], 3),
        "distance_km_mean": round(statistics.mean(row["distance_km"] for row in complete), 4),
        "makespan_mean": round(statistics.mean(row["makespan_minutes"] for row in complete), 4),
        "deadline_margin_min": round(
            min(row["deadline"] - row["makespan_minutes"] for row in complete), 3),
        "baseline_cases": len(with_baseline),
        "distance_improved": len(improved),
        "distance_equal": len(equal),
        "distance_worse": len(worse),
        "distance_improvement_mean_pct": round(
            100 * statistics.mean(
                (row["baseline_distance_km"] - row["distance_km"]) / row["baseline_distance_km"]
                for row in with_baseline if row["baseline_distance_km"] > 0), 3)
        if any(row["baseline_distance_km"] > 0 for row in with_baseline) else None,
        "distance_speedup_max": round(max(speedups), 3) if speedups else None,
        "makespan_improved": sum(
            1 for row in with_baseline
            if row["makespan_minutes"] < row["baseline_makespan_minutes"] - 1e-9),
        "makespan_equal": sum(
            1 for row in with_baseline
            if abs(row["makespan_minutes"] - row["baseline_makespan_minutes"]) <= 1e-9),
        "makespan_worse": sum(
            1 for row in with_baseline
            if row["makespan_minutes"] > row["baseline_makespan_minutes"] + 1e-9),
    }
    payload = {"summary": summary, "rows": rows}
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"report: {args.json_out}")
    return 0 if failures == 0 and summary["complete"] == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
