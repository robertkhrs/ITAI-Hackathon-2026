"""Turn planner stop lists into evaluator-ready routes with explicit edge IDs.

Two responsibilities:

* :func:`build_solution` — route every leg with :class:`router.engine.Router` and
  attach ``edge_ids`` to each stop, so the official evaluator checks *our*
  paths instead of choosing them itself;
* :func:`simulate` — an independent replay of a solution (time-ordered, parallel
  vans) that returns the two official metrics and validates capacity, stock,
  deadlines and closures.  It mirrors ``benchmarks_v2/benchmark.py``; the test
  suite asserts that both implementations agree.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .engine import Router, RoutePath
from .model import EPS, Case, CaseError, parse_plan
from .schedule import ClosureSchedule

STRATEGIES = ("anticipative", "reactive")


@dataclass
class BuildResult:
    solution: Dict[str, Any]
    metrics: Dict[str, Any]
    trucks: Dict[str, Any]
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    @property
    def feasible(self) -> bool:
        return not self.errors and bool(self.metrics.get("complete"))

    def to_dict(self) -> dict:
        return {
            "solution": self.solution,
            "metrics": self.metrics,
            "trucks": self.trucks,
            "warnings": self.warnings,
            "errors": self.errors,
            "feasible": self.feasible,
        }


def _reactive_leg(router: Router, source: str, target: str, depart: float) -> RoutePath:
    """Mirror a real van: drive edge by edge, replan when the road ahead closes.

    The evaluator recomputes the fastest path from the current node at every road
    it enters (``benchmark.evaluate``), so this strategy does the same with this
    router.  Distances therefore match the evaluator's automatic mode, while the
    resulting ``edge_ids`` stay valid for submission.
    """

    if source == target:
        return RoutePath(True, source, target, period=router.period,
                         depart_minute=depart, arrival_minute=depart,
                         algorithm=router.algorithm)
    static = Router(router.case, period=router.period, schedule=ClosureSchedule.empty(),
                    algorithm=router.algorithm, cache_size=256)
    node, minute, distance = source, float(depart), 0.0
    traversed: List[str] = []
    steps = 0
    while node != target:
        steps += 1
        if steps > 10000:
            return RoutePath(False, source, target, period=router.period,
                             depart_minute=depart,
                             error=f"reactive planning did not converge from {node!r}")
        step = static.route(node, target, depart_minute=minute,
                            closed=router.schedule.closed_at(minute))
        if not step.ok:
            return RoutePath(False, source, target, period=router.period,
                             depart_minute=depart,
                             error=f"no path from {node!r} to {target!r} at minute {minute:g}")
        if not step.edge_ids:
            break
        edge = router.case.edges[step.edge_ids[0]]
        traversed.append(edge.id)
        distance += edge.distance_km
        minute += edge.minutes(router.period)
        node = edge.target
    return RoutePath(True, source, target, tuple(traversed),
                     (source, *(router.case.edges[edge_id].target for edge_id in traversed)),
                     distance, minute - depart, float(depart), minute, router.period,
                     router.algorithm, 0)


def _plan_leg(router: Router, source: str, target: str, depart: float,
              strategy: str) -> RoutePath:
    if strategy == "anticipative":
        return router.route(source, target, depart_minute=depart)
    if strategy != "reactive":
        raise CaseError(f"Unknown strategy {strategy!r}; expected one of {', '.join(STRATEGIES)}")
    return _reactive_leg(router, source, target, depart)


def build_solution(case: "Case | str", plan: Any, algorithm: str = "dijkstra",
                   period: Optional[str] = None, strict: bool = True,
                   router: Optional[Router] = None,
                   strategy: str = "anticipative",
                   include_edge_ids: bool = True) -> BuildResult:
    """Route a planner plan and attach ``edge_ids`` to every stop.

    ``plan`` accepts ``{"routes": [{"truck_id": ..., "stops": [...]}]}``,
    ``{"routes": {"v0": [...]}}`` and stop aliases (see ``model.parse_plan``).
    ``strategy`` controls how closure events are handled:

    * ``anticipative`` - plan every leg against the known event schedule (the
      default; never later than reactive and usually shorter);
    * ``reactive`` - drive the naive path and replan from the current node when a
      road ahead closes; matches the evaluator's automatic mode.

    ``include_edge_ids=False`` omits the field, so the evaluator routes the legs
    itself (the "stop plans only" table and visualizer demos with reroute
    markers).  Metrics then come from the evaluator's router, not from ours.
    """

    if not isinstance(case, Case):
        case = Case.load(case)
    if strict:
        case.validate(strict=True)
    if strategy not in STRATEGIES:
        raise CaseError(f"Unknown strategy {strategy!r}; expected one of {', '.join(STRATEGIES)}")
    if router is None:
        router = Router(case, period=period, algorithm=algorithm)
    stops_by_truck = parse_plan(plan)

    known_trucks = set(case.trucks)
    errors: List[str] = []
    warnings: List[str] = []
    for truck_id in stops_by_truck:
        if truck_id not in known_trucks:
            errors.append(f"plan references unknown truck {truck_id!r}")

    routes: List[Dict[str, Any]] = []
    details: Dict[str, Any] = {}
    for truck in case.trucks.values():
        stops = stops_by_truck.get(truck.id, [])
        node = truck.start_node_id
        minute = 0.0
        distance = 0.0
        load = truck.initial_load
        stock = {sid: station.available for sid, station in case.stations.items()}
        routed_stops: List[Dict[str, Any]] = []
        legs: List[Dict[str, Any]] = []
        for index, stop in enumerate(stops):
            station_id = stop["station_id"]
            pickup = int(stop.get("pickup", 0))
            drop = int(stop.get("drop", 0))
            station = case.stations.get(station_id)
            if station is None:
                errors.append(f"{truck.id}: unknown station {station_id!r} at stop {index + 1}")
                break
            leg = _plan_leg(router, node, station.node_id, minute, strategy)
            if not leg.ok:
                errors.append(f"{truck.id}: cannot reach station {station_id!r}: {leg.error}")
                break
            arrival = leg.arrival_minute
            if arrival > case.deadline_minutes + EPS:
                errors.append(
                    f"{truck.id}: deadline exceeded before station {station_id!r} "
                    f"(arrival {arrival:.3f} > {case.deadline_minutes:g} min)"
                )
                break
            if "edge_ids" in stop and stop["edge_ids"]:
                warnings.append(f"{truck.id}: supplied edge_ids were replaced by router paths")
            if drop > load:
                errors.append(f"{truck.id}: drop {drop} exceeds load {load} at {station_id!r}")
                break
            if pickup > stock[station_id] + drop:
                errors.append(
                    f"{truck.id}: pickup {pickup} exceeds stock "
                    f"{stock[station_id] + drop} at {station_id!r}"
                )
                break
            load = load - drop + pickup
            if load > truck.capacity:
                errors.append(f"{truck.id}: capacity {truck.capacity} exceeded at {station_id!r}")
                break
            stock[station_id] += drop - pickup
            stop_payload: Dict[str, Any] = {
                "station_id": station_id,
                "pickup": pickup,
                "drop": drop,
            }
            if include_edge_ids:
                stop_payload["edge_ids"] = list(leg.edge_ids)
            routed_stops.append(stop_payload)
            legs.append({
                "from_node": node, "to_node": station.node_id,
                "station_id": station_id,
                "depart_minute": round(leg.depart_minute, 6),
                "arrival_minute": round(leg.arrival_minute, 6),
                "distance_km": round(leg.distance_km, 6),
                "minutes": round(leg.minutes, 6),
                "edge_ids": list(leg.edge_ids),
                "strategy": strategy,
            })
            minute = arrival
            distance += leg.distance_km
            node = station.node_id
        routes.append({"truck_id": truck.id, "stops": routed_stops})
        details[truck.id] = {
            "stops": len(routed_stops),
            "distance_km": round(distance, 6),
            "finish_minute": round(minute, 6),
            "load_end": load,
            "legs": legs,
        }

    solution = {"routes": routes}
    try:
        metrics = simulate(case, solution, router=router)
    except (CaseError, ValueError, KeyError) as error:
        metrics = {"complete": False, "error": str(error), "makespan_minutes": None,
                   "distance_km": None, "unmet_target": None}
        errors.append(f"replay failed: {error}")

    if errors:
        warnings.append("solution has blocking errors; fix them before submitting")
    return BuildResult(solution=solution, metrics=metrics, trucks=details,
                       warnings=warnings, errors=errors)


def simulate(case: "Case | str", solution: Mapping[str, Any],
             router: Optional[Router] = None) -> Dict[str, Any]:
    """Replay a solution in parallel van order and return the official metrics.

    Mirrors ``benchmarks_v2.benchmark.evaluate``: stops are executed in time
    order, an event applies when ``at_minute <= minute + EPS``, a van that
    already entered a road finishes it, and a missing ``edge_ids`` makes the
    router choose the path (counting a reroute when its previous plan was cut).
    """

    if not isinstance(case, Case):
        case = Case.load(case)
    if router is None:
        router = Router(case)
    static_router = Router(case, period=router.period, schedule=ClosureSchedule.empty(),
                           algorithm=router.algorithm)
    stops_by_truck = parse_plan(solution)
    for truck_id in stops_by_truck:
        if truck_id not in case.trucks:
            raise ValueError(f"Unknown truck {truck_id!r}")
        for stop in stops_by_truck[truck_id]:
            if stop["station_id"] not in case.stations:
                raise ValueError(f"Unknown station {stop['station_id']!r}")

    stock = {sid: station.available for sid, station in case.stations.items()}
    states: Dict[str, Dict[str, Any]] = {}
    queue: List[Tuple[float, str]] = []
    for truck in case.trucks.values():
        states[truck.id] = {
            "truck_id": truck.id, "node": truck.start_node_id, "load": truck.initial_load,
            "distance_km": 0.0, "minutes": 0.0, "edge_ids": [], "traversals": [], "visits": [],
            "stop_index": 0, "leg_edge_index": 0, "previous_route": None,
            "reroutes": [], "unserved_stops": [],
        }
        heapq.heappush(queue, (0.0, truck.id))
    events = sorted(case.events, key=lambda event: event.at_minute)
    closed: set = set()
    next_event = 0

    while queue:
        minute, truck_id = heapq.heappop(queue)
        while next_event < len(events) and events[next_event].at_minute <= minute + EPS:
            closed.update(events[next_event].edge_ids)
            next_event += 1
        state = states[truck_id]
        stops = stops_by_truck.get(truck_id, [])
        state["minutes"] = minute
        while state["stop_index"] < len(stops):
            stop = stops[state["stop_index"]]
            station = case.stations[stop["station_id"]]
            target = station.node_id
            current = state["node"]
            if "edge_ids" in stop:
                edge_list = stop["edge_ids"]
                offset = state["leg_edge_index"]
                remaining = edge_list[offset:]
                if not remaining and current != target:
                    raise ValueError(f"{truck_id}: path does not reach {stop['station_id']}")
            else:
                active = static_router.route(current, target, depart_minute=minute,
                                             closed=closed, algorithm=router.algorithm)
                remaining = list(active.edge_ids) if active.ok else None
                previous = state["previous_route"]
                if previous is not None and closed.intersection(previous):
                    state["reroutes"].append({
                        "at_minute": minute, "node_id": current,
                        "station_id": stop["station_id"],
                        "closed_edge_ids": sorted(closed.intersection(previous)),
                        "new_edge_ids": list(remaining) if remaining is not None else None,
                    })
            if remaining is None:
                state["unserved_stops"] = [item["station_id"] for item in stops[state["stop_index"]:]]
                break
            if remaining:
                edge = case.edges.get(remaining[0])
                if edge is None or edge.source != current or remaining[0] in closed:
                    raise ValueError(
                        f"{truck_id}: invalid or closed edge {remaining[0]} at minute {minute:g}"
                    )
                arrival = minute + edge.minutes(router.period)
                if arrival > case.deadline_minutes + EPS:
                    raise ValueError(f"{truck_id}: deadline exceeded")
                state["edge_ids"].append(edge.id)
                state["traversals"].append({
                    "edge_id": edge.id, "depart_minute": minute, "arrive_minute": arrival,
                })
                state["distance_km"] += edge.distance_km
                state["node"] = edge.target
                state["leg_edge_index"] += 1
                state["previous_route"] = remaining[1:]
                heapq.heappush(queue, (arrival, truck_id))
                break
            pickup, drop = stop.get("pickup", 0), stop.get("drop", 0)
            if drop > state["load"] or pickup > stock[stop["station_id"]] + drop:
                raise ValueError(f"{truck_id}: insufficient stock or load at {stop['station_id']}")
            load = state["load"] - drop + pickup
            truck = case.trucks[truck_id]
            if load > truck.capacity:
                raise ValueError(f"{truck_id}: capacity exceeded")
            stock[stop["station_id"]] += drop - pickup
            state["load"] = load
            state["visits"].append({
                "station_id": stop["station_id"], "at_minute": minute,
                "pickup": pickup, "drop": drop, "load_after": load,
                "edges_traversed": len(state["edge_ids"]),
            })
            state["stop_index"] += 1
            state["leg_edge_index"] = 0
            state["previous_route"] = None

    routes = []
    for state in states.values():
        routes.append({key: state[key] for key in (
            "truck_id", "edge_ids", "traversals", "visits", "minutes",
            "distance_km", "load", "reroutes", "unserved_stops",
        )})
    target_total = sum(station.target for station in case.stations.values())
    unmet = sum(max(0, station.target - stock[sid]) for sid, station in case.stations.items())
    return {
        "unmet_target": unmet,
        "target_coverage": 1 - unmet / target_total if target_total else 1.0,
        "makespan_minutes": max(route["minutes"] for route in routes) if routes else 0.0,
        "distance_km": sum(route["distance_km"] for route in routes),
        "vehicle_minutes": sum(route["minutes"] for route in routes),
        "reroute_count": sum(len(route["reroutes"]) for route in routes),
        "complete": unmet == 0 and all(
            not route["unserved_stops"] and route["load"] == 0 for route in routes
        ),
        "final_stock": stock,
        "routes": routes,
    }


def solution_summary(result: BuildResult) -> str:
    """Compact human-readable report for the CLI."""

    metrics = result.metrics
    lines = [
        f"feasible: {result.feasible}",
        f"makespan: {metrics.get('makespan_minutes')} min",
        f"distance: {metrics.get('distance_km')} km",
        f"unmet_target: {metrics.get('unmet_target')}",
        f"complete: {metrics.get('complete')}",
    ]
    for truck_id, info in result.trucks.items():
        lines.append(
            f"  {truck_id}: stops={info['stops']} finish={info['finish_minute']} min "
            f"distance={info['distance_km']} km load_end={info['load_end']}"
        )
    for warning in result.warnings:
        lines.append(f"  warning: {warning}")
    for error in result.errors:
        lines.append(f"  error: {error}")
    return "\n".join(lines)
