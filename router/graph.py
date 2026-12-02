"""Immutable directed road graph used by the search algorithms."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Tuple

from .model import Case, Edge, Node, CaseError


@dataclass(frozen=True)
class RoadGraph:
    """Adjacency-indexed directed graph with per-period travel times."""

    nodes: Mapping[str, Node]
    edges: Mapping[str, Edge]
    outgoing: Mapping[str, Tuple[Edge, ...]]
    incoming: Mapping[str, Tuple[Edge, ...]]
    max_km_per_minute: Mapping[str, float]
    geometry_ok: bool = False

    @classmethod
    def from_case(cls, case: Case) -> "RoadGraph":
        outgoing: Dict[str, list] = {node_id: [] for node_id in case.nodes}
        incoming: Dict[str, list] = {node_id: [] for node_id in case.nodes}
        for edge in case.edges.values():
            outgoing[edge.source].append(edge)
            incoming[edge.target].append(edge)
        speeds = {}
        for period in case.edges[next(iter(case.edges))].travel_minutes:
            speeds[period] = max(
                (edge.distance_km / edge.travel_minutes[period] for edge in case.edges.values()),
                default=1.0,
            )
        geometry_ok = all(node.has_position for node in case.nodes.values())
        if geometry_ok:
            for edge in case.edges.values():
                start, end = case.nodes[edge.source], case.nodes[edge.target]
                straight = math.hypot(start.x_km - end.x_km, start.y_km - end.y_km)
                if straight > edge.distance_km + 1e-9:
                    geometry_ok = False
                    break
        return cls(
            nodes=case.nodes,
            edges=case.edges,
            outgoing={key: tuple(value) for key, value in outgoing.items()},
            incoming={key: tuple(value) for key, value in incoming.items()},
            max_km_per_minute=speeds,
            geometry_ok=geometry_ok,
        )

    # ---------------------------------------------------------------- helpers
    def require_node(self, node_id: str) -> Node:
        try:
            return self.nodes[node_id]
        except KeyError:
            raise CaseError(f"Unknown node {node_id!r}") from None

    def euclid_km(self, left: str, right: str) -> Optional[float]:
        a, b = self.nodes.get(left), self.nodes.get(right)
        if a is None or b is None or not a.has_position or not b.has_position:
            return None
        return math.hypot(a.x_km - b.x_km, a.y_km - b.y_km)

    def minutes_per_km(self, period: str) -> float:
        """Lower bound on minutes per kilometre, used by the A* heuristic."""

        speed = self.max_km_per_minute.get(period, 1.0)
        return 1.0 / speed if speed > 0 else 1.0

