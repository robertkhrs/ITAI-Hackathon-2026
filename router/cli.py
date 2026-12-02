"""Command line interface for the participant-2 router.

Examples
--------
    python -m router info Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json
    python -m router route CASE --from A --to D --depart 2 --json
    python -m router sheet CASE plan.json --out solution.json
    python -m router bench CASE --all-pairs
    python -m router demo CASE
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any, List, Optional, Tuple

from .engine import Router
from .model import PERIODS, Case, CaseError
from .schedule import ClosureSchedule
from .sheet import build_solution, simulate, solution_summary


# --------------------------------------------------------------------- helpers
def _print_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _read_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _parse_timed_closures(values: Optional[List[str]]) -> List[Tuple[float, str]]:
    """Parse ``1:X_D`` / ``X_D@1`` into ``(minute, edge_id)`` pairs."""

    parsed: List[Tuple[float, str]] = []
    for value in values or []:
        if "@" in value:
            edge_id, minute = value.rsplit("@", 1)
        elif ":" in value:
            minute, edge_id = value.split(":", 1)
        else:
            raise CaseError(f"Use MINUTE:EDGE or EDGE@MINUTE for --at, got {value!r}")
        try:
            parsed.append((float(minute), edge_id.strip()))
        except ValueError:
            raise CaseError(f"Invalid minute in --at {value!r}") from None
    return parsed


def _schedule_with(case: Case, timed: List[Tuple[float, str]]) -> ClosureSchedule:
    schedule = ClosureSchedule.from_case(case)
    for minute, edge_id in timed:
        schedule = schedule.merged(ClosureSchedule({edge_id: float(minute)}))
    return schedule


def _text_route(router: Router, path) -> str:
    if not path.ok:
        return f"no path: {path.error}"
    edges = " -> ".join(path.edge_ids) if path.edge_ids else "(already at the node)"
    return (
        f"{path.source} -> {path.target} | {edges}\n"
        f"  depart {path.depart_minute:g} min, arrival {path.arrival_minute:g} min, "
        f"{path.minutes:g} min, {path.distance_km:.3f} km\n"
        f"  algorithm={path.algorithm}, expanded={path.expanded}, period={router.period}"
    )


# -------------------------------------------------------------------- commands
def cmd_info(args) -> int:
    case = Case.load(args.case, strict=args.strict)
    summary = case.summary()
    if args.json:
        _print_json(summary)
        return 0
    print(f"case        {case.id} ({case.period}, deadline {case.deadline_minutes:g} min)")
    print(f"graph       {len(case.nodes)} nodes, {len(case.edges)} directed edges")
    print(f"stations    {len(case.stations)}, scooters {case.stock_total}")
    print(f"trucks      {len(case.trucks)}: " + ", ".join(
        f"{truck.id}@{truck.start_node_id}" for truck in case.trucks.values()))
    if case.events:
        print("closures    " + "; ".join(
            f"minute {event.at_minute:g}: {', '.join(event.edge_ids)}" for event in case.events))
    else:
        print("closures    none")
    if args.verbose and case.stations:
        print("\nstations by balance (available - target):")
        for station in sorted(case.stations.values(), key=lambda item: item.balance):
            print(f"  {station.id:>6} node={station.node_id:<8} available={station.available:>4} "
                  f"target={station.target:>4} balance={station.balance:+d}")
    for warning in case.warnings:
        print(f"warning: {warning}")
    return 0


def cmd_route(args) -> int:
    case = Case.load(args.case)
    router = Router.from_case(case, period=args.period, algorithm=args.algorithm)
    schedule = _schedule_with(case, _parse_timed_closures(args.at))
    path = router.route(args.source, args.target, depart_minute=args.depart,
                        closed=args.close or (), schedule=schedule)
    if args.json:
        _print_json(path.to_dict())
    else:
        print(_text_route(router, path))
    return 0 if path.ok else 1


def cmd_sheet(args) -> int:
    case = Case.load(args.case, strict=not args.no_strict)
    plan = _read_json(args.plan)
    result = build_solution(case, plan, algorithm=args.algorithm, period=args.period,
                            strategy=args.strategy, include_edge_ids=not args.no_edge_ids)
    print(solution_summary(result))
    if args.out:
        Path(args.out).write_text(json.dumps(result.solution, ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
        print(f"solution written to {args.out}")
    if args.report:
        _print_json(result.to_dict())
    return 0 if result.feasible else 1


def cmd_simulate(args) -> int:
    case = Case.load(args.case, strict=not args.no_strict)
    metrics = simulate(case, _read_json(args.solution))
    if args.json:
        _print_json(metrics)
        return 0
    print(f"complete           {metrics['complete']}")
    print(f"makespan_minutes   {metrics['makespan_minutes']:.2f}")
    print(f"distance_km        {metrics['distance_km']:.3f}")
    print(f"vehicle_minutes    {metrics['vehicle_minutes']:.2f}")
    print(f"unmet_target       {metrics['unmet_target']} "
          f"(coverage {metrics['target_coverage']:.3f})")
    print(f"reroute_count      {metrics['reroute_count']}")
    if args.verbose:
        for route in metrics["routes"]:
            print(f"  {route['truck_id']}: {len(route['edge_ids'])} edges, "
                  f"{route['minutes']:.2f} min, {route['distance_km']:.3f} km, "
                  f"load_end={route['load']}, stops={len(route['visits'])}")
    return 0 if metrics["complete"] else 1


def cmd_bench(args) -> int:
    case = Case.load(args.case)
    dijkstra = Router.from_case(case, algorithm="dijkstra", cache_size=0)
    astar = Router.from_case(case, algorithm="astar", cache_size=0)
    nodes = sorted(case.nodes)
    if args.all_pairs:
        pairs = [(source, target) for source in nodes for target in nodes]
    else:
        rng = random.Random(args.seed)
        pairs = [(rng.choice(nodes), rng.choice(nodes)) for _ in range(args.pairs)]

    started = time.perf_counter()
    reference = {pair: dijkstra.route(pair[0], pair[1]) for pair in pairs}
    dijkstra_seconds = time.perf_counter() - started
    started = time.perf_counter()
    heuristic = {pair: astar.route(pair[0], pair[1]) for pair in pairs}
    astar_seconds = time.perf_counter() - started

    mismatches = 0
    expanded_d = expanded_a = 0
    for pair in pairs:
        left, right = reference[pair], heuristic[pair]
        expanded_d += left.expanded
        expanded_a += right.expanded
        if left.ok != right.ok:
            mismatches += 1
        elif left.ok and abs(left.arrival_minute - right.arrival_minute) > 1e-6:
            mismatches += 1

    print(f"case {case.id}: {len(case.nodes)} nodes, {len(case.edges)} edges, "
          f"{len(pairs)} pairs, period {case.period}")
    print(f"dijkstra  {dijkstra_seconds * 1000:8.1f} ms  expansions {expanded_d}")
    print(f"astar     {astar_seconds * 1000:8.1f} ms  expansions {expanded_a}  "
          f"speedup {expanded_d / expanded_a if expanded_a else 0:.2f}x")
    print(f"arrival mismatches: {mismatches}")
    if args.verbose:
        slowest = max(reference.values(), key=lambda item: item.expanded)
        print(f"slowest leg: {slowest.source} -> {slowest.target} expanded {slowest.expanded}")
    return 0 if mismatches == 0 else 1


def cmd_demo(args) -> int:
    """Show a closure interrupting a planned route and the router's detour."""

    case = Case.load(args.case)
    router = Router.from_case(case)
    path_hint = case.edges and next(iter(case.edges.values()))
    if path_hint is None:
        raise CaseError("Case has no edges")
    truck = next(iter(case.trucks.values())) if case.trucks else None
    start = truck.start_node_id if truck else next(iter(case.nodes))
    deficits = [station for station in case.stations.values() if station.balance < 0]
    if deficits:
        station = min(deficits, key=lambda item: item.balance)
        target = station.node_id
        label = f"biggest deficit station {station.id}"
    else:
        target = next(reversed(list(case.nodes)))
        label = "last node"
    print(f"case {case.id}, period {case.period}")
    print(f"van {truck.id if truck else '-'} starts at {start}, target {target} ({label})")
    print(f"closures: {router.schedule.describe()}")

    naive = Router(case, schedule=ClosureSchedule.empty()).route(start, target, depart_minute=0.0)
    print(f"\nplanned before the event is known: {_text_route(router, naive)}")
    planned = naive
    if not planned.ok:
        return 1

    schedule = router.schedule
    edges = list(planned.edge_ids)
    node, minute, index, distance = start, 0.0, 0, 0.0
    replans = 0
    while index < len(edges):
        edge = case.edges[edges[index]]
        if schedule.is_closed(edge.id, minute):
            replans += 1
            if replans > 20:
                print("too many replans, aborting")
                return 1
            print(f"\n! closure hit at minute {minute:g} before edge {edge.id}")
            new = router.route(node, target, depart_minute=minute)
            print(_text_route(router, new))
            if not new.ok:
                return 1
            edges, index = list(new.edge_ids), 0
            continue
        distance += edge.distance_km
        minute += edge.minutes(case.period)
        node = edge.target
        index += 1
    print(f"\narrived at {target} at minute {minute:g}, travelled {distance:.3f} km, "
          f"replans {replans}")

    reference_path = None
    if args.case and not args.no_reference:
        candidate = Path(args.case).resolve().parent.parent / "reference" / f"{case.id}.json"
        if candidate.exists():
            reference_path = candidate
    if reference_path:
        payload = json.loads(reference_path.read_text(encoding="utf-8-sig"))
        expected = payload.get("expected", {})
        result = build_solution(case, payload["solution"])
        actual = result.metrics
        print(f"\nreference plan {reference_path.name}:")
        print(f"{'metric':<20}{'expected':>12}{'router':>12}")
        for key in ("makespan_minutes", "distance_km", "unmet_target", "complete"):
            if key in expected:
                print(f"{key:<20}{expected[key]!s:>12}{actual.get(key)!s:>12}")
        print("(reroute_count is 0 with explicit edge_ids by evaluator design)")
        return 0 if result.feasible else 1
    return 0


def cmd_validate(args) -> int:
    case = Case.load(args.case, strict=True)
    print(f"case {case.id} is valid for the v2 evaluator")
    print(f"  {len(case.nodes)} nodes, {len(case.edges)} edges, {len(case.stations)} stations, "
          f"{len(case.trucks)} trucks, {len(case.events)} closure events")
    print(f"  stock {case.stock_total}, targets {sum(s.target for s in case.stations.values())}, "
          f"period {case.period}, deadline {case.deadline_minutes:g}")
    return 0


# ---------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="router", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    info = sub.add_parser("info", help="show case summary")
    info.add_argument("case")
    info.add_argument("--strict", action="store_true", help="run the full evaluator validation")
    info.add_argument("--verbose", action="store_true")
    info.add_argument("--json", action="store_true")
    info.set_defaults(func=cmd_info)

    route = sub.add_parser("route", help="route one pair of nodes")
    route.add_argument("case")
    route.add_argument("--from", dest="source", required=True)
    route.add_argument("--to", dest="target", required=True)
    route.add_argument("--depart", type=float, default=0.0)
    route.add_argument("--period", choices=list(PERIODS))
    route.add_argument("--algorithm", choices=["dijkstra", "astar"], default="dijkstra")
    route.add_argument("--close", nargs="*", help="edges already closed at departure")
    route.add_argument("--at", nargs="*", help="temporary closures MINUTE:EDGE")
    route.add_argument("--json", action="store_true")
    route.set_defaults(func=cmd_route)

    sheet = sub.add_parser("sheet", help="add edge_ids to a planner plan")
    sheet.add_argument("case")
    sheet.add_argument("plan")
    sheet.add_argument("--out")
    sheet.add_argument("--period", choices=list(PERIODS))
    sheet.add_argument("--algorithm", choices=["dijkstra", "astar"], default="dijkstra")
    sheet.add_argument("--strategy", choices=["anticipative", "reactive"],
                       default="anticipative")
    sheet.add_argument("--no-edge-ids", action="store_true",
                       help="omit edge_ids (stop-plan table, visualizer reroute demo)")
    sheet.add_argument("--no-strict", action="store_true")
    sheet.add_argument("--report", action="store_true", help="print the full JSON report")
    sheet.set_defaults(func=cmd_sheet)

    simulation = sub.add_parser("simulate", help="replay a solution and print metrics")
    simulation.add_argument("case")
    simulation.add_argument("solution")
    simulation.add_argument("--json", action="store_true")
    simulation.add_argument("--verbose", action="store_true")
    simulation.add_argument("--no-strict", action="store_true")
    simulation.set_defaults(func=cmd_simulate)

    bench = sub.add_parser("bench", help="compare Dijkstra and A* on one case")
    bench.add_argument("case")
    bench.add_argument("--pairs", type=int, default=200)
    bench.add_argument("--seed", type=int, default=7)
    bench.add_argument("--all-pairs", action="store_true")
    bench.add_argument("--verbose", action="store_true")
    bench.set_defaults(func=cmd_bench)

    demo = sub.add_parser("demo", help="show a closure detour (defense rehearsal)")
    demo.add_argument("case")
    demo.add_argument("--no-reference", action="store_true")
    demo.set_defaults(func=cmd_demo)

    validate = sub.add_parser("validate", help="strict evaluator-style validation")
    validate.add_argument("case")
    validate.set_defaults(func=cmd_validate)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (CaseError, ValueError, KeyError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
