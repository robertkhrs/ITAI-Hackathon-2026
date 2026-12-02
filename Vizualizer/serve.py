"""Serve the visualizer and the team's Python simulator on loopback."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from math import isfinite
from pathlib import Path
from threading import Lock

from Benchmakrs.benchmarks_v2.benchmark import validate_case
from simulator import DEFAULT_ALGORITHM, Simulator, plan_with_router


HERE = Path(__file__).resolve().parent
SCRIPTS = {"/" + name for name in ("live_engine.js", "demo_data.js", "python_engine.js")}


def visual_state(sim, snapshot, journal):
    """Adapt simulator snapshots and events to the existing map and route sheets."""
    states = {}
    for truck_id, truck in snapshot["trucks"].items():
        states[truck_id] = {
            "truck_id": truck_id,
            "node": truck["node_id"],
            "active": truck["traversal"],
            "minutes": truck["last_action_minute"],
            "distance_km": truck["distance_km"],
            "traversals": [],
            "visits": [],
            "reroutes": [],
            "unserved_stops": [s["station_id"] for s in truck["remaining_stops"]],
        }

    log = []
    closures = []
    for event in journal:
        kind = event["type"]
        state = states.get(event.get("truck_id"))
        if kind == "edge_departure":
            state["traversals"].append({
                "edge_id": event["edge_id"],
                "depart_minute": event["at_minute"],
                "arrive_minute": event["arrive_minute"],
            })
        elif kind == "stop":
            truck = sim.case.trucks[event["truck_id"]]
            stop = snapshot["trucks"][truck.id]["completed_stops"][len(state["visits"])]
            previous = state["visits"][-1]["load_after"] if state["visits"] else truck.initial_load
            visit = {
                "type": "stop",
                "truck_id": truck.id,
                "at_minute": event["at_minute"],
                "station_id": stop["station_id"],
                "pickup": stop["pickup"],
                "drop": stop["drop"],
                "load_after": previous + stop["pickup"] - stop["drop"],
                "edges_traversed": len(state["traversals"]),
            }
            state["visits"].append(visit)
            log.append(visit)
        elif kind == "road_closure":
            closure = {"at_minute": event["scheduled_minute"], "edge_ids": event["edge_ids"]}
            closures.append(closure)
            log.append({"type": "closure", **closure})
        elif kind == "reroute":
            change = {
                **event,
                "old_edge_ids": event["old_route"],
                "new_edge_ids": event["new_route"],
            }
            state["reroutes"].append(change)
            log.append(change)
        elif kind == "finish" and event["error"]:
            log.append(event)

    metrics = snapshot["metrics"]
    target = sum(station.target for station in sim.case.stations.values())
    metrics["target_coverage"] = 1 - metrics["unmet_target"] / target if target else 1
    metrics["distance_km"] += sum(
        sim.case.edges[state["active"]["edge_id"]].distance_km * state["active"]["progress"]
        for state in states.values() if state["active"]
    )
    return {"states": states, "metrics": metrics, "closures": closures, "log": log}


class DemoRun:
    def __init__(self, case, plan=None, *, algorithm=DEFAULT_ALGORITHM):
        validate_case(case)
        if plan is None:
            plan = plan_with_router(case, algorithm=algorithm)
        else:
            # Live mode uses the stops and computes its own roads. Verify JSON
            # in the browser remains available for replaying explicit paths.
            plan = {"routes": [
                {**route, "stops": [
                    {key: value for key, value in stop.items() if key != "edge_ids"}
                    for stop in route["stops"]
                ]}
                for route in plan["routes"]
            ]}
        self.plan = plan
        self.algorithm = algorithm
        self.sim = Simulator(case, plan, algorithm=algorithm)
        self.sim.advance_to(0)
        self.projected_closed = None
        self.projected = None

    def advance(self, minute):
        if type(minute) not in (int, float) or not isfinite(minute):
            raise ValueError("Choose a finite simulation minute.")
        if not self.sim.done:
            self.sim.advance_to(min(minute, self.sim.case.deadline_minutes))

    def close(self, edge_ids):
        snapshot = self.sim.snapshot()
        if self.sim.done:
            raise ValueError("This run is finished. Start a new live run.")
        if not isinstance(edge_ids, list) or not edge_ids or not all(isinstance(e, str) for e in edge_ids):
            raise ValueError("Choose one or more road edges.")
        for truck_id, state in snapshot["trucks"].items():
            traversal = state["traversal"]
            if traversal and traversal["edge_id"] in edge_ids:
                raise ValueError(f"Road occupied by {truck_id}. Try again after it leaves.")
        fresh = list(dict.fromkeys(edge for edge in edge_ids if edge not in snapshot["closed_edge_ids"]))
        if fresh:
            self.sim.add_closure(fresh)
            self.sim.advance_to(self.sim.minute)

    def state(self):
        snapshot = self.sim.snapshot()
        time = snapshot["metrics"]["makespan_minutes"] if self.sim.done else self.sim.minute
        journal = [event for event in self.sim.journal() if event["at_minute"] <= time]
        current = visual_state(self.sim, snapshot, journal)
        if self.sim.done:
            projected = current
        else:
            if self.projected_closed != snapshot["closed_edge_ids"]:
                forecast = self.sim.forecast()
                self.projected = visual_state(forecast, forecast.snapshot(), forecast.journal())
                self.projected_closed = snapshot["closed_edge_ids"]
            projected = self.projected

        result = {
            **current,
            "algorithm": self.algorithm,
            "time": time,
            "finished": self.sim.done,
            "closed": snapshot["closed_edge_ids"],
            "forecast": {"states": projected["states"], "metrics": projected["metrics"]},
        }
        if current["metrics"]["complete"]:
            result["export"] = {
                "caseData": {**self.sim.case_for_replay(), "events": current["closures"]},
                "solution": self.sim.solution(),
            }
        return result


class DemoServer(ThreadingHTTPServer):
    def __init__(self, port, *, algorithm=DEFAULT_ALGORITHM):
        self.algorithm = algorithm
        self.runs = {}
        self.lock = Lock()
        super().__init__(("127.0.0.1", port), DemoHandler)

    def action(self, payload):
        session = payload["session"]
        action = payload["action"]
        if not isinstance(session, str) or not 1 <= len(session) <= 64:
            raise ValueError("Invalid browser session.")
        with self.lock:
            if action == "start":
                run = DemoRun(payload["case"], payload["plan"], algorithm=self.algorithm)
                self.runs.pop(session, None)
                self.runs[session] = run
                if len(self.runs) > 16:
                    del self.runs[next(iter(self.runs))]
                return {"plan": run.plan, **run.state()}
            run = self.runs.get(session)
            if run is None:
                raise ValueError("Start a live run first.")
            if action == "advance":
                run.advance(payload["minute"])
            elif action == "close":
                run.close(payload["edge_ids"])
            else:
                raise ValueError("Unknown demo action.")
            return run.state()


class DemoHandler(BaseHTTPRequestHandler):
    def send_content(self, data, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/vizualizator.html"):
            template = (HERE / "vizualizator.html").read_text(encoding="utf-8")
            html = template.replace('<script src="demo_data.js"></script>',
                                    '<script src="demo_data.js"></script>\n'
                                    '<script src="python_engine.js"></script>', 1)
            self.send_content(html.encode("utf-8"), "text/html; charset=utf-8")
        elif self.path in SCRIPTS:
            self.send_content((HERE / self.path[1:]).read_bytes(), "text/javascript; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/run":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < length <= 2_000_000:
                raise ValueError("Expected a JSON request of at most 2 MB.")
            data = self.server.action(json.loads(self.rfile.read(length)))
            status = 200
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            data, status = {"error": str(error)}, 400
        self.send_content(json.dumps(data).encode("utf-8"), "application/json", status)

    def log_request(self, code="-", size="-"):
        if code != 200:
            super().log_request(code, size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--algorithm", choices=("dijkstra", "astar"), default=DEFAULT_ALGORITHM)
    args = parser.parse_args()
    with DemoServer(args.port, algorithm=args.algorithm) as server:
        print(f"Open http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
