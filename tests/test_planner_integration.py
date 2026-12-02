"""Integration with planner.py (participant 1) and the visualizer format."""

from __future__ import annotations

import unittest

from router import Case, Router, build_solution
from tests.support import REFERENCE_DIR, evaluator, load_json, reference_cases, sample_normal

try:  # planner.py lives in the repository root
    import planner
except ImportError:  # pragma: no cover - only when the module is cherry-picked alone
    planner = None


class PlannerIntegrationTests(unittest.TestCase):
    @unittest.skipIf(planner is None, "planner.py is not present")
    def test_router_serves_as_planner_travel_cost(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json", strict=True)
        router = Router(case)
        plan = planner.plan_routes(case.raw, router.travel_cost)
        self.assertTrue(plan["routes"])
        result = build_solution(case, plan)
        self.assertTrue(result.feasible, result.errors)
        checked = evaluator().evaluate(case.raw, result.solution)
        self.assertTrue(checked["complete"])
        self.assertAlmostEqual(checked["makespan_minutes"], 8.0)
        self.assertAlmostEqual(checked["distance_km"], 4.9)

    @unittest.skipIf(planner is None, "planner.py is not present")
    def test_planner_plans_are_complete_with_router_costs(self):
        benchmark = evaluator()
        for path in reference_cases() + sample_normal(6, seed=12):
            with self.subTest(case=path.stem):
                raw = load_json(path)
                case = Case.load(raw, strict=True)
                router = Router(case)
                plan = planner.plan_routes(raw, router.travel_cost)
                result = build_solution(case, plan)
                self.assertTrue(result.feasible, result.errors)
                checked = benchmark.evaluate(raw, result.solution)
                self.assertTrue(checked["complete"])
                self.assertAlmostEqual(checked["distance_km"],
                                       result.metrics["distance_km"], places=6)


class VisualizerFormatTests(unittest.TestCase):
    def test_solution_has_only_allowed_fields(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json", strict=True)
        plan = load_json(REFERENCE_DIR / "edge_closure_detour.json")["solution"]
        result = build_solution(case, plan)
        self.assertEqual(set(result.solution), {"routes"})
        for route in result.solution["routes"]:
            self.assertEqual(set(route), {"truck_id", "stops"})
            for stop in route["stops"]:
                self.assertLessEqual(set(stop),
                                     {"station_id", "pickup", "drop", "edge_ids"})
                self.assertIn(stop["station_id"], case.stations)


if __name__ == "__main__":
    unittest.main()
