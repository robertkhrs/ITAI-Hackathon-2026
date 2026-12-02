"""Performance and scaling checks (loose bounds, run on a laptop)."""

from __future__ import annotations

import random
import time
import unittest

from router import Case, Router
from tests.support import CASES_DIR


def grid_case(side: int = 60, spacing: float = 0.6, minutes: float = 1.2) -> dict:
    names = [f"g{row:02d}{col:02d}" for row in range(side) for col in range(side)]
    case = {
        "version": 2, "id": f"grid_{side}", "period": "morning", "day_type": "weekday",
        "deadline_minutes": 180, "synthetic": True, "distance_model": "weighted_graph",
        "nodes": [], "edges": [], "stations": [], "trucks": [], "events": [],
    }
    for row in range(side):
        for col in range(side):
            case["nodes"].append({"id": f"g{row:02d}{col:02d}",
                                  "x_km": col * spacing, "y_km": row * spacing})
    def add(left, right):
        case["edges"].append({"id": f"{left}_{right}", "from": left, "to": right,
                              "distance_km": spacing,
                              "travel_minutes": {slot: minutes for slot in
                                                 ("morning", "daytime", "evening", "night")}})
    for row in range(side):
        for col in range(side):
            name = f"g{row:02d}{col:02d}"
            if col + 1 < side:
                add(name, f"g{row:02d}{col + 1:02d}")
                add(f"g{row:02d}{col + 1:02d}", name)
            if row + 1 < side:
                add(name, f"g{row + 1:02d}{col:02d}")
                add(f"g{row + 1:02d}{col:02d}", name)
    return case


class PerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = Case.load(grid_case())
        cls.nodes = sorted(cls.case.nodes)
        cls.rng = random.Random(3)

    def test_sixty_by_sixty_grid_two_hundred_queries(self):
        router = Router(self.case)
        pairs = [(self.rng.choice(self.nodes), self.rng.choice(self.nodes)) for _ in range(200)]
        started = time.perf_counter()
        for source, target in pairs:
            self.assertTrue(router.route(source, target).ok)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 10.0, f"200 queries took {elapsed:.2f}s")

    def test_astar_expands_fewer_nodes(self):
        dijkstra = Router(self.case, algorithm="dijkstra")
        astar = Router(self.case, algorithm="astar")
        pairs = [(self.rng.choice(self.nodes), self.rng.choice(self.nodes)) for _ in range(30)]
        left = sum(dijkstra.route(source, target).expanded for source, target in pairs)
        right = sum(astar.route(source, target).expanded for source, target in pairs)
        self.assertLess(right, left * 0.9, f"dijkstra={left} astar={right}")

    def test_one_to_many_is_consistent(self):
        router = Router(self.case)
        targets = self.rng.sample(self.nodes, 50)
        many = router.route_many(self.nodes[0], targets)
        for target in targets[:10]:
            single = router.route(self.nodes[0], target)
            self.assertAlmostEqual(many[target].arrival_minute, single.arrival_minute, places=9)

    def test_hard_case_all_pairs(self):
        case = Case.load(CASES_DIR / "hard_morning_s11.json")
        router = Router(case)
        nodes = sorted(case.nodes)
        started = time.perf_counter()
        for source in nodes:
            for target in nodes:
                router.route(source, target)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(nodes), 64)
        self.assertLess(elapsed, 20.0, f"all pairs took {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
