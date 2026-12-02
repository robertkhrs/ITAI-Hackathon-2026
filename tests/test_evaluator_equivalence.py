"""Cross-checks against the official evaluator (``benchmarks_v2/benchmark.py``).

These tests are the contract with the rest of the team: same graph, same event
timing, same metrics.
"""

from __future__ import annotations

import random
import unittest

from router import Case, ClosureSchedule, Router, build_solution, check_path, simulate
from tests.support import (REFERENCE_DIR, evaluator, load_json, reference_cases,
                           sample_normal)


def pairs_for(case, limit=120, seed=13):
    nodes = sorted(case.nodes)
    pairs = [(source, target) for source in nodes for target in nodes]
    if len(pairs) <= limit:
        return pairs
    return random.Random(seed).sample(pairs, limit)


class PathEquivalenceTests(unittest.TestCase):
    def test_static_closure_paths_match_the_evaluator(self):
        benchmark = evaluator()
        paths = reference_cases() + sample_normal(20, seed=5)
        for path in paths:
            raw = load_json(path)
            case = Case.load(raw)
            graph = benchmark.RoadGraph(raw)
            pairs = pairs_for(case)
            for minute in (0.0, 1.0, 3.0):
                closed = frozenset(
                    edge for event in raw["events"] if event["at_minute"] <= minute + 1e-9
                    for edge in event["edge_ids"]
                )
                router = Router(case, schedule=ClosureSchedule.at_minute(closed, -1e18))
                for source, target in pairs:
                    with self.subTest(case=path.stem, minute=minute,
                                      pair=(source, target)):
                        expected = graph.path(source, target, closed)
                        actual = router.route(source, target)
                        if expected is None:
                            self.assertFalse(actual.ok)
                            continue
                        self.assertTrue(actual.ok)
                        self.assertLessEqual(actual.arrival_minute, expected[1] + 1e-6)
                        if abs(actual.arrival_minute - expected[1]) <= 1e-9:
                            self.assertLessEqual(actual.distance_km, expected[2] + 1e-9)
                        ok, problems, _, _ = check_path(
                            router.graph, actual.edge_ids, source, target, case.period,
                            router.schedule)
                        self.assertTrue(ok, problems)

    def test_astar_matches_dijkstra_with_live_closures(self):
        # Time-aware routing may legitimately differ from the evaluator's static
        # snapshot, so A* is checked against our own Dijkstra here.
        for path in reference_cases() + sample_normal(6, seed=21):
            case = Case.load(path)
            dijkstra = Router(case, algorithm="dijkstra")
            astar = Router(case, algorithm="astar")
            for source, target in pairs_for(case, limit=60):
                with self.subTest(case=path.stem, pair=(source, target)):
                    left = dijkstra.route(source, target)
                    right = astar.route(source, target)
                    self.assertEqual(left.ok, right.ok)
                    if not left.ok:
                        continue
                    self.assertAlmostEqual(left.arrival_minute, right.arrival_minute, places=9)
                    self.assertLessEqual(right.distance_km, left.distance_km + 1e-9)

    def test_astar_matches_evaluator_under_static_closures(self):
        benchmark = evaluator()
        for path in reference_cases() + sample_normal(4, seed=22):
            raw = load_json(path)
            case = Case.load(raw)
            graph = benchmark.RoadGraph(raw)
            router = Router(case, schedule=ClosureSchedule.at_minute((), -1e18),
                            algorithm="astar")
            for source, target in pairs_for(case, limit=40):
                with self.subTest(case=path.stem, pair=(source, target)):
                    expected = graph.path(source, target)
                    actual = router.route(source, target)
                    if expected is None:
                        self.assertFalse(actual.ok)
                        continue
                    self.assertAlmostEqual(actual.arrival_minute, expected[1], places=6)


class SimulationEquivalenceTests(unittest.TestCase):
    def test_simulation_matches_evaluator_on_greedy_plans(self):
        benchmark = evaluator()
        for path in reference_cases() + sample_normal(12, seed=31):
            with self.subTest(case=path.stem):
                raw = load_json(path)
                case = Case.load(raw)
                plan = benchmark.greedy(raw)
                ours = simulate(case, plan)
                theirs = benchmark.evaluate(raw, plan)
                self.assertAlmostEqual(ours["makespan_minutes"], theirs["makespan_minutes"], places=6)
                self.assertAlmostEqual(ours["distance_km"], theirs["distance_km"], places=6)
                self.assertAlmostEqual(ours["vehicle_minutes"], theirs["vehicle_minutes"], places=6)
                self.assertEqual(ours["unmet_target"], theirs["unmet_target"])
                self.assertEqual(ours["reroute_count"], theirs["reroute_count"])
                self.assertEqual(ours["complete"], theirs["complete"])

    def test_built_solutions_pass_the_evaluator(self):
        benchmark = evaluator()
        for path in reference_cases() + sample_normal(12, seed=41):
            with self.subTest(case=path.stem):
                raw = load_json(path)
                case = Case.load(raw)
                plan = benchmark.greedy(raw)
                result = build_solution(case, plan)
                self.assertTrue(result.feasible, result.errors)
                checked = benchmark.evaluate(raw, result.solution)
                self.assertTrue(checked["complete"])
                self.assertAlmostEqual(checked["makespan_minutes"],
                                       result.metrics["makespan_minutes"], places=6)
                self.assertAlmostEqual(checked["distance_km"],
                                       result.metrics["distance_km"], places=6)


if __name__ == "__main__":
    unittest.main()
