"""Router facade: legs, caching, static closures and replanning."""

from __future__ import annotations

import unittest

from router import Case, ClosureSchedule, Router
from tests.support import REFERENCE_DIR, load_json


def detour_case():
    return Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")


class RouteTests(unittest.TestCase):
    def test_route_matches_expectations(self):
        router = Router(detour_case())
        path = router.route("A", "D")
        self.assertTrue(path.ok)
        self.assertEqual(path.edge_ids, ("A_X", "X_C", "C_D"))
        self.assertAlmostEqual(path.minutes, 8.0)
        self.assertAlmostEqual(path.distance_km, 3.4)
        self.assertEqual(path.arrival_minute, 8.0)
        self.assertEqual(path.period, "morning")
        self.assertGreater(path.expanded, 0)

    def test_route_to_dict_is_json_ready(self):
        payload = Router(detour_case()).route("A", "D").to_dict()
        self.assertEqual(payload["edge_ids"], ["A_X", "X_C", "C_D"])
        self.assertEqual(payload["minutes"], 8.0)
        self.assertEqual(payload["distance_km"], 3.4)
        self.assertTrue(payload["ok"])

    def test_unknown_node_returns_error(self):
        path = Router(detour_case()).route("A", "Z")
        self.assertFalse(path.ok)
        self.assertIn("Z", path.error)

    def test_unknown_algorithm_rejected(self):
        case = detour_case()
        with self.assertRaises(Exception):
            Router(case, algorithm="bfs")

    def test_static_closed_argument(self):
        router = Router(detour_case())
        blocked = router.route("X", "D", depart_minute=0.0, closed=["X_D"])
        free = router.route("X", "D", depart_minute=0.0)
        self.assertEqual(free.edge_ids, ("X_D",))
        self.assertEqual(blocked.edge_ids, ("X_C", "C_D"))
        self.assertGreater(blocked.minutes, free.minutes)

    def test_route_legs(self):
        plan = Router(detour_case()).route_legs(["A", "X", "D"])
        self.assertTrue(plan.ok)
        self.assertEqual(len(plan.legs), 2)
        self.assertAlmostEqual(plan.arrival_minute, 8.0)
        self.assertAlmostEqual(plan.distance_km, 3.4)

    def test_route_legs_failure_is_reported(self):
        plan = Router(detour_case()).route_legs(["A", "Z"])
        self.assertFalse(plan.ok)
        self.assertEqual(plan.failed_leg, 0)
        self.assertIn("Z", plan.error)

    def test_route_many(self):
        router = Router(detour_case())
        many = router.route_many("A", ["B", "D", "X"])
        for target in many:
            single = router.route("A", target)
            self.assertEqual(many[target].edge_ids, single.edge_ids)
            self.assertAlmostEqual(many[target].minutes, single.minutes)

    def test_cache_reuses_answers(self):
        router = Router(detour_case(), cache_size=8)
        first = router.route("A", "D", depart_minute=0.0)
        second = router.route("A", "D", depart_minute=0.0)
        self.assertEqual(first, second)
        self.assertEqual(router.stats["cache_hits"], 1)
        router.route("A", "D", depart_minute=1.0)
        self.assertEqual(router.stats["queries"], 3)

    def test_period_switch(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        evening = Router(case, period="evening")
        self.assertEqual(evening.period, "evening")
        self.assertAlmostEqual(evening.graph.edges["X_D"].minutes("evening"), 10.0)


class ReplanTests(unittest.TestCase):
    def test_replan_after_closure_report(self):
        router = Router(detour_case())
        plan = router.replan("X", ["D"], current_minute=2.0, closed=["X_D"])
        self.assertTrue(plan.ok)
        self.assertEqual(plan.legs[0].edge_ids, ("X_C", "C_D"))
        self.assertAlmostEqual(plan.arrival_minute, 8.0)

    def test_replan_without_stops_is_empty(self):
        plan = Router(detour_case()).replan("D", [], current_minute=5.0)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.legs, ())
        self.assertEqual(plan.arrival_minute, 5.0)

    def test_replan_after_entering_a_closed_edge(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_during_traversal.json")
        router = Router(case)
        # The van entered X_D at minute 2; the road closes at minute 3.
        plan = router.replan_after_edge("X_D", ["B"], entry_minute=2.0, closed=["X_D", "D_X"])
        self.assertTrue(plan.ok)
        self.assertEqual(plan.legs[0].edge_ids, ("X_D",))
        self.assertEqual(plan.legs[1].edge_ids, ("D_B",))
        self.assertAlmostEqual(plan.arrival_minute, 7.0)
        self.assertAlmostEqual(plan.distance_km, 2.5)

    def test_verify_detects_tampered_path(self):
        router = Router(detour_case())
        path = router.route("A", "D")
        self.assertEqual(router.verify(path), [])
        broken = type(path)(**{**path.__dict__, "edge_ids": ("A_X", "X_D")})
        self.assertTrue(router.verify(broken))

    def test_schedule_override(self):
        router = Router(detour_case())
        no_closures = router.with_schedule(ClosureSchedule.empty())
        self.assertEqual(no_closures.route("A", "D").edge_ids, ("A_X", "X_D"))
        self.assertEqual(router.route("A", "D").edge_ids, ("A_X", "X_C", "C_D"))
        self.assertEqual(router.closed_at(1.0), frozenset({"X_D", "D_X"}))
        self.assertEqual(router.closed_at(0.0), frozenset())


if __name__ == "__main__":
    unittest.main()
