"""Own test inputs: ring traffic, cut bridge, one-way dead end, parallel roads."""

from __future__ import annotations

import unittest

from router import Case, Router, build_solution
from tests.support import FIXTURES_DIR, evaluator, load_json


class CustomCaseTests(unittest.TestCase):
    def test_fixtures_are_valid_for_the_evaluator(self):
        benchmark = evaluator()
        for path in sorted(FIXTURES_DIR.glob("*.json")):
            with self.subTest(case=path.stem):
                raw = load_json(path)
                benchmark.validate_case(raw)
                case = Case.load(raw, strict=True)
                self.assertTrue(Router(case).graph.geometry_ok)

    def test_ring_changes_direction_with_period(self):
        case = Case.load(FIXTURES_DIR / "custom_ring_traffic.json")
        morning = Router(case).route("n0", "n3")
        night = Router(case, period="night").route("n0", "n3")
        self.assertEqual(morning.edge_ids, ("n0_n1", "n1_n2", "n2_n3"))
        self.assertEqual(night.edge_ids, ("n0_n5", "n5_n4", "n4_n3"))
        self.assertAlmostEqual(morning.minutes, 6.0)
        self.assertAlmostEqual(night.minutes, 6.0)

    def test_ring_closure_is_time_aware(self):
        case = Case.load(FIXTURES_DIR / "custom_ring_traffic.json")
        router = Router(case)
        early = router.route("n0", "n3", depart_minute=0.0)
        late = router.route("n0", "n3", depart_minute=3.0)
        self.assertIn("n1_n2", early.edge_ids)
        self.assertNotIn("n1_n2", late.edge_ids)
        self.assertEqual(late.edge_ids, ("n0_n5", "n5_n4", "n4_n3"))
        self.assertAlmostEqual(late.minutes, 9.0)

    def test_bridge_cut_isolates_right_side(self):
        case = Case.load(FIXTURES_DIR / "custom_bridge_cut.json")
        router = Router(case)
        self.assertFalse(router.route("l0", "r2").ok)
        allowed = router.route("l2", "r2", depart_minute=0.0)
        self.assertTrue(allowed.ok)
        self.assertEqual(allowed.edge_ids, ("l2_r0", "r0_r1", "r1_r2"))
        self.assertAlmostEqual(allowed.minutes, 3.0)
        blocked = router.route("l2", "r2", depart_minute=1.0)
        self.assertFalse(blocked.ok)

    def test_one_way_dead_end(self):
        case = Case.load(FIXTURES_DIR / "custom_one_way.json")
        router = Router(case)
        self.assertFalse(router.route("e", "a").ok)
        self.assertEqual(router.route("d", "e").edge_ids, ("d_a", "a_e"))
        self.assertEqual(router.route("a", "b").edge_ids, ("a_b",))
        self.assertEqual(router.route("b", "a").edge_ids, ("b_c", "c_d", "d_a"))

    def test_parallel_roads_tie_break_and_period(self):
        case = Case.load(FIXTURES_DIR / "custom_parallel_roads.json")
        morning = Router(case).route("s", "t")
        evening = Router(case, period="evening").route("s", "t")
        self.assertEqual(morning.edge_ids, ("s_t",))
        self.assertAlmostEqual(morning.minutes, 3.0)
        self.assertAlmostEqual(morning.distance_km, 2.0)
        self.assertEqual(evening.edge_ids, ("s_p2", "p2_t"))
        self.assertAlmostEqual(evening.minutes, 2.0)

    def test_parallel_case_round_trip(self):
        case = Case.load(FIXTURES_DIR / "custom_parallel_roads.json", strict=True)
        plan = {"routes": [
            {"truck_id": "v0", "stops": [{"station_id": "s0", "pickup": 10},
                                         {"station_id": "s1", "drop": 10}]},
            {"truck_id": "v1", "stops": [{"station_id": "s0", "pickup": 10},
                                         {"station_id": "s1", "drop": 10}]},
        ]}
        result = build_solution(case, plan)
        self.assertTrue(result.feasible, result.errors)
        self.assertAlmostEqual(result.metrics["distance_km"], 4.0)
        self.assertAlmostEqual(result.metrics["makespan_minutes"], 3.0)
        checked = evaluator().evaluate(load_json(FIXTURES_DIR / "custom_parallel_roads.json"),
                                       result.solution)
        self.assertTrue(checked["complete"])
        self.assertAlmostEqual(checked["distance_km"], 4.0)


if __name__ == "__main__":
    unittest.main()
