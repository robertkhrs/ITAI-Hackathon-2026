"""Search algorithms: time-dependent Dijkstra (UCS) and A*.

Both algorithms minimise the lexicographic pair

    (arrival minute, travelled kilometres)

which is exactly the ordering used by the official evaluator
(``Benchmakrs/benchmarks_v2/benchmark.py``, ``RoadGraph.path``).  Travel times are
constant per period, closures only remove edges, so the edge-cost function is
FIFO: leaving earlier never leads to a later arrival.  That property makes a
label-setting search correct even with time-dependent closures.

A* uses the Euclidean distance to the target divided by the fastest road speed in
the period as its heuristic.  It is admissible and consistent because every road
needs at least ``euclid / v_max`` minutes.
"""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .graph import RoadGraph
from .model import EPS, PERIODS, CaseError
from .schedule import ClosureSchedule

ALGORITHMS = ("dijkstra", "astar")


@dataclass(frozen=True)
class Traversal:
    """One road traversal with entry and exit minutes (ready for animation)."""

    edge_id: str
    source: str
    target: str
    depart_minute: float
    arrive_minute: float
    distance_km: float


@dataclass(frozen=True)
class SearchResult:
    source: str
    target: str
    period: str
    algorithm: str
    edge_ids: Tuple[str, ...]
    node_ids: Tuple[str, ...]
    distance_km: float
    depart_minute: float
    arrival_minute: float
    traversals: Tuple[Traversal, ...]
    expanded: int

    @property
    def minutes(self) -> float:
        return self.arrival_minute - self.depart_minute

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "target": self.target,
            "period": self.period,
            "algorithm": self.algorithm,
            "edge_ids": list(self.edge_ids),
            "node_ids": list(self.node_ids),
            "distance_km": round(self.distance_km, 6),
            "depart_minute": round(self.depart_minute, 6),
            "arrival_minute": round(self.arrival_minute, 6),
            "minutes": round(self.minutes, 6),
            "expanded": self.expanded,
            "traversals": [
                {"edge_id": item.edge_id, "depart_minute": round(item.depart_minute, 6),
                 "arrive_minute": round(item.arrive_minute, 6)}
                for item in self.traversals
            ],
        }


def _heuristic(graph: RoadGraph, target: str, period: str):
    """Return an admissible heuristic function for one target."""

    factor = graph.minutes_per_km(period)
    target_node = graph.nodes.get(target)
    if not graph.geometry_ok or target_node is None or not target_node.has_position:
        return None

    def estimate(node_id: str) -> float:
        if not target_node.has_position:
            return 0.0
        node = graph.nodes.get(node_id)
        if node is None or not node.has_position:
            return 0.0
        return math.hypot(node.x_km - target_node.x_km, node.y_km - target_node.y_km) * factor

    return estimate


def _search(
    graph: RoadGraph,
    source: str,
    targets: Set[str],
    period: str,
    schedule: ClosureSchedule,
    depart_minute: float,
    algorithm: str,
    heuristic=None,
) -> Tuple[Dict[str, float], Dict[str, float], Dict[str, Tuple[str, object]], int]:
    """Label-setting search; returns arrival/km labels and parent pointers."""

    best_arrival: Dict[str, float] = {source: float(depart_minute)}
    best_km: Dict[str, float] = {source: 0.0}
    parent: Dict[str, Tuple[str, object]] = {}
    counter = itertools.count()
    first_priority = best_arrival[source] + (heuristic(source) if heuristic else 0.0)
    queue: List[Tuple[float, float, float, int, str]] = [
        (first_priority, best_arrival[source], 0.0, next(counter), source)
    ]
    expanded = 0
    settled: Set[str] = set()

    while queue:
        _, arrival, km, _, node = heapq.heappop(queue)
        if node in settled:
            continue
        known = best_arrival.get(node)
        if known is None or arrival > known + EPS:
            continue
        if abs(arrival - known) <= EPS and km > best_km.get(node, math.inf) + EPS:
            continue
        settled.add(node)
        expanded += 1
        if node in targets and targets <= settled:
            break
        for edge in graph.outgoing.get(node, ()):
            if schedule.is_closed(edge.id, arrival):
                continue
            next_arrival = arrival + edge.minutes(period)
            next_km = km + edge.distance_km
            previous = best_arrival.get(edge.target)
            previous_km = best_km.get(edge.target, math.inf)
            better = (
                previous is None
                or next_arrival < previous - EPS
                or (abs(next_arrival - previous) <= EPS and next_km < previous_km - EPS)
            )
            if not better:
                continue
            best_arrival[edge.target] = next_arrival
            best_km[edge.target] = next_km
            parent[edge.target] = (node, edge)
            priority = next_arrival + (heuristic(edge.target) if heuristic else 0.0)
            heapq.heappush(queue, (priority, next_arrival, next_km, next(counter), edge.target))

    return best_arrival, best_km, parent, expanded


def _reconstruct(
    graph: RoadGraph,
    parent: Dict[str, Tuple[str, object]],
    source: str,
    target: str,
    period: str,
    depart_minute: float,
    algorithm: str,
    expanded: int,
) -> Optional[SearchResult]:
    if target != source and target not in parent:
        return None
    edges = []
    node = target
    while node != source:
        previous, edge = parent[node]
        edges.append(edge)
        node = previous
    edges.reverse()

    traversals: List[Traversal] = []
    node_ids: List[str] = [source]
    minute = depart_minute
    distance = 0.0
    for edge in edges:
        arrive = minute + edge.minutes(period)
        traversals.append(Traversal(edge.id, edge.source, edge.target, minute, arrive, edge.distance_km))
        node_ids.append(edge.target)
        distance += edge.distance_km
        minute = arrive
    return SearchResult(
        source=source,
        target=target,
        period=period,
        algorithm=algorithm,
        edge_ids=tuple(edge.id for edge in edges),
        node_ids=tuple(node_ids),
        distance_km=distance,
        depart_minute=depart_minute,
        arrival_minute=minute,
        traversals=tuple(traversals),
        expanded=expanded,
    )


def shortest_path(
    graph: RoadGraph,
    source: str,
    target: str,
    period: str,
    schedule: Optional[ClosureSchedule] = None,
    depart_minute: float = 0.0,
    algorithm: str = "dijkstra",
) -> Optional[SearchResult]:
    """Fastest path from ``source`` to ``target`` starting at ``depart_minute``.

    Returns ``None`` when no path exists (disconnected graph or all routes
    blocked).  Ties are broken by fewer kilometres, matching the evaluator.
    """

    if algorithm not in ALGORITHMS:
        raise CaseError(f"Unknown algorithm {algorithm!r}; expected one of {', '.join(ALGORITHMS)}")
    if period not in PERIODS:
        raise CaseError(f"Unknown period {period!r}")
    graph.require_node(source)
    graph.require_node(target)
    schedule = schedule or ClosureSchedule.empty()
    if source == target:
        return SearchResult(source, target, period, algorithm, (), (source,), 0.0,
                            depart_minute, depart_minute, (), 0)

    heuristic = _heuristic(graph, target, period) if algorithm == "astar" else None
    best_arrival, _, parent, expanded = _search(
        graph, source, {target}, period, schedule, depart_minute, algorithm, heuristic
    )
    return _reconstruct(graph, parent, source, target, period, depart_minute, algorithm, expanded)


def shortest_paths_to_many(
    graph: RoadGraph,
    source: str,
    targets: Iterable[str],
    period: str,
    schedule: Optional[ClosureSchedule] = None,
    depart_minute: float = 0.0,
) -> Dict[str, Optional[SearchResult]]:
    """One-to-many search (useful for planner look-ahead and benchmarks)."""

    graph.require_node(source)
    target_set = {target for target in targets}
    for target in target_set:
        graph.require_node(target)
    schedule = schedule or ClosureSchedule.empty()
    if not target_set:
        return {}
    best_arrival, _, parent, expanded = _search(
        graph, source, target_set, period, schedule, depart_minute, "dijkstra", None
    )
    results: Dict[str, Optional[SearchResult]] = {}
    for target in target_set:
        result = _reconstruct(graph, parent, source, target, period, depart_minute,
                              "dijkstra", expanded)
        results[target] = result
    return results


def check_path(
    graph: RoadGraph,
    edge_ids: Sequence[str],
    source: str,
    target: str,
    period: str,
    schedule: Optional[ClosureSchedule] = None,
    depart_minute: float = 0.0,
) -> Tuple[bool, List[str], float, float]:
    """Validate a hand-made path exactly like the evaluator does.

    Returns ``(ok, problems, arrival_minute, distance_km)``.
    """

    schedule = schedule or ClosureSchedule.empty()
    problems: List[str] = []
    node = source
    minute = depart_minute
    distance = 0.0
    for edge_id in edge_ids:
        edge = graph.edges.get(edge_id)
        if edge is None:
            problems.append(f"unknown edge {edge_id!r}")
            return False, problems, minute, distance
        if edge.source != node:
            problems.append(f"edge {edge_id!r} starts at {edge.source!r}, expected {node!r}")
            return False, problems, minute, distance
        if schedule.is_closed(edge_id, minute):
            problems.append(f"edge {edge_id!r} is closed at minute {minute:g}")
            return False, problems, minute, distance
        minute += edge.minutes(period)
        distance += edge.distance_km
        node = edge.target
    if node != target:
        problems.append(f"path ends at {node!r}, expected {target!r}")
    return not problems, problems, minute, distance
