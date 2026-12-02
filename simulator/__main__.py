"""Run a stop plan or show a new closure while vans are driving."""

import argparse
import json
from pathlib import Path

from . import DEFAULT_ALGORITHM, Simulator, plan_with_router

BENCHMARK_DIR = Path(__file__).resolve().parents[1] / "Benchmakrs" / "benchmarks_v2"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run a case with a plan or the team planner")
    run.add_argument("case", type=Path)
    run.add_argument("--plan", type=Path, help="Read a v2 stop plan")
    run.add_argument("--mode", choices=("reactive", "anticipative"), default="reactive")
    demo = commands.add_parser("demo", help="Close X_D while vans are driving")
    for command in (run, demo):
        command.add_argument("--algorithm", choices=("dijkstra", "astar"), default=DEFAULT_ALGORITHM)
        command.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    try:
        if args.command == "demo":
            case = _read(BENCHMARK_DIR / "cases" / "edge_closure_detour.json")
            plan = _read(BENCHMARK_DIR / "reference" / "edge_closure_detour.json")["solution"]
            case["events"] = []
            sim = Simulator(case, plan, algorithm=args.algorithm)
            sim.advance_to(1.0, include_at=False)
            van = sim.snapshot()["trucks"]["v0"]
            print(f"Minute 1: v0 is on {van['traversal']['edge_id']} with load {van['load']}.")
            sim.add_closure(["X_D", "D_X"])
        else:
            case = _read(args.case)
            plan = _read(args.plan) if args.plan else plan_with_router(case, args.algorithm)
            sim = Simulator(case, plan, mode=args.mode, algorithm=args.algorithm)

        metrics = sim.run()
        if args.command == "demo":
            for entry in sim.journal():
                if entry["type"] in ("road_closure", "reroute"):
                    print(json.dumps(entry))

        args.out_dir.mkdir(parents=True, exist_ok=True)
        _write(args.out_dir / "case.json", sim.case_for_replay())
        _write(args.out_dir / "solution.json", sim.solution())
        _write(args.out_dir / "trace.json", {"state": sim.snapshot(), "events": sim.journal()})
        print(json.dumps(metrics, indent=2))
        return int(not metrics["complete"])
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"Error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
