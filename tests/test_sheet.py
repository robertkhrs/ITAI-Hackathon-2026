"""Plan -> solution sheet -> official metrics, including the nine reference cases."""

from __future__ import annotations

import copy
import unittest

from router import Case, build_solution, simulate
from tests.support import REFERENCE_DIR, evaluator, load_json, reference_cases, sample_normal


def reference_payloads():
    for path in sorted(REFERENCE_DIR.glob("*.json")):
        yield path, load_json(path)


class ReferenceCaseTests(unittest.TestCase):
    def test_reference_plans_reproduce_expected_metrics(self):
        benchmark = evaluator()
        for path, payload in reference_payloads():
            with self.subTest(case=path.stem):
                case = Case.load(REFERENCE_DIR.parent / "cases" / path.name, strict=True)
                result = build_solution(case, payload["solution"])
                expected = payload["expected"]
                self.assertEqual(result.errors, [])
                self.assertTrue(result.feasible)
                for key in ("makespan_minutes", "distance_km", "unmet_target", "complete"):
                    if key not in expected:
                        continue
                    self.assertAlmostEqual(float(result.metrics[key]), float(expected[key]), places=6)
                checked = benchmark.evaluate(case.raw, result.solution)
                self.assertTrue(checked["complete"])
                self.assertAlmostEqual(checked["makespan_minutes"],
                                       float(expected["makespan_minutes"]), places=6)
                self.assertAlmostEqual(checked["distance_km"], float(expected["distance_km"]), places=6)

    def test_reference_solutions_are_accepted_with_explicit_edges(self):
        benchmark = evaluator()
        for path, payload in reference_payloads():
            with self.subTest(case=path.stem):
                case = Case.load(REFERENCE_DIR.parent / "cases" / path.name, strict=True)
                result = build_solution(case, payload["solution"])
                for route in result.solution["routes"]:
                    for stop in route["stops"]:
                        self.assertIn("edge_ids", stop)
                        self.assertIsInstance(stop["edge_ids"], list)


class GreedyRoundTripTests(unittest.TestCase):
    def test_greedy_plans_get_valid_router_paths(self):
        benchmark = evaluator()
        for path in sample_normal(18):
            with self.subTest(case=path.stem):
                case = Case.load(path, strict=True)
                plan = benchmark.greedy(case.raw)
                result = build_solution(case, plan)
                self.assertEqual(result.errors, [])
                checked = benchmark.evaluate(case.raw, result.solution)
                self.assertTrue(checked["complete"])
                self.assertAlmostEqual(checked["makespan_minutes"],
                                       float(result.metrics["makespan_minutes"]), places=6)
                self.assertAlmostEqual(checked["distance_km"],
                                       float(result.metrics["distance_km"]), places=6)
                self.assertEqual(checked["unmet_target"], result.metrics["unmet_target"])

    def test_no_edge_ids_mode_is_accepted_and_shows_reroutes(self):
        benchmark = evaluator()
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json", strict=True)
        plan = load_json(REFERENCE_DIR / "edge_closure_detour.json")["solution"]
        result = build_solution(case, plan, include_edge_ids=False)
        self.assertTrue(result.feasible, result.errors)
        for route in result.solution["routes"]:
            for stop in route["stops"]:
                self.assertNotIn("edge_ids", stop)
        checked = benchmark.evaluate(load_json(REFERENCE_DIR.parent / "cases" /
                                               "edge_closure_detour.json"), result.solution)
        self.assertTrue(checked["complete"])
        self.assertEqual(checked["reroute_count"], 1)

    def test_dict_shaped_plan_is_supported(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json", strict=True)
        plan = {"routes": {"v0": [{"station_id": "a", "pickup": 6},
                                  {"station_id": "d", "drop": 6}],
                           "v1": [{"station_id": "b", "pickup": 6},
                                  {"station_id": "d", "drop": 6}]}}
        result = build_solution(case, plan)
        self.assertTrue(result.feasible)
        self.assertTrue(any(route["truck_id"] == "v1" for route in result.solution["routes"]))
        self.assertAlmostEqual(result.metrics["distance_km"], 4.9)
        self.assertAlmostEqual(result.metrics["makespan_minutes"], 8.0)


class StrategyTests(unittest.TestCase):
    def test_reactive_matches_evaluator_automatic_mode(self):
        benchmark = evaluator()
        for path in sample_normal(8, seed=9) + reference_cases()[:3]:
            with self.subTest(case=path.stem):
                raw = load_json(path)
                case = Case.load(raw)
                plan = benchmark.greedy(raw)
                result = build_solution(case, plan, strategy="reactive")
                self.assertTrue(result.feasible, result.errors)
                ours = benchmark.evaluate(raw, result.solution)
                theirs = benchmark.evaluate(raw, plan)
                self.assertAlmostEqual(ours["distance_km"], theirs["distance_km"], places=6)
                self.assertAlmostEqual(ours["makespan_minutes"], theirs["makespan_minutes"], places=6)

    def test_anticipative_is_never_later_than_reactive(self):
        for path in sample_normal(6, seed=11):
            with self.subTest(case=path.stem):
                case = Case.load(path)
                plan = evaluator().greedy(case.raw)
                quick = build_solution(case, plan, strategy="anticipative")
                slow = build_solution(case, plan, strategy="reactive")
                self.assertLessEqual(float(quick.metrics["makespan_minutes"]),
                                     float(slow.metrics["makespan_minutes"]) + 1e-9)

    def test_unknown_strategy_rejected(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        with self.assertRaises(ValueError):
            build_solution(case, {"routes": []}, strategy="magic")


class ErrorReportingTests(unittest.TestCase):
    def setUp(self):
        self.case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json",
                              strict=True)

    def test_capacity_error(self):
        plan = {"routes": [{"truck_id": "v0", "stops": [
            {"station_id": "a", "pickup": 6},
            {"station_id": "b", "pickup": 6},
            {"station_id": "d", "drop": 12},
        ]}]}
        result = build_solution(self.case, plan)
        self.assertFalse(result.feasible)
        self.assertTrue(any("capacity" in error for error in result.errors))

    def test_unknown_station(self):
        plan = {"routes": [{"truck_id": "v0", "stops": [{"station_id": "zzz", "pickup": 1}]}]}
        result = build_solution(self.case, plan)
        self.assertFalse(result.feasible)
        self.assertTrue(any("unknown station" in error for error in result.errors))

    def test_drop_exceeds_load(self):
        plan = {"routes": [{"truck_id": "v0", "stops": [{"station_id": "d", "drop": 5}]}]}
        result = build_solution(self.case, plan)
        self.assertTrue(any("drop" in error for error in result.errors))

    def test_deadline_error(self):
        case = copy.deepcopy(self.case)
        case.deadline_minutes = 3.0
        plan = {"routes": [{"truck_id": "v0", "stops": [
            {"station_id": "a", "pickup": 6}, {"station_id": "d", "drop": 6}]}]}
        result = build_solution(case, plan)
        self.assertTrue(any("deadline" in error for error in result.errors))

    def test_unreachable_station_is_reported(self):
        case = copy.deepcopy(self.case)
        case.edges = {key: value for key, value in case.edges.items()
                      if key not in ("X_C", "X_D")}
        plan = {"routes": [{"truck_id": "v0", "stops": [
            {"station_id": "a", "pickup": 6}, {"station_id": "d", "drop": 6}]}]}
        result = build_solution(case, plan)
        self.assertTrue(any("cannot reach" in error for error in result.errors))

    def test_simulate_rejects_missing_edge_path(self):
        solution = {"routes": [{"truck_id": "v0", "stops": [
            {"station_id": "a", "pickup": 6},
            {"station_id": "d", "drop": 6, "edge_ids": ["A_X"]}]}]}
        with self.assertRaises(ValueError):
            simulate(self.case, solution)


if __name__ == "__main__":
    unittest.main()
