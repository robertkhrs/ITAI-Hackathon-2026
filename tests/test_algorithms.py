"""Search correctness: brute-force cross-check, time-aware closures, tie-breaks."""

from __future__ import annotations

import itertools
import math
import random
import unittest

from router import Case, ClosureSchedule, Router, check_path, shortest_path, shortest_paths_to_many
from router.graph import RoadGraph
from tests.support import REFERENCE_DIR, make_case


def brute_force(graph, source, target, period, schedule, depart):
    """All simple paths (small graphs only), lexicographic (arrival, km)."""

    best = None

    def visit(node, minute, km, visited):
        nonlocal best
        if node == target:
            candidate = (minute, km)
            if best is None or candidate < best:
                best = candidate
            return
        for edge in graph.outgoing[node]:
            if edge.target in visited or schedule.is_closed(edge.id, minute):
                continue
            visit(edge.target, minute + edge.minutes(period), km + edge.distance_km,
                  visited | {edge.target})

    visit(source, depart, 0.0, frozenset({source}))
    return best


def random_case(rng, size=5, extra=4):
    names = [f"n{index}" for index in range(size)]
    edges = []
    used = set()

    def add(source, target, km, minutes):
        if source == target or (source, target) in used:
            return
        used.add((source, target))
        edges.append((source, target, round(km, 2), round(minutes, 2)))

    for index in range(size):
        source, target = names[index], names[(index + 1) % size]
        add(source, target, rng.uniform(0.5, 2.0), rng.uniform(1.0, 4.0))
        add(target, source, rng.uniform(0.5, 2.0), rng.uniform(1.0, 4.0))
    for _ in range(extra):
        source, target = rng.sample(names, 2)
        add(source, target, rng.uniform(0.5, 2.0), rng.uniform(1.0, 4.0))
    case = make_case(names, edges, period="morning")
    for node in case["nodes"]:
        node["x_km"] = rng.uniform(0, 4)
        node["y_km"] = rng.uniform(0, 4)
    return Case.load(case)


class BruteForceTests(unittest.TestCase):
    def test_random_graphs_match_exhaustive_search(self):
        rng = random.Random(2026)
        for trial in range(12):
            case = random_case(rng)
            graph = RoadGraph.from_case(case)
            closed = set()
            if graph.edges:
                closed = set(rng.sample(sorted(graph.edges), min(2, len(graph.edges))))
            schedule = ClosureSchedule.at_minute(closed)
            nodes = sorted(case.nodes)
            for source, target in itertools.product(nodes, nodes):
                for depart in (0.0, 1.0, 2.5):
                    with self.subTest(trial=trial, source=source, target=target, depart=depart):
                        expected = brute_force(graph, source, target, case.period, schedule, depart)
                        result = shortest_path(graph, source, target, case.period, schedule, depart)
                        if expected is None:
                            self.assertIsNone(result)
                            continue
                        self.assertIsNotNone(result)
                        self.assertAlmostEqual(result.arrival_minute, expected[0], places=9)
                        self.assertAlmostEqual(result.distance_km, expected[1], places=9)

    def test_astar_never_worse_than_dijkstra(self):
        rng = random.Random(77)
        for trial in range(8):
            case = random_case(rng, size=6, extra=6)
            graph = RoadGraph.from_case(case)
            nodes = sorted(case.nodes)
            for source, target in itertools.product(nodes, nodes):
                with self.subTest(trial=trial, source=source, target=target):
                    left = shortest_path(graph, source, target, case.period, algorithm="dijkstra")
                    right = shortest_path(graph, source, target, case.period, algorithm="astar")
                    if left is None:
                        self.assertIsNone(right)
                        continue
                    self.assertIsNotNone(right)
                    self.assertAlmostEqual(left.arrival_minute, right.arrival_minute, places=9)
                    self.assertLessEqual(right.distance_km, left.distance_km + 1e-9)


class PathTests(unittest.TestCase):
    def test_detour_avoids_blocked_shortcut(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        graph = RoadGraph.from_case(case)
        schedule = ClosureSchedule.from_case(case)
        early = shortest_path(graph, "A", "D", "morning", ClosureSchedule.empty(), 0.0)
        late = shortest_path(graph, "A", "D", "morning", schedule, 0.0)
        self.assertEqual(early.edge_ids, ("A_X", "X_D"))
        self.assertEqual(late.edge_ids, ("A_X", "X_C", "C_D"))
        self.assertAlmostEqual(late.arrival_minute, 8.0)
        self.assertAlmostEqual(late.distance_km, 3.4)

    def test_entering_before_closure_is_allowed(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_during_traversal.json")
        graph = RoadGraph.from_case(case)
        schedule = ClosureSchedule.from_case(case)
        result = shortest_path(graph, "A", "D", "morning", schedule, 0.0)
        self.assertEqual(result.edge_ids, ("A_X", "X_D"))
        self.assertAlmostEqual(result.arrival_minute, 4.0)

    def test_origin_equals_target(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        result = shortest_path(RoadGraph.from_case(case), "A", "A", "morning")
        self.assertEqual(result.edge_ids, ())
        self.assertEqual(result.distance_km, 0.0)
        self.assertEqual(result.minutes, 0.0)

    def test_unreachable(self):
        raw = make_case(["A", "B", "C"], [("A", "B", 1.0, 2.0), ("B", "C", 1.0, 2.0)])
        raw["nodes"].append({"id": "Z"})
        case = Case.load(raw)
        self.assertIsNone(shortest_path(RoadGraph.from_case(case), "A", "Z", "morning"))
        self.assertIsNone(shortest_path(RoadGraph.from_case(case), "C", "A", "morning"))

    def test_parallel_edges_and_tie_break(self):
        raw = make_case(["S", "T"], [("S", "T", 2.6, 4.0), ("S", "T", 2.2, 4.0), ("S", "T", 3.0, 4.0)])
        case = Case.load(raw)
        graph = RoadGraph.from_case(case)
        self.assertEqual(len(graph.edges), 3)
        result = shortest_path(graph, "S", "T", "morning")
        self.assertAlmostEqual(result.arrival_minute, 4.0)
        self.assertAlmostEqual(result.distance_km, 2.2)
        self.assertEqual(len(result.edge_ids), 1)

    def test_tie_break_prefers_fewer_kilometres(self):
        raw = make_case(["S", "A", "T"], [
            ("S", "A", 1.0, 2.0), ("A", "T", 1.0, 2.0), ("S", "T", 2.5, 4.0)])
        graph = RoadGraph.from_case(Case.load(raw))
        result = shortest_path(graph, "S", "T", "morning")
        self.assertEqual(result.edge_ids, ("S_A", "A_T"))
        self.assertAlmostEqual(result.distance_km, 2.0)

    def test_period_changes_route(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_traffic_changes_path.json")
        graph = RoadGraph.from_case(case)
        morning = shortest_path(graph, "A", "D", "morning")
        evening = shortest_path(graph, "A", "D", "evening")
        self.assertEqual(morning.edge_ids, ("A_X", "X_D"))
        self.assertEqual(evening.edge_ids, ("A_X", "X_C", "C_D"))

    def test_check_path(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        graph = RoadGraph.from_case(case)
        schedule = ClosureSchedule.from_case(case)
        ok, problems, arrival, distance = check_path(
            graph, ["A_X", "X_C", "C_D"], "A", "D", "morning", schedule)
        self.assertTrue(ok, problems)
        self.assertAlmostEqual(arrival, 8.0)
        self.assertAlmostEqual(distance, 3.4)
        for edges, message in (
            (["A_X", "X_D"], "closed"),
            (["X_A"], "starts at"),
            (["A_X"], "expected"),
            (["A_X", "NOPE"], "unknown edge"),
        ):
            with self.subTest(edges=edges):
                ok, problems, _, _ = check_path(graph, edges, "A", "D", "morning", schedule)
                self.assertFalse(ok)
                self.assertTrue(any(message in problem for problem in problems), problems)

    def test_one_to_many_matches_individual_queries(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        graph = RoadGraph.from_case(case)
        targets = ["A", "B", "C", "D", "X"]
        many = shortest_paths_to_many(graph, "A", targets, "morning")
        for target in targets:
            single = shortest_path(graph, "A", target, "morning")
            if single is None:
                self.assertIsNone(many[target])
                continue
            self.assertAlmostEqual(many[target].arrival_minute, single.arrival_minute, places=9)
            self.assertAlmostEqual(many[target].distance_km, single.distance_km, places=9)

    def test_unknown_nodes_and_algorithm(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        graph = RoadGraph.from_case(case)
        with self.assertRaises(Exception):
            shortest_path(graph, "A", "Z", "morning")
        with self.assertRaises(Exception):
            shortest_path(graph, "A", "D", "morning", algorithm="bfs")


if __name__ == "__main__":
    unittest.main()
