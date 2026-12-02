"""Plan pickup and delivery stops for a shared scooter benchmark case.

Run `python3 planner.py CASE.json -o solution.json` to export the v2 route format.
"""

import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path


@dataclass
class VanPlan:
    truck_id: str
    node_id: str
    capacity: int
    minutes: float = 0.0
    kilometers: float = 0.0
    stops: list = field(default_factory=list)


def _benchmark_travel_cost(case):
    """Use the benchmark graph as a standalone estimator until routing is integrated."""
    from Benchmakrs.benchmarks_v2.benchmark import RoadGraph

    graph = RoadGraph(case)

    def travel_cost(source, destination, _departure_minute):
        path = graph.path(source, destination)
        return None if path is None else (path[1], path[2])

    return travel_cost


def _build_plan(case, station_nodes, station_balance, travel_cost, prioritize_distance):
    vans = [
        VanPlan(truck["id"], truck["start_node_id"], truck["capacity"])
        for truck in sorted(case["trucks"], key=lambda truck: truck["id"])
    ]
    supply = {station: balance for station, balance in station_balance.items() if balance > 0}
    demand = {station: -balance for station, balance in station_balance.items() if balance < 0}
    deadline = case["deadline_minutes"]

    while supply and demand:
        best_score = None
        best_trip = None
        for van in vans:
            for origin, surplus in supply.items():
                approach = travel_cost(van.node_id, station_nodes[origin], van.minutes)
                if approach is None:
                    continue
                pickup_at = van.minutes + approach[0]
                for destination, deficit in demand.items():
                    delivery = travel_cost(station_nodes[origin], station_nodes[destination], pickup_at)
                    if delivery is None:
                        continue
                    finish = pickup_at + delivery[0]
                    if finish > deadline + 1e-9:
                        continue
                    count = min(van.capacity, surplus, deficit)
                    kilometers = approach[1] + delivery[1]
                    km_per_scooter = kilometers / count
                    priority = (km_per_scooter, finish) if prioritize_distance else (finish, km_per_scooter)
                    score = (*priority, -count, van.truck_id, origin, destination)
                    if best_score is None or score < best_score:
                        best_score = score
                        best_trip = (van, origin, destination, count, finish, kilometers)

        if best_trip is None:
            break

        van, origin, destination, count, finish, kilometers = best_trip
        van.stops.extend([
            {"station_id": origin, "pickup": count},
            {"station_id": destination, "drop": count},
        ])
        van.node_id = station_nodes[destination]
        van.minutes = finish
        van.kilometers += kilometers
        supply[origin] -= count
        demand[destination] -= count
        if not supply[origin]:
            del supply[origin]
        if not demand[destination]:
            del demand[destination]

    score = (
        sum(demand.values()),
        sum(van.kilometers for van in vans),
        max((van.minutes for van in vans), default=0.0),
    )
    return score, vans


def plan_routes(case, travel_cost=None):
    """Return a v2 stop plan for a validated case with initially empty vans.

    An optional travel_cost(from_node, to_node, departure_minute) returns
    (minutes, kilometers), or None for an unreachable destination. By default
    costs use the period's open graph. Closure events belong to the simulator.

    Compare a distance-first and a time-first greedy plan. Select the lower
    unmet demand, then total kilometers, then latest van finish. When neither
    heuristic can serve everything by the deadline, return the better partial
    plan so the evaluator can report the residual imbalance.
    """
    if travel_cost is None:
        travel_cost = _benchmark_travel_cost(case)

    station_nodes = {station["id"]: station["node_id"] for station in case["stations"]}
    station_balance = {
        station["id"]: station["available"] - station["target"]
        for station in case["stations"]
    }
    plans = (
        _build_plan(case, station_nodes, station_balance, travel_cost, prioritize_distance)
        for prioritize_distance in (True, False)
    )
    _, vans = min(plans, key=lambda plan: plan[0])
    return {"routes": [
        {"truck_id": van.truck_id, "stops": van.stops}
        for van in vans if van.stops
    ]}


def main():
    from Benchmakrs.benchmarks_v2.benchmark import read_json, validate_case, write_json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        case = read_json(args.case)
        validate_case(case)
        plan = plan_routes(case)
        if args.output is None:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            write_json(args.output, plan)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
