"""Router facade used by the planner, the simulator and the CLI.

Typical integration (participant 2 -> participants 1, 3, 4, 5):

    from router import Router

    router = Router.from_case("Benchmakrs/benchmarks_v2/cases/edge_closure_detour.json")
    leg = router.route("A", "D", depart_minute=0.0)
    leg.ok, leg.edge_ids, leg.distance_km, leg.minutes

    plan = router.route_legs(["A", "X", "D"], depart_minute=0.0)
    plan.ok, plan.distance_km, plan.arrival_minute
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .algorithms import ALGORITHMS, SearchResult, check_path, shortest_path, shortest_paths_to_many
from .graph import RoadGraph
from .model import Case, CaseError, normalize_period
from .schedule import ClosureSchedule


@dataclass(frozen=True)
class RoutePath:
    """Result of one routing query, ready to be embedded into a solution JSON."""

    ok: bool
    source: str
    target: str
    edge_ids: Tuple[str, ...] = ()
    node_ids: Tuple[str, ...] = ()
    distance_km: float = 0.0
    minutes: float = 0.0
    depart_minute: float = 0.0
    arrival_minute: float = 0.0
    period: str = "morning"
    algorithm: str = "dijkstra"
    expanded: int = 0
    error: Optional[str] = None

    def to_dict(self) -> dict:
        payload = {
            "ok": self.ok,
            "source": self.source,
            "target": self.target,
            "edge_ids": list(self.edge_ids),
            "node_ids": list(self.node_ids),
            "distance_km": round(self.distance_km, 6),
            "minutes": round(self.minutes, 6),
            "depart_minute": round(self.depart_minute, 6),
            "arrival_minute": round(self.arrival_minute, 6),
            "period": self.period,
            "algorithm": self.algorithm,
            "expanded": self.expanded,
        }
        if self.error:
            payload["error"] = self.error
        return payload


@dataclass(frozen=True)
class RoutePlan:
    """Several consecutive legs (a van driving through its stop list)."""

    ok: bool
    legs: Tuple[RoutePath, ...]
    distance_km: float = 0.0
    minutes: float = 0.0
    depart_minute: float = 0.0
    arrival_minute: float = 0.0
    failed_leg: Optional[int] = None
    error: Optional[str] = None

    def to_dict(self) -> dict:
        payload = {
            "ok": self.ok,
            "legs": [leg.to_dict() for leg in self.legs],
            "distance_km": round(self.distance_km, 6),
            "minutes": round(self.minutes, 6),
            "depart_minute": round(self.depart_minute, 6),
            "arrival_minute": round(self.arrival_minute, 6),
        }
        if self.failed_leg is not None:
            payload["failed_leg"] = self.failed_leg
        if self.error:
            payload["error"] = self.error
        return payload


class Router:
    """Shortest-path service over one case, one period and one closure schedule."""

    def __init__(self, case: Case, period: Optional[str] = None,
                 schedule: Optional[ClosureSchedule] = None,
                 algorithm: str = "dijkstra", cache_size: int = 4096):
        if algorithm not in ALGORITHMS:
            raise CaseError(f"Unknown algorithm {algorithm!r}; expected one of {', '.join(ALGORITHMS)}")
        self.case = case
        self.period = normalize_period(period) if period else case.period
        self.graph = RoadGraph.from_case(case)
        self.schedule = schedule if schedule is not None else ClosureSchedule.from_case(case)
        self.algorithm = algorithm
        self._cache: Dict[tuple, RoutePath] = {}
        self._cache_size = max(0, cache_size)
        self._cache_hits = 0
        self._queries = 0

    # ---------------------------------------------------------------- builders
    @classmethod
    def from_case(cls, source, period: Optional[str] = None, **kwargs) -> "Router":
        case = source if isinstance(source, Case) else Case.load(source)
        if period:
            case = case.with_period(period)
        return cls(case, period=case.period, **kwargs)

    def with_schedule(self, schedule: ClosureSchedule) -> "Router":
        return Router(self.case, self.period, schedule, self.algorithm, self._cache_size)

    def with_algorithm(self, algorithm: str) -> "Router":
        return Router(self.case, self.period, self.schedule, algorithm, self._cache_size)

    # ----------------------------------------------------------------- queries
    def route(
        self,
        source: str,
        target: str,
        depart_minute: float = 0.0,
        closed: Iterable[str] = (),
        algorithm: Optional[str] = None,
        schedule: Optional[ClosureSchedule] = None,
        use_cache: bool = True,
    ) -> RoutePath:
        """Route from ``source`` to ``target``.

        ``closed`` lists edges that are already blocked at ``depart_minute``
        (for example the simulator's current closure set).  Events from the case
        stay active with their original times.
        """

        algorithm = algorithm or self.algorithm
        active = self.schedule
        if schedule is not None:
            active = active.merged(schedule)
        closed = tuple(str(edge_id) for edge_id in closed)
        if closed:
            active = active.with_static(closed)
        self._queries += 1
        key = (algorithm, source, target, round(float(depart_minute), 9), active.version())
        if use_cache and key in self._cache:
            self._cache_hits += 1
            return self._cache[key]

        try:
            result = shortest_path(self.graph, source, target, self.period,
                                   schedule=active, depart_minute=float(depart_minute),
                                   algorithm=algorithm)
        except CaseError as error:
            path = RoutePath(False, source, target, period=self.period, algorithm=algorithm,
                             depart_minute=float(depart_minute), error=str(error))
        else:
            if result is None:
                detail = f" (closures: {active.describe()})" if active.closing else ""
                path = RoutePath(
                    False, source, target, period=self.period, algorithm=algorithm,
                    depart_minute=float(depart_minute),
                    error=f"no path from {source!r} to {target!r} at minute {depart_minute:g}{detail}",
                )
            else:
                path = self._to_route_path(result)
        if use_cache and self._cache_size:
            if len(self._cache) >= self._cache_size:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = path
        return path

    def route_many(self, source: str, targets: Iterable[str],
                   depart_minute: float = 0.0, closed: Iterable[str] = ()) -> Dict[str, RoutePath]:
        """One-to-many routing in a single search (planner look-ahead helper)."""

        closed = tuple(str(edge_id) for edge_id in closed)
        active = self.schedule.with_static(closed) if closed else self.schedule
        self._queries += 1
        results = shortest_paths_to_many(self.graph, source, targets, self.period,
                                         schedule=active, depart_minute=float(depart_minute))
        output: Dict[str, RoutePath] = {}
        for target, result in results.items():
            if result is None:
                output[target] = RoutePath(
                    False, source, target, period=self.period, algorithm="dijkstra",
                    depart_minute=float(depart_minute),
                    error=f"no path from {source!r} to {target!r} at minute {depart_minute:g}",
                )
            else:
                output[target] = self._to_route_path(result)
        return output

    def route_legs(self, waypoints: Sequence[str], depart_minute: float = 0.0,
                   closed: Iterable[str] = (), algorithm: Optional[str] = None) -> RoutePlan:
        """Route through an ordered list of nodes, charging each leg in sequence."""

        if not waypoints:
            raise CaseError("route_legs needs at least one waypoint")
        legs: List[RoutePath] = []
        minute = float(depart_minute)
        distance = 0.0
        for index in range(len(waypoints) - 1):
            leg = self.route(waypoints[index], waypoints[index + 1], minute,
                             closed=closed, algorithm=algorithm)
            if not leg.ok:
                return RoutePlan(False, tuple(legs), distance, minute - depart_minute,
                                 depart_minute, minute, index, leg.error)
            legs.append(leg)
            minute = leg.arrival_minute
            distance += leg.distance_km
        return RoutePlan(True, tuple(legs), distance, minute - depart_minute,
                         depart_minute, minute)

    # ------------------------------------------------------------- replanning
    def replan(self, current_node: str, remaining_nodes: Sequence[str],
               current_minute: float, closed: Iterable[str] = (),
               algorithm: Optional[str] = None) -> RoutePlan:
        """Re-route the remaining stops after a closure was reported.

        The truck is at ``current_node`` at ``current_minute``.  Edges listed in
        ``closed`` are treated as blocked from now on, in addition to the case's
        own events.
        """

        if not remaining_nodes:
            return RoutePlan(True, (), 0.0, 0.0, float(current_minute), float(current_minute))
        waypoints = (current_node, *remaining_nodes)
        return self.route_legs(waypoints, depart_minute=current_minute,
                               closed=closed, algorithm=algorithm)

    def replan_after_edge(self, edge_id: str, remaining_nodes: Sequence[str],
                          entry_minute: float, closed: Iterable[str] = (),
                          algorithm: Optional[str] = None) -> RoutePlan:
        """Truck is already inside a road that just got closed: finish it first.

        Returns the remaining plan starting at the edge's target node; the caller
        adds the completed edge itself.  This matches the evaluator rule "a van
        that already entered a road completes it".
        """

        edge = self.graph.edges.get(edge_id)
        if edge is None:
            raise CaseError(f"Unknown edge {edge_id!r}")
        arrival = float(entry_minute) + edge.minutes(self.period)
        plan = self.replan(edge.target, remaining_nodes, arrival, closed=closed, algorithm=algorithm)
        legs = (RoutePath(True, edge.source, edge.target, (edge.id,), (edge.source, edge.target),
                          edge.distance_km, edge.minutes(self.period),
                          float(entry_minute), arrival, self.period, "explicit", 0),) + plan.legs
        return RoutePlan(plan.ok, legs, plan.distance_km + edge.distance_km,
                         plan.minutes + edge.minutes(self.period), float(entry_minute),
                         plan.arrival_minute, plan.failed_leg, plan.error)

    # ---------------------------------------------------------------- helpers
    def _to_route_path(self, result: SearchResult) -> RoutePath:
        return RoutePath(
            ok=True,
            source=result.source,
            target=result.target,
            edge_ids=result.edge_ids,
            node_ids=result.node_ids,
            distance_km=result.distance_km,
            minutes=result.minutes,
            depart_minute=result.depart_minute,
            arrival_minute=result.arrival_minute,
            period=result.period,
            algorithm=result.algorithm,
            expanded=result.expanded,
        )

    def travel_cost(self, source: str, target: str,
                    depart_minute: float = 0.0) -> Optional[Tuple[float, float]]:
        """Adapter for ``planner.plan_routes(travel_cost=...)``.

        ``planner.py`` expects ``(minutes, kilometers)`` or ``None`` when the
        destination is unreachable.  Pass the bound method directly:

            plan = planner.plan_routes(case, router.travel_cost)
        """

        path = self.route(source, target, depart_minute=depart_minute)
        if not path.ok:
            return None
        return (path.minutes, path.distance_km)

    def verify(self, path: RoutePath) -> List[str]:
        """Check a path built elsewhere (e.g. by the planner) against this router."""

        ok, problems, _, _ = check_path(self.graph, path.edge_ids, path.source, path.target,
                                        self.period, self.schedule, path.depart_minute)
        return problems if not ok else []

    def closed_at(self, minute: float) -> frozenset:
        return self.schedule.closed_at(minute)

    @property
    def stats(self) -> dict:
        return {
            "period": self.period,
            "algorithm": self.algorithm,
            "queries": self._queries,
            "cache_hits": self._cache_hits,
            "cache_size": len(self._cache),
            "nodes": len(self.graph.nodes),
            "edges": len(self.graph.edges),
        }
