"""Case loading, alias tolerance and evaluator-style validation."""

from __future__ import annotations

import copy
import unittest

from router import Case, CaseError, parse_plan
from tests.support import REFERENCE_DIR, evaluator, load_json, make_case, reference_cases


class LoadingTests(unittest.TestCase):
    def test_loads_reference_case(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json", strict=True)
        self.assertEqual(case.period, "morning")
        self.assertEqual(case.stock_total, 150)
        self.assertEqual(len(case.nodes), 5)
        self.assertEqual(len(case.edges), 10)
        self.assertEqual(case.trucks["v0"].start_node_id, "A")
        self.assertEqual(case.edges["A_X"].distance_km, 1.0)
        self.assertEqual(case.edges["X_D"].minutes("morning"), 2.0)
        self.assertEqual(case.stations["d"].target, 150)
        self.assertEqual(case.events[0].at_minute, 1.0)
        self.assertEqual(case.window_minutes, 180)

    def test_loads_every_published_case(self):
        for path in sorted((REFERENCE_DIR.parent / "cases").glob("*.json")):
            with self.subTest(path=path.name):
                case = Case.load(path, strict=True)
                self.assertGreaterEqual(len(case.nodes), 5)
                self.assertGreaterEqual(len(case.edges), 5)

    def test_alias_schema_matches_official_schema(self):
        raw = load_json(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        alias = copy.deepcopy(raw)
        alias["period"] = "day"
        alias["nodes"] = [{"node_id": item["id"]} for item in alias["nodes"]]
        alias["edges"] = [
            {
                "eid": item["id"],
                "u": item["from"],
                "v": item["to"],
                "length_km": item["distance_km"],
                "minutes": item["travel_minutes"],
            }
            for item in alias["edges"]
        ]
        alias["stations"] = [
            {"station_id": item["id"], "node": item["node_id"],
             "current": item["available"], "desired": item["target"]}
            for item in alias["stations"]
        ]
        alias["trucks"] = [
            {"van_id": item["id"], "start": item["start_node_id"],
             "capacity": item["capacity"], "initial_load": item["initial_load"]}
            for item in alias["trucks"]
        ]
        alias["events"] = [
            {"minute": item["at_minute"], "edges": item["edge_ids"]} for item in alias["events"]
        ]
        official = Case.load(raw, strict=True)
        mapped = Case.load(alias, strict=True)
        self.assertEqual(mapped.period, "daytime")
        self.assertEqual(mapped.edges["A_X"].minutes("daytime"), 2.0)
        self.assertEqual({edge.id for edge in official.edges.values()},
                         {edge.id for edge in mapped.edges.values()})
        self.assertEqual(official.stock_total, mapped.stock_total)
        self.assertEqual(mapped.stations["d"].target, 150)
        self.assertEqual(mapped.trucks["v0"].start_node_id, "A")
        self.assertEqual(mapped.events[0].at_minute, 1.0)

    def test_period_switch_keeps_graph(self):
        case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_traffic_changes_path.json")
        evening = case.with_period("evening")
        self.assertEqual(evening.period, "evening")
        self.assertEqual(evening.edges["X_D"].minutes("evening"), 10.0)
        self.assertEqual(case.edges["X_D"].minutes("morning"), 2.0)
        self.assertIs(evening.nodes, case.nodes)


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.raw = load_json(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")

    def test_strict_mode_matches_evaluator(self):
        evaluator().validate_case(self.raw)
        Case.load(self.raw, strict=True)

    def test_rejects_broken_graph(self):
        for key, mutate in (
            ("edge endpoint", lambda item: item["edges"][0].update({"to": "Z"})),
            ("self loop", lambda item: item["edges"][0].update({"to": item["edges"][0]["from"]})),
            ("negative distance", lambda item: item["edges"][0].update({"distance_km": -1})),
            ("missing period weight", lambda item: item["edges"][0]["travel_minutes"].pop("night")),
            ("duplicate node", lambda item: item["nodes"].append({"id": "A"})),
            ("duplicate edge", lambda item: item["edges"].append(copy.deepcopy(item["edges"][0]))),
            ("unknown station node", lambda item: item["stations"][0].update({"node_id": "Z"})),
            ("duplicate truck", lambda item: item["trucks"].append(copy.deepcopy(item["trucks"][0]))),
        ):
            with self.subTest(key):
                broken = copy.deepcopy(self.raw)
                mutate(broken)
                with self.assertRaises(CaseError):
                    Case.load(broken)

    def test_strict_checks_stock_trucks_and_deadline(self):
        for key, mutate in (
            ("stock total", lambda item: item["stations"][0].update({"available": 5})),
            ("target total", lambda item: item["stations"][0].update({"target": 1})),
            ("capacity", lambda item: item["trucks"][0].update({"capacity": 8})),
            ("initial load", lambda item: item["trucks"][0].update({"initial_load": 1})),
            ("deadline", lambda item: item.update({"deadline_minutes": 200})),
            ("version", lambda item: item.update({"version": 3})),
            ("distance model", lambda item: item.update({"distance_model": "euclid"})),
            ("closure outside deadline", lambda item: item["events"][0].update({"at_minute": 180})),
        ):
            with self.subTest(key):
                broken = copy.deepcopy(self.raw)
                mutate(broken)
                with self.assertRaises(CaseError):
                    Case.load(broken, strict=True)

    def test_light_mode_allows_graph_only_inputs(self):
        raw = make_case(["A", "B"], [("A", "B", 1.0, 2.0)])
        raw["stations"] = []
        raw["trucks"] = []
        case = Case.load(raw)
        self.assertEqual(len(case.edges), 1)
        self.assertEqual(case.stations, {})
        with self.assertRaises(CaseError):
            case.validate(strict=True)


class PlanParsingTests(unittest.TestCase):
    def test_accepts_evaluator_shape_and_dict_shape(self):
        official = {"routes": [{"truck_id": "v0", "stops": [
            {"station_id": "a", "pickup": 6}, {"station_id": "d", "drop": 6}]}]}
        self.assertEqual(parse_plan(official), {"v0": [
            {"station_id": "a", "pickup": 6}, {"station_id": "d", "drop": 6}]})
        mapped = {"routes": {"v1": [{"station": "b", "pick_up": 2, "dropoff": 1}]}}
        self.assertEqual(parse_plan(mapped), {"v1": [{"station_id": "b", "pickup": 2, "drop": 1}]})

    def test_rejects_bad_stops(self):
        for plan in (
            {"routes": [{"stops": []}]},
            {"routes": [{"truck_id": "v0", "stops": [{"pickup": 1}]}]},
            {"routes": [{"truck_id": "v0", "stops": [{"station_id": "a", "pickup": -1}]}]},
            {"routes": [{"truck_id": "v0", "stops": ["a"]}]},
        ):
            with self.subTest(plan=plan):
                with self.assertRaises(CaseError):
                    parse_plan(plan)


if __name__ == "__main__":
    unittest.main()
