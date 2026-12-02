"""Run all vans on one virtual clock."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from functools import lru_cache
from heapq import heappop, heappush
from math import isfinite

from router import Case, CaseError, ClosureSchedule, Router, check_path, parse_plan
from router.model import EPS


DEFAULT_ALGORITHM = "astar"


def plan_with_router(raw_case, algorithm=DEFAULT_ALGORITHM):
    """Ask the team planner for stops using travel costs on open roads."""
    from planner import plan_routes

    case = Case.load(raw_case)
    router = Router(replace(case, events=(), raw={}), algorithm=algorithm)

    # Travel times on open roads only depend on the period and the two nodes.
    @lru_cache(maxsize=None)
    def open_cost(source, target):
        return router.travel_cost(source, target)

    def travel_cost(source, target, _minute):
        return open_cost(source, target)

    return plan_routes(raw_case, travel_cost)


@dataclass
class _Van:
    truck_id: str
    node_id: str
    capacity: int
    load: int
    stops: list[dict]
    minute: float = 0.0
    stop_index: int = 0
    distance_km: float = 0.0
    edge_id: str | None = None
    arrival_minute: float | None = None
    path: deque[str] | None = None
    leg_edges: list[str] = field(default_factory=list)
    traveled_edges: list[str] = field(default_factory=list)
    completed_stops: list[dict] = field(default_factory=list)
    status: str = "ready"
    error: str | None = None


class Simulator:
    """Drive a v2 stop plan. The default mode only sees reported closures."""

    def __init__(self, case, plan, *, mode="reactive", algorithm=DEFAULT_ALGORITHM):
        self.case = case if isinstance(case, Case) else Case.load(case)
        if mode not in ("reactive", "anticipative"):
            raise ValueError(f"Unknown simulation mode {mode!r}")
        schedule = (ClosureSchedule.from_case(self.case) if mode == "anticipative"
                    else ClosureSchedule.empty())
        road_case = replace(self.case, events=(), raw={})
        self._router = Router(road_case, schedule=schedule, algorithm=algorithm)
        self.mode = mode
        self.minute = 0.0
        self._vans = {}
        self._stock = {sid: station.available for sid, station in self.case.stations.items()}
        self._closed = set()
        self._last_entry = {}
        self._moves = []
        self._closures = []
        self._added = []
        self._journal = []
        self._reroute_count = 0

        routes = parse_plan(plan)
        raw_routes = plan.get("routes", plan) if isinstance(plan, Mapping) else plan
        if len(raw_routes) != len(routes):
            raise CaseError("The plan repeats a truck")
        for truck_id in routes:
            if truck_id not in self.case.trucks:
                raise CaseError(f"Unknown truck {truck_id!r}")

        for truck_id, truck in sorted(self.case.trucks.items()):
            if not 0 <= truck.initial_load <= truck.capacity:
                raise CaseError(f"Invalid initial load for {truck_id!r}")
            stops = routes.get(truck_id, [])
            self._check_stops(truck, stops)
            self._vans[truck_id] = _Van(
                truck_id, truck.start_node_id, truck.capacity, truck.initial_load, stops
            )
            heappush(self._moves, (0.0, truck_id))
        self._initial_total = self._scooter_total()
        for index, event in enumerate(self.case.events):
            heappush(self._closures, (event.at_minute, index, "case", event.edge_ids))

    def _check_stops(self, truck, stops):
        node = truck.start_node_id
        for stop in stops:
            station_id = stop["station_id"]
            if station_id not in self.case.stations:
                raise CaseError(f"Unknown station {station_id!r}")
            target = self.case.stations[station_id].node_id
            if "edge_ids" in stop:
                ok, problems, _, _ = check_path(
                    self._router.graph, stop["edge_ids"], node, target, self.case.period
                )
                if not ok:
                    raise CaseError(f"{truck.id} to {station_id}: {problems[0]}")
            node = target

    @property
    def done(self):
        """All vans have finished or stopped with an error."""
        return not self._moves

    def _log(self, kind, **data):
        self._journal.append({"type": kind, "at_minute": self.minute, **data})

    def add_closure(self, edge_ids, at_minute=None):
        """Queue a new closure. Use the current minute if no time is given."""
        minute = self.minute if at_minute is None else at_minute
        if (type(minute) not in (int, float) or not isfinite(minute)
                or not 0 < minute < self.case.deadline_minutes or minute < self.minute):
            raise ValueError("Closure time must be current or future, within the v2 time window")
        ids = (edge_ids,) if isinstance(edge_ids, str) else tuple(edge_ids)
        if not ids or any(edge not in self.case.edges for edge in ids) or len(set(ids)) != len(ids):
            raise ValueError("Use a nonempty list of different edge IDs from the case")
        if any(self._last_entry.get(edge, -float("inf")) + EPS >= minute for edge in ids):
            raise ValueError("A van already entered a listed edge at this closure time")
        event = {"at_minute": minute, "edge_ids": list(ids)}
        index = len(self.case.events) + len(self._added)
        self._added.append(event)
        heappush(self._closures, (minute, index, "live", ids))
        return deepcopy(event)

    def _next_minute(self):
        move = self._moves[0][0] if self._moves else float("inf")
        closure = self._closures[0][0] if self._closures else float("inf")
        return min(move, closure)

    def _advance(self, minute, include_at=True):
        while self._moves or self._closures:
            next_minute = self._next_minute()
            if next_minute > minute or (next_minute == minute and not include_at):
                break
            self.minute = next_minute
            # Match the evaluator tolerance for a road entry near a closure.
            van_ready = self._moves and self._moves[0][0] == self.minute
            closure_limit = self.minute + EPS if van_ready else self.minute
            while self._closures and self._closures[0][0] <= closure_limit:
                scheduled, _, source, edge_ids = heappop(self._closures)
                self._closed.update(edge_ids)
                self._log("road_closure", edge_ids=list(edge_ids), source=source,
                          scheduled_minute=scheduled)
            if van_ready:
                _, truck_id = heappop(self._moves)
                self._drive(self._vans[truck_id])

    def advance_to(self, minute, *, include_at=True):
        """Move the clock and return the new log entries."""
        if (type(minute) not in (int, float) or not isfinite(minute)
                or not self.minute <= minute <= self.case.deadline_minutes + EPS):
            raise ValueError("Choose a minute from the current time to the deadline")
        start = len(self._journal)
        self._advance(minute, include_at)
        self.minute = minute
        return deepcopy(self._journal[start:])

    def step(self):
        """Handle the next time with a closure or van action."""
        if self.done:
            return []
        return self.advance_to(self._next_minute())

    def run(self):
        """Run until all vans have finished or failed. Return current metrics."""
        while not self.done:
            self._advance(self._next_minute())
        return self.metrics()

    def forecast(self):
        """Complete a copy of the reactive run using only reported closures."""
        if self.mode != "reactive":
            raise ValueError("A live forecast requires a reactive simulation")
        projected = deepcopy(self)
        projected._closures.clear()
        projected.run()
        return projected

    def _drive(self, van):
        if van.edge_id is not None:
            edge = self.case.edges[van.edge_id]
            van.node_id = edge.target
            van.leg_edges.append(edge.id)
            van.traveled_edges.append(edge.id)
            van.distance_km += edge.distance_km
            van.edge_id = van.arrival_minute = None
            self._log("edge_arrival", truck_id=van.truck_id, edge_id=edge.id,
                      node_id=van.node_id)
        van.minute = self.minute
        while van.stop_index < len(van.stops):
            stop = van.stops[van.stop_index]
            station_id = stop["station_id"]
            target = self.case.stations[station_id].node_id
            if not self._choose_path(van, stop, target):
                return
            if van.path:
                self._depart(van, station_id)
                return
            if not self._serve_stop(van, stop):
                return
        self._finish(van, "van still has scooters" if van.load else None)

    def _choose_path(self, van, stop, target):
        if van.path is None:
            if "edge_ids" in stop:
                van.path = deque(stop["edge_ids"])
            else:
                route = self._router.route(van.node_id, target, self.minute, closed=self._closed)
                if not route.ok:
                    self._finish(van, route.error)
                    return False
                van.path = deque(route.edge_ids)
            self._log("route", truck_id=van.truck_id, node_id=van.node_id,
                      station_id=stop["station_id"], new_route=list(van.path))

        blocked = self._closed.intersection(van.path)
        if not blocked:
            return True
        plan = self._router.replan(van.node_id, [target], self.minute, closed=self._closed)
        new_route = list(plan.legs[0].edge_ids) if plan.ok else None
        self._log("reroute", truck_id=van.truck_id, node_id=van.node_id,
                  station_id=stop["station_id"], closed_edge_ids=sorted(blocked),
                  old_route=list(van.path), new_route=new_route, load=van.load)
        if not plan.ok:
            self._finish(van, plan.error)
            return False
        self._reroute_count += 1
        van.path = deque(new_route)
        return True

    def _depart(self, van, station_id):
        edge = self.case.edges[van.path[0]]
        arrival = self.minute + edge.minutes(self.case.period)
        if arrival > self.case.deadline_minutes + EPS:
            self._finish(van, f"deadline exceeded on {edge.id} to {station_id} (ETA {arrival:g})")
            return
        van.path.popleft()
        van.edge_id = edge.id
        van.arrival_minute = arrival
        van.status = "driving"
        self._last_entry[edge.id] = self.minute
        heappush(self._moves, (arrival, van.truck_id))
        self._log("edge_departure", truck_id=van.truck_id, edge_id=edge.id,
                  from_node=edge.source, to_node=edge.target, arrive_minute=arrival)

    def _serve_stop(self, van, stop):
        station_id = stop["station_id"]
        drop, pickup = stop.get("drop", 0), stop.get("pickup", 0)
        stock = self._stock[station_id]
        if drop > van.load or pickup > stock + drop:
            self._finish(van, f"insufficient stock or load at {station_id}")
            return False
        if van.load - drop + pickup > van.capacity:
            self._finish(van, f"capacity exceeded at {station_id}")
            return False
        for kind, amount, change in (("drop", drop, -drop), ("pickup", pickup, pickup)):
            if amount:
                van.load += change
                self._stock[station_id] -= change
                if self._scooter_total() != self._initial_total:
                    raise RuntimeError("Scooter total changed")
                self._log(kind, truck_id=van.truck_id, station_id=station_id, amount=amount,
                          load=van.load, station_stock=self._stock[station_id])
        van.completed_stops.append({
            "station_id": station_id, "pickup": pickup, "drop": drop, "edge_ids": van.leg_edges,
        })
        van.stop_index += 1
        van.leg_edges = []
        van.path = None
        self._log("stop", truck_id=van.truck_id, station_id=station_id)
        return True

    def _finish(self, van, error):
        van.error = error
        van.status = "failed" if error else "finished"
        self._log("finish", truck_id=van.truck_id, status=van.status, error=error, load=van.load)

    def _scooter_total(self):
        return sum(self._stock.values()) + sum(van.load for van in self._vans.values())

    def metrics(self):
        """Return the travel totals and the current level of completion."""
        unmet = sum(max(0, s.target - self._stock[s.id]) for s in self.case.stations.values())
        errors = [f"{v.truck_id}: {v.error}" for v in self._vans.values() if v.error]
        return {
            "makespan_minutes": max((v.minute for v in self._vans.values()), default=0.0),
            "distance_km": sum(v.distance_km for v in self._vans.values()),
            "unmet_target": unmet,
            "complete": self.done and not errors and unmet == 0,
            "reroute_count": self._reroute_count,
            "errors": errors,
        }

    def solution(self):
        """Return strict v2 JSON data with the stops served so far."""
        return {"routes": [
            {"truck_id": van.truck_id, "stops": deepcopy(van.completed_stops)}
            for van in self._vans.values()
        ]}

    def journal(self, start=0):
        """Return log entries from the given index."""
        return deepcopy(self._journal[start:])

    def case_for_replay(self):
        """Copy the v2 case and add closures reported by the caller."""
        raw = deepcopy(self.case.raw)
        events = [{"at_minute": event.at_minute, "edge_ids": list(event.edge_ids)}
                  for event in self.case.events]
        raw["events"] = sorted(events + deepcopy(self._added), key=lambda event: event["at_minute"])
        return raw

    def snapshot(self):
        """Return a JSON-ready copy of the current map and van state."""
        vans = {}
        for truck_id, van in self._vans.items():
            traversal = None
            if van.edge_id is not None:
                edge = self.case.edges[van.edge_id]
                traversal = {
                    "edge_id": edge.id, "from_node": edge.source, "to_node": edge.target,
                    "depart_minute": van.minute, "arrive_minute": van.arrival_minute,
                    "progress": (self.minute - van.minute) / (van.arrival_minute - van.minute),
                }
            vans[truck_id] = {
                "node_id": van.node_id if traversal is None else None,
                "traversal": traversal, "status": van.status, "load": van.load,
                "capacity": van.capacity, "last_action_minute": van.minute,
                "distance_km": van.distance_km, "error": van.error,
                "remaining_stops": deepcopy(van.stops[van.stop_index:]),
                "completed_stops": deepcopy(van.completed_stops),
                "remaining_edge_ids": list(van.path or []),
                "reroute_pending": bool(self._closed.intersection(van.path or [])),
                "traveled_edge_ids": list(van.traveled_edges),
            }
        return {
            "case_id": self.case.id, "mode": self.mode, "at_minute": self.minute,
            "done": self.done, "closed_edge_ids": sorted(self._closed),
            "stock": self._stock.copy(), "scooter_total": self._scooter_total(),
            "trucks": vans, "metrics": self.metrics(), "journal_size": len(self._journal),
        }
