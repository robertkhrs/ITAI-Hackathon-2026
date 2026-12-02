"""Load and validate v2 scooter-rebalancing cases (participant 2 / router).

The official case format lives in ``Benchmakrs/benchmarks_v2`` and is described in
``Benchmakrs/benchmarks_v2/README.md``.  This module is deliberately a little more
tolerant than the evaluator: field aliases from the team README
(``stations``/``zones``, ``available``/``current``, ``trucks``/``vans``,
``daytime``/``day``) are accepted, so the planner and the simulation can feed the
router without extra glue.  ``Case.validate(strict=True)`` reproduces the
evaluator checks and is used before a solution is submitted.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

PERIODS = ("morning", "daytime", "evening", "night")
WINDOWS = dict(zip(PERIODS, (180, 420, 300, 540)))
EPS = 1e-9
_PERIOD_ALIASES = {"day": "daytime", "morning": "morning", "daytime": "daytime",
                   "evening": "evening", "night": "night"}


class CaseError(ValueError):
    """Raised when a case cannot be interpreted as a v2 benchmark."""


def normalize_period(value: Any) -> str:
    """Map a period name/alias to one of :data:`PERIODS`."""
    key = str(value).strip().lower()
    key = _PERIOD_ALIASES.get(key, key)
    if key not in PERIODS:
        raise CaseError(f"Unknown period {value!r}; expected one of {', '.join(PERIODS)}")
    return key


def _get(mapping: Mapping[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
    return default


def _positive(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise CaseError(f"{label} must be a positive finite number, got {value!r}")
    return float(value)


def _integer(value: Any, label: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise CaseError(f"{label} must be an integer >= {minimum}, got {value!r}")
    return value


def _as_list(value: Any, label: str) -> List[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise CaseError(f"{label} must be a list, got {type(value).__name__}")
    return value


@dataclass(frozen=True)
class Node:
    """A graph node.  Coordinates are optional and only used by A* and plots."""

    id: str
    x_km: Optional[float] = None
    y_km: Optional[float] = None

    @property
    def has_position(self) -> bool:
        return self.x_km is not None and self.y_km is not None


@dataclass(frozen=True)
class Edge:
    """A directed road with one travel time per period."""

    id: str
    source: str
    target: str
    distance_km: float
    travel_minutes: Mapping[str, float]
    name: Optional[str] = None

    def minutes(self, period: str) -> float:
        try:
            return float(self.travel_minutes[period])
        except KeyError:
            raise CaseError(f"Edge {self.id!r} has no travel time for period {period!r}") from None


@dataclass(frozen=True)
class Station:
    id: str
    node_id: str
    available: int
    target: int
    kind: Optional[str] = None

    @property
    def balance(self) -> int:
        """Positive means a surplus (pickup candidate), negative a deficit."""

        return self.available - self.target


@dataclass(frozen=True)
class Truck:
    id: str
    start_node_id: str
    capacity: int = 10
    initial_load: int = 0


@dataclass(frozen=True)
class Closure:
    """Road closure: all listed edges become unavailable from ``at_minute``."""

    at_minute: float
    edge_ids: Tuple[str, ...]


@dataclass
class Case:
    """A parsed benchmark case: graph, period, stations, trucks and events."""

    id: str
    period: str
    deadline_minutes: float
    nodes: Dict[str, Node]
    edges: Dict[str, Edge]
    stations: Dict[str, Station]
    trucks: Dict[str, Truck]
    events: Tuple[Closure, ...]
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)
    warnings: Tuple[str, ...] = ()

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, source: "str | Path | Mapping[str, Any]", strict: bool = False) -> "Case":
        """Parse a case from a path or an already-decoded mapping.

        ``strict=True`` also runs the full evaluator validation (150-200 scooters,
        2-5 trucks, matching stock/target totals, valid events).  The router only
        needs the graph, so the default is the lighter graph validation.
        """

        raw, warnings = _read_case(source)
        period = _parse_period(raw, warnings)

        nodes = _parse_nodes(raw)
        edges = _parse_edges(raw, period)
        for edge in edges.values():
            if edge.source not in nodes or edge.target not in nodes:
                raise CaseError(f"Edge {edge.id!r} references an unknown node")
            if edge.source == edge.target:
                raise CaseError(f"Edge {edge.id!r} is a self-loop")

        stations = _parse_stations(raw, nodes)
        trucks = _parse_trucks(raw, nodes)
        events = _parse_events(raw, edges)

        declared = raw.get("deadline_minutes", WINDOWS.get(period, 0))
        try:
            deadline = _positive(declared, "deadline_minutes")
        except CaseError:
            deadline = float(WINDOWS.get(period, 0))

        case = cls(
            id=str(raw.get("id", "unnamed")),
            period=period,
            deadline_minutes=deadline,
            nodes=nodes,
            edges=edges,
            stations=stations,
            trucks=trucks,
            events=events,
            raw=dict(raw),
            warnings=tuple(warnings),
        )
        if strict:
            case.validate(strict=True)
        return case

    # ----------------------------------------------------------------- helpers
    def with_period(self, period: str) -> "Case":
        """Return a shallow copy that uses another period's travel times."""

        period = normalize_period(period)
        copy = Case(
            id=self.id, period=period, deadline_minutes=self.deadline_minutes,
            nodes=self.nodes, edges=self.edges, stations=self.stations,
            trucks=self.trucks, events=self.events, raw=self.raw,
            warnings=self.warnings,
        )
        return copy

    @property
    def stock_total(self) -> int:
        return sum(station.available for station in self.stations.values())

    @property
    def station_by_node(self) -> Dict[str, Station]:
        return {station.node_id: station for station in self.stations.values()}

    @property
    def window_minutes(self) -> int:
        return WINDOWS[self.period]

    def edge(self, edge_id: str) -> Edge:
        try:
            return self.edges[edge_id]
        except KeyError:
            raise CaseError(f"Unknown edge {edge_id!r}") from None

    def outgoing(self) -> Dict[str, Tuple[Edge, ...]]:
        grouped: Dict[str, List[Edge]] = {node_id: [] for node_id in self.nodes}
        for edge in self.edges.values():
            grouped[edge.source].append(edge)
        return {node_id: tuple(items) for node_id, items in grouped.items()}

    def summary(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "period": self.period,
            "deadline_minutes": self.deadline_minutes,
            "nodes": len(self.nodes),
            "edges": len(self.edges),
            "stations": len(self.stations),
            "trucks": len(self.trucks),
            "events": len(self.events),
            "stock": self.stock_total,
            "warnings": list(self.warnings),
        }

    # -------------------------------------------------------------- validation
    def validate(self, strict: bool = True) -> None:
        """Reproduce the evaluator's constraints with readable messages."""

        if len(self.nodes) == 0:
            raise CaseError("Case has no nodes")
        if len(self.edges) == 0:
            raise CaseError("Case has no edges")
        if self.period not in PERIODS:
            raise CaseError(f"Invalid period {self.period!r}")
        if self.deadline_minutes > WINDOWS[self.period] + EPS:
            raise CaseError(
                f"deadline {self.deadline_minutes:g} runs past the {self.period} window "
                f"({WINDOWS[self.period]} min)"
            )
        if not strict:
            return

        raw = self.raw
        if raw.get("version") != 2 or raw.get("distance_model") != "weighted_graph":
            raise CaseError("Expected a version 2 weighted-graph case")
        if raw.get("day_type", "weekday") != "weekday":
            raise CaseError("Only weekday cases are supported")
        if not 150 <= self.stock_total <= 200:
            raise CaseError(f"Expected 150-200 scooters, got {self.stock_total}")
        if self.stock_total != sum(station.target for station in self.stations.values()):
            raise CaseError("Sum of station targets must equal the initial stock")
        if not 2 <= len(self.trucks) <= 5:
            raise CaseError(f"Expected 2-5 trucks, got {len(self.trucks)}")
        for truck in self.trucks.values():
            if truck.capacity != 10 or truck.initial_load != 0:
                raise CaseError(f"Truck {truck.id!r} must start empty with capacity 10")
        for event in self.events:
            if event.at_minute >= self.deadline_minutes:
                raise CaseError(f"Closure at minute {event.at_minute:g} is outside the deadline")
            if not event.edge_ids:
                raise CaseError("Closure without edges")


# ---------------------------------------------------------------- parse helpers
def _read_case(source: "str | Path | Mapping[str, Any]") -> Tuple[Dict[str, Any], List[str]]:
    if isinstance(source, Mapping):
        return dict(source), []
    path = Path(source)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise CaseError(f"Cannot read case {path}: {error}") from None
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as error:
        raise CaseError(f"{path} is not valid JSON: {error}") from None
    if not isinstance(raw, dict):
        raise CaseError(f"{path} must contain a JSON object")
    return raw, []


def _parse_period(raw: Mapping[str, Any], warnings: List[str]) -> str:
    declared = _get(raw, "period", "time_slot", "slot")
    if declared is None:
        declared = "morning"
        warnings.append("Case has no 'period'; defaulting to 'morning'")
    return normalize_period(declared)


def _parse_nodes(raw: Mapping[str, Any]) -> Dict[str, Node]:
    items = _as_list(_get(raw, "nodes", "vertices", "graph_nodes"), "nodes")
    if not items and isinstance(raw.get("graph"), Mapping):
        graph = raw["graph"]
        items = _as_list(_get(graph, "nodes", "vertices"), "graph.nodes")
    nodes: Dict[str, Node] = {}
    for item in items:
        if not isinstance(item, Mapping):
            raise CaseError("Every node must be an object")
        node_id = _get(item, "id", "node_id", "name")
        if not isinstance(node_id, str) or not node_id:
            raise CaseError(f"Invalid node id: {node_id!r}")
        if node_id in nodes:
            raise CaseError(f"Repeated node id {node_id!r}")
        x = _get(item, "x_km", "x", "lon", "longitude")
        y = _get(item, "y_km", "y", "lat", "latitude")
        if x is None or y is None:
            x = y = None
        nodes[node_id] = Node(node_id, None if x is None else float(x), None if y is None else float(y))
    if not nodes:
        raise CaseError("Case has no nodes")
    return nodes


def _parse_edges(raw: Mapping[str, Any], period: str) -> Dict[str, Edge]:
    items = _as_list(_get(raw, "edges", "roads", "arcs", "links"), "edges")
    if not items and isinstance(raw.get("graph"), Mapping):
        items = _as_list(_get(raw["graph"], "edges", "roads"), "graph.edges")
    edges: Dict[str, Edge] = {}
    for item in items:
        if not isinstance(item, Mapping):
            raise CaseError("Every edge must be an object")
        source = _get(item, "from", "u", "source", "src", "from_node", "tail")
        target = _get(item, "to", "v", "target", "dst", "to_node", "head")
        if not isinstance(source, str) or not isinstance(target, str):
            raise CaseError(f"Edge without string endpoints: {item!r}")
        edge_id = _get(item, "id", "edge_id", "eid") or f"{source}->{target}"
        if edge_id in edges:
            raise CaseError(f"Repeated edge id {edge_id!r}")
        distance = _distance_km(item, edge_id)
        minutes = _travel_minutes(item, period, edge_id)
        edges[edge_id] = Edge(str(edge_id), source, target, distance, minutes,
                              _get(item, "name", "road"))
    if not edges:
        raise CaseError("Case has no edges")
    return edges


def _distance_km(item: Mapping[str, Any], edge_id: str) -> float:
    for name in ("distance_km", "length_km", "km"):
        if name in item:
            return _positive(item[name], f"{edge_id}.{name}")
    for name in ("distance_m", "length_m", "meters"):
        if name in item:
            return _positive(item[name], f"{edge_id}.{name}") / 1000.0
    for name in ("length", "distance"):
        if name in item:
            return _positive(item[name], f"{edge_id}.{name}")
    if "weight" in item:
        kind = str(item.get("weight_type", "time")).lower()
        if "km" in kind or "dist" in kind or "length" in kind:
            return _positive(item["weight"], f"{edge_id}.weight")
    raise CaseError(f"Edge {edge_id!r} has no distance")


def _travel_minutes(item: Mapping[str, Any], period: str, edge_id: str) -> Dict[str, float]:
    table = _get(item, "travel_minutes", "minutes", "time_minutes", "travel_time")
    if isinstance(table, Mapping):
        normalized = {normalize_period(key): _positive(value, f"{edge_id}.{key}")
                      for key, value in table.items()}
        missing = [name for name in PERIODS if name not in normalized]
        if missing:
            raise CaseError(f"Edge {edge_id!r} is missing travel times for {missing}")
        return normalized
    seconds = _get(item, "travel_seconds", "time_s", "seconds")
    if seconds is not None:
        per_period = {name: _positive(seconds, f"{edge_id}.{name}") / 60.0 for name in PERIODS}
        return per_period
    value = _get(item, "travel_minutes", "time_min", "duration_min", "weight")
    if value is not None:
        minutes = _positive(value, f"{edge_id}.travel_minutes")
        return {name: minutes for name in PERIODS}
    speed = _get(item, "speed_kmh", "speed")
    if speed is not None:
        speed = _positive(speed, f"{edge_id}.speed")
        distance = _distance_km(item, edge_id)
        return {name: distance / speed * 60.0 for name in PERIODS}
    raise CaseError(f"Edge {edge_id!r} has no travel times and no speed")


def _parse_stations(raw: Mapping[str, Any], nodes: Mapping[str, Node]) -> Dict[str, Station]:
    items = _as_list(_get(raw, "stations", "zones", "parking", "parking_lots"), "stations")
    stations: Dict[str, Station] = {}
    for item in items:
        if not isinstance(item, Mapping):
            raise CaseError("Every station must be an object")
        station_id = _get(item, "id", "station_id", "zone_id")
        node_id = _get(item, "node_id", "node", "graph_node", "at_node")
        if not isinstance(station_id, str) or not station_id:
            raise CaseError(f"Invalid station id: {station_id!r}")
        if station_id in stations:
            raise CaseError(f"Repeated station id {station_id!r}")
        if node_id not in nodes:
            raise CaseError(f"Station {station_id!r} references unknown node {node_id!r}")
        available = _integer(_get(item, "available", "current", "scooters", "stock", default=0),
                             f"{station_id}.available")
        target = _integer(_get(item, "target", "desired", "target_stock", default=0),
                          f"{station_id}.target")
        stations[station_id] = Station(station_id, str(node_id), available, target,
                                       _get(item, "kind", "type"))
    return stations


def _parse_trucks(raw: Mapping[str, Any], nodes: Mapping[str, Node]) -> Dict[str, Truck]:
    items = _as_list(_get(raw, "trucks", "vans", "vehicles"), "trucks")
    trucks: Dict[str, Truck] = {}
    for item in items:
        if not isinstance(item, Mapping):
            raise CaseError("Every truck must be an object")
        truck_id = _get(item, "id", "truck_id", "van_id")
        start = _get(item, "start_node_id", "start", "start_node", "node_id", "position")
        if not isinstance(truck_id, str) or not truck_id:
            raise CaseError(f"Invalid truck id: {truck_id!r}")
        if truck_id in trucks:
            raise CaseError(f"Repeated truck id {truck_id!r}")
        if start not in nodes:
            raise CaseError(f"Truck {truck_id!r} starts at unknown node {start!r}")
        capacity = _integer(_get(item, "capacity", default=10), f"{truck_id}.capacity", minimum=1)
        initial = _integer(_get(item, "initial_load", "load", default=0), f"{truck_id}.initial_load")
        trucks[truck_id] = Truck(truck_id, str(start), capacity, initial)
    return trucks


def _parse_events(raw: Mapping[str, Any], edges: Mapping[str, Edge]) -> Tuple[Closure, ...]:
    items = _as_list(_get(raw, "events", "closures", "closed_edges"), "events")
    events: List[Closure] = []
    for item in items:
        if isinstance(item, str):
            events.append(Closure(0.0, (item,)))
            continue
        if not isinstance(item, Mapping):
            raise CaseError("Every event must be an object")
        at = _get(item, "at_minute", "minute", "at", "time")
        if at is None:
            raise CaseError("Event without at_minute")
        at = _positive(at, "event.at_minute")
        ids = _get(item, "edge_ids", "edges", "edge")
        if isinstance(ids, str):
            ids = [ids]
        ids = tuple(str(edge_id) for edge_id in _as_list(ids, "event.edge_ids"))
        if not ids:
            raise CaseError("Event without edges")
        if len(set(ids)) != len(ids):
            raise CaseError(f"Repeated edge in event at minute {at:g}")
        for edge_id in ids:
            if edge_id not in edges:
                raise CaseError(f"Event references unknown edge {edge_id!r}")
        events.append(Closure(at, ids))
    events.sort(key=lambda event: event.at_minute)
    return tuple(events)


def parse_plan(plan: "Mapping[str, Any] | Sequence[Mapping[str, Any]]") -> Dict[str, List[Dict[str, Any]]]:
    """Normalize a planner output into ``{truck_id: [stop, ...]}``.

    Accepts the evaluator shape ``{"routes": [{"truck_id": ..., "stops": [...]}]}``
    and the plan-file shape ``{"routes": {"v0": [...]}}``.
    """

    if isinstance(plan, Mapping):
        routes = plan.get("routes", plan)
    else:
        routes = plan
    result: Dict[str, List[Dict[str, Any]]] = {}
    if isinstance(routes, Mapping):
        for truck_id, stops in routes.items():
            result[str(truck_id)] = _normalize_stops(stops, str(truck_id))
    elif isinstance(routes, Sequence) and not isinstance(routes, (str, bytes)):
        for item in routes:
            if not isinstance(item, Mapping):
                raise CaseError("Every plan route must be an object")
            truck_id = _get(item, "truck_id", "truck", "van_id", "id")
            if truck_id is None:
                raise CaseError("Plan route without truck_id")
            stops = _get(item, "stops", "route", "visits", default=[])
            result[str(truck_id)] = _normalize_stops(stops, str(truck_id))
    else:
        raise CaseError("Plan must be a dict or a list of routes")
    return result


def _normalize_stops(stops: Any, truck_id: str) -> List[Dict[str, Any]]:
    stops = _as_list(stops, f"stops of {truck_id}")
    normalized: List[Dict[str, Any]] = []
    for stop in stops:
        if not isinstance(stop, Mapping):
            raise CaseError(f"Every stop of {truck_id!r} must be an object")
        station_id = _get(stop, "station_id", "station", "zone_id", "id")
        if station_id is None:
            raise CaseError(f"Stop of {truck_id!r} without station_id")
        item: Dict[str, Any] = {"station_id": str(station_id)}
        for key in ("pickup", "drop"):
            value = _get(stop, key, *({"pickup": ("pick_up", "load"), "drop": ("dropoff", "unload")}[key]))
            if value is not None:
                item[key] = _integer(value, f"{truck_id}.{station_id}.{key}")
        if "edge_ids" in stop:
            item["edge_ids"] = [str(edge) for edge in _as_list(stop["edge_ids"], "edge_ids")]
        normalized.append(item)
    return normalized
