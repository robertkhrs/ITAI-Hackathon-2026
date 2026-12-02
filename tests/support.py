"""Shared paths and helpers for the router tests."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCHMARKS_DIR = REPO_ROOT / "Benchmakrs" / "benchmarks_v2"
CASES_DIR = BENCHMARKS_DIR / "cases"
REFERENCE_DIR = BENCHMARKS_DIR / "reference"
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"


def evaluator():
    """Import the official evaluator module (``benchmark.py``)."""

    if str(BENCHMARKS_DIR) not in sys.path:
        sys.path.insert(0, str(BENCHMARKS_DIR))
    import benchmark  # noqa: WPS433 - deliberately late import

    return benchmark


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def reference_cases() -> List[Path]:
    return sorted(CASES_DIR.glob("edge_*.json"))


def normal_cases() -> List[Path]:
    return sorted(path for path in CASES_DIR.glob("*.json") if not path.name.startswith("edge_"))


def sample_normal(count: int, seed: int = 7) -> List[Path]:
    paths = normal_cases()
    rng = random.Random(seed)
    if count >= len(paths):
        return paths
    return sorted(rng.sample(paths, count))


def fixture_cases() -> List[Path]:
    return sorted(FIXTURES_DIR.glob("*.json"))


def make_case(nodes: List[str], edges, period: str = "morning", events=(), case_id: str = "tiny"):
    """Build a minimal case dict for unit tests.

    ``edges`` is a list of ``(source, target, km, minutes)`` tuples.
    """

    case = {
        "version": 2,
        "id": case_id,
        "period": period,
        "day_type": "weekday",
        "deadline_minutes": 180,
        "synthetic": True,
        "distance_model": "weighted_graph",
        "nodes": [{"id": name} for name in nodes],
        "edges": [],
        "stations": [
            {"id": "start", "node_id": nodes[0], "available": 150, "target": 0},
            {"id": "finish", "node_id": nodes[-1], "available": 0, "target": 150},
        ],
        "trucks": [
            {"id": "v0", "start_node_id": nodes[0], "capacity": 10, "initial_load": 0},
            {"id": "v1", "start_node_id": nodes[0], "capacity": 10, "initial_load": 0},
        ],
        "events": list(events),
    }
    seen = {}
    for source, target, km, minutes in edges:
        table = minutes if isinstance(minutes, dict) else {slot: float(minutes) for slot in
                                                           ("morning", "daytime", "evening", "night")}
        base_id = f"{source}_{target}"
        seen[base_id] = seen.get(base_id, 0) + 1
        edge_id = base_id if seen[base_id] == 1 else f"{base_id}#{seen[base_id]}"
        case["edges"].append({
            "id": edge_id,
            "from": source,
            "to": target,
            "distance_km": float(km),
            "travel_minutes": table,
        })
    return case
