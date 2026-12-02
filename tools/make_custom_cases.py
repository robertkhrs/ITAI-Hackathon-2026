"""Build small custom v2-compatible cases used by the router test suite.

The official corpus contains 1000 generated cases plus nine hand-worked reference
cases.  These fixtures cover shapes the generator does not produce: a directed
ring with period-dependent weights, a bridge that can be cut, one-way streets
with a dead end, and parallel roads with a time/distance tie.

Run from the repository root:

    python3 tools/make_custom_cases.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures"


def base(case_id: str, period: str = "morning", deadline: int = 180) -> dict:
    return {
        "version": 2,
        "id": case_id,
        "difficulty": "custom",
        "period": period,
        "day_type": "weekday",
        "deadline_minutes": deadline,
        "synthetic": True,
        "distance_model": "weighted_graph",
        "nodes": [],
        "edges": [],
        "stations": [],
        "trucks": [],
        "events": [],
    }


def node(node_id: str, x: float, y: float) -> dict:
    return {"id": node_id, "x_km": x, "y_km": y}


def road(source: str, target: str, km: float, minutes: Dict[str, float]) -> dict:
    return {
        "id": f"{source}_{target}",
        "from": source,
        "to": target,
        "distance_km": km,
        "travel_minutes": minutes,
    }


def weights(minutes: float, **overrides: float) -> Dict[str, float]:
    table = {period: float(minutes) for period in ("morning", "daytime", "evening", "night")}
    table.update(overrides)
    return table


def station(station_id: str, node_id: str, available: int, target: int) -> dict:
    return {"id": station_id, "node_id": node_id, "available": available, "target": target}


def truck(truck_id: str, node_id: str) -> dict:
    return {"id": truck_id, "start_node_id": node_id, "capacity": 10, "initial_load": 0}


def ring_case() -> dict:
    """Six nodes in a ring; clockwise is faster in the morning, reverse at night."""

    case = base("custom_ring_traffic")
    for index in range(6):
        angle = math.radians(index * 60)
        case["nodes"].append(node(f"n{index}", round(math.cos(angle), 3),
                                  round(math.sin(angle), 3)))
    for index in range(6):
        left, right = f"n{index}", f"n{(index + 1) % 6}"
        case["edges"].append(road(left, right, 1.0, weights(3, morning=2, evening=3, night=3)))
        case["edges"].append(road(right, left, 1.0, weights(3, morning=3, evening=3, night=2)))
    case["stations"] = [
        station("s0", "n0", 60, 50),
        station("s1", "n2", 40, 30),
        station("s2", "n3", 50, 70),
    ]
    case["trucks"] = [truck("v0", "n0"), truck("v1", "n3")]
    case["events"] = [{"at_minute": 4, "edge_ids": ["n1_n2", "n2_n1"]}]
    return case


def bridge_case() -> dict:
    """Two clusters joined by one bridge; cutting the bridge isolates the right side."""

    case = base("custom_bridge_cut")
    for index in range(3):
        case["nodes"].append(node(f"l{index}", round(index * 0.8, 2), 0.0))
        case["nodes"].append(node(f"r{index}", round(1.6 + index * 0.8, 2), 1.0))
    for index in range(2):
        case["edges"].append(road(f"l{index}", f"l{index + 1}", 0.8, weights(1)))
        case["edges"].append(road(f"l{index + 1}", f"l{index}", 0.8, weights(1)))
        case["edges"].append(road(f"r{index}", f"r{index + 1}", 0.8, weights(1)))
        case["edges"].append(road(f"r{index + 1}", f"r{index}", 0.8, weights(1)))
    case["edges"].append(road("l2", "r0", 1.0, weights(1)))
    case["edges"].append(road("r0", "l2", 1.0, weights(1)))
    case["stations"] = [
        station("s0", "l0", 80, 60),
        station("s1", "l1", 20, 10),
        station("s2", "r2", 50, 80),
    ]
    case["trucks"] = [truck("v0", "l0"), truck("v1", "l2")]
    case["events"] = [{"at_minute": 1, "edge_ids": ["l2_r0", "r0_l2"]}]
    return case


def one_way_case() -> dict:
    """One-way ring plus a dead end: some pairs are simply unreachable."""

    case = base("custom_one_way")
    for index, (name, x, y) in enumerate((("a", 0, 0), ("b", 1, 0), ("c", 1, 1), ("d", 0, 1), ("e", 1.4, 0))):
        case["nodes"].append(node(name, x, y))
    for source, target, km in (("a", "b", 1.0), ("b", "c", 1.1), ("c", "d", 1.0), ("d", "a", 1.0),
                               ("a", "e", 1.4)):
        case["edges"].append(road(source, target, km, weights(2)))
    case["stations"] = [
        station("s0", "a", 70, 50),
        station("s1", "b", 30, 40),
        station("s2", "d", 50, 60),
    ]
    case["trucks"] = [truck("v0", "a"), truck("v1", "d")]
    case["events"] = []
    return case


def parallel_case() -> dict:
    """A road that ties on time but is longer in the morning, plus a faster evening road."""

    case = base("custom_parallel_roads")
    for name, x, y in (("s", 0, 0), ("t", 2, 0), ("p1", 1, 0.5), ("p2", 1, -0.5)):
        case["nodes"].append(node(name, x, y))
    case["edges"] = [
        road("s", "t", 2.0, weights(3, morning=3, evening=5)),
        road("s", "p1", 1.2, weights(2, morning=1.5, evening=2)),
        road("p1", "t", 1.2, weights(2, morning=1.5, evening=2)),
        road("s", "p2", 1.2, weights(2, morning=2, evening=1)),
        road("p2", "t", 1.2, weights(2, morning=2, evening=1)),
    ]
    case["stations"] = [station("s0", "s", 150, 130), station("s1", "t", 0, 20)]
    case["trucks"] = [truck("v0", "s"), truck("v1", "s")]
    case["events"] = []
    return case


def all_cases() -> Dict[str, dict]:
    return {case["id"]: case for case in (ring_case(), bridge_case(), one_way_case(), parallel_case())}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for case_id, case in all_cases().items():
        (OUT / f"{case_id}.json").write_text(
            json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {OUT / (case_id + '.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
