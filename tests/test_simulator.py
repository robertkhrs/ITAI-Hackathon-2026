"""Check live actions, reference cases, and the exported v2 paths."""

import unittest

from Benchmakrs.benchmarks_v2.benchmark import evaluate
from simulator import Simulator, plan_with_router
from tests.support import CASES_DIR, REFERENCE_DIR, load_json, reference_cases


def fixture(name):
    case = load_json(CASES_DIR / f"{name}.json")
    ref = load_json(REFERENCE_DIR / f"{name}.json")
    return case, ref["solution"], ref["expected"]


def detour_without_events():
    case, plan, _ = fixture("edge_closure_detour")
    case["events"] = []
    return case, plan


class SimulatorTests(unittest.TestCase):
    def assert_replay(self, sim):
        solution = sim.solution()
        self.assertEqual(set(solution), {"routes"})
        for route in solution["routes"]:
            self.assertEqual(set(route), {"truck_id", "stops"})
            for stop in route["stops"]:
                self.assertEqual(set(stop), {"station_id", "pickup", "drop", "edge_ids"})
        replay = evaluate(sim.case_for_replay(), solution)
        metrics = sim.metrics()
        for key in ("makespan_minutes", "distance_km"):
            self.assertAlmostEqual(replay[key], metrics[key])
        for key in ("complete", "unmet_target"):
            self.assertEqual(replay[key], metrics[key])
        state = sim.snapshot()
        self.assertEqual(replay["final_stock"], state["stock"])
        self.assertEqual(replay["reroute_count"], 0)
        for route in replay["routes"]:
            self.assertEqual(route["edge_ids"], state["trucks"][route["truck_id"]]["traveled_edge_ids"])

    def test_all_nine_reference_cases(self):
        paths = reference_cases()
        self.assertEqual(len(paths), 9)
        for path in paths:
            with self.subTest(case=path.stem):
                case, plan, expected = fixture(path.stem)
                sim = Simulator(case, plan)
                total = sum(station["available"] for station in case["stations"])
                while not sim.done:
                    self.assertTrue(sim.step())
                    self.assertEqual(sim.snapshot()["scooter_total"], total)
                for key, value in expected.items():
                    if key == "complete":
                        self.assertIs(sim.metrics()[key], value)
                    else:
                        self.assertAlmostEqual(sim.metrics()[key], value)
                self.assert_replay(sim)

    def test_new_closure_while_driving_keeps_load_and_history(self):
        case, plan = detour_without_events()
        sim = Simulator(case, plan)
        sim.advance_to(1)
        van = sim.snapshot()["trucks"]["v0"]
        self.assertEqual(van["traversal"]["edge_id"], "A_X")
        self.assertEqual(van["traversal"]["progress"], 0.5)
        self.assertEqual(van["remaining_edge_ids"], ["X_D"])
        self.assertEqual(van["load"], 6)
        self.assertEqual(van["completed_stops"][0]["station_id"], "a")

        sim.add_closure(["A_X", "X_D", "D_X"])
        sim.advance_to(1)
        van = sim.snapshot()["trucks"]["v0"]
        self.assertTrue(van["reroute_pending"])
        self.assertEqual(van["traversal"]["edge_id"], "A_X")
        self.assertEqual(sim.metrics()["reroute_count"], 0)

        sim.step()
        van = sim.snapshot()["trucks"]["v0"]
        self.assertEqual(van["traversal"]["edge_id"], "X_C")
        self.assertEqual(van["traveled_edge_ids"], ["A_X"])
        self.assertEqual(van["load"], 6)
        self.assertEqual(len(van["completed_stops"]), 1)
        reroutes = [entry for entry in sim.journal() if entry["type"] == "reroute"]
        self.assertEqual(len(reroutes), 1)
        self.assertEqual(reroutes[0]["at_minute"], 2)
        self.assertEqual(reroutes[0]["old_route"], ["X_D"])
        self.assertEqual(reroutes[0]["new_route"], ["X_C", "C_D"])
        self.assertEqual(reroutes[0]["load"], 6)

        self.assertTrue(sim.run()["complete"])
        self.assertEqual(sim.metrics()["reroute_count"], 1)
        self.assertEqual(case["events"], [])
        self.assertEqual(len(sim.case_for_replay()["events"]), 1)
        self.assert_replay(sim)

    def test_no_path_after_closure(self):
        case, plan = detour_without_events()
        sim = Simulator(case, plan)
        sim.advance_to(1)
        sim.add_closure(["X_D", "X_C"])
        metrics = sim.run()
        self.assertFalse(metrics["complete"])
        self.assertEqual(metrics["reroute_count"], 0)
        self.assertIn("no path", metrics["errors"][0])
        self.assertEqual(metrics["unmet_target"], 6)
        state = sim.snapshot()
        van = state["trucks"]["v0"]
        self.assertEqual(van["status"], "failed")
        self.assertEqual(van["node_id"], "X")
        self.assertEqual(van["load"], 6)
        self.assertEqual(van["traveled_edge_ids"], ["A_X"])
        self.assertEqual(state["scooter_total"], 150)
        self.assertFalse(evaluate(sim.case_for_replay(), sim.solution())["complete"])
        failed_reroute = next(entry for entry in sim.journal() if entry["type"] == "reroute")
        self.assertIsNone(failed_reroute["new_route"])

    def test_close_at_departure_time(self):
        case, plan = detour_without_events()
        sim = Simulator(case, plan)
        sim.advance_to(2, include_at=False)
        sim.add_closure("X_D")
        events = sim.advance_to(2)
        self.assertEqual(events[0]["type"], "road_closure")
        self.assertEqual(events[-1]["edge_id"], "X_C")
        self.assertTrue(sim.run()["complete"])
        self.assert_replay(sim)

    def test_near_equal_time_uses_evaluator_tolerance(self):
        case, plan = detour_without_events()
        case["events"] = [{"at_minute": 2 + 5e-10, "edge_ids": ["X_D"]}]
        sim = Simulator(case, plan)
        self.assertTrue(sim.run()["complete"])
        self.assertEqual(sim.metrics()["reroute_count"], 1)
        self.assert_replay(sim)
        self.assertEqual(sorted(e["at_minute"] for e in sim.journal()),
                         [e["at_minute"] for e in sim.journal()])

    def test_reject_closure_that_would_rewrite_an_entry(self):
        case, plan = detour_without_events()
        sim = Simulator(case, plan)
        sim.advance_to(2)
        with self.assertRaisesRegex(ValueError, "already entered"):
            sim.add_closure("X_D")
        self.assertEqual(sim.case_for_replay()["events"], [])
        self.assertTrue(sim.run()["complete"])

    def test_anticipative_uses_case_events_and_live_events_still_arrive_late(self):
        case, plan, _ = fixture("edge_closure_detour")
        sim = Simulator(case, plan, mode="anticipative", algorithm="astar")
        sim.step()
        self.assertEqual(sim.snapshot()["trucks"]["v0"]["remaining_edge_ids"], ["X_C", "C_D"])
        self.assertEqual(sim.run()["reroute_count"], 0)
        self.assert_replay(sim)

        case["events"] = []
        sim = Simulator(case, plan, mode="anticipative")
        sim.advance_to(1)
        self.assertEqual(sim.snapshot()["trucks"]["v0"]["remaining_edge_ids"], ["X_D"])
        sim.add_closure("X_D")
        self.assertEqual(sim.run()["reroute_count"], 1)
        self.assert_replay(sim)

    def test_deadline_keeps_only_traveled_edges(self):
        case, plan, _ = fixture("edge_closure_detour")
        case["deadline_minutes"] = 6
        sim = Simulator(case, plan)
        metrics = sim.run()
        self.assertFalse(metrics["complete"])
        self.assertIn("deadline exceeded", metrics["errors"][0])
        self.assertEqual(metrics["makespan_minutes"], 5)
        van = sim.snapshot()["trucks"]["v0"]
        self.assertEqual(van["traveled_edge_ids"], ["A_X", "X_C"])
        self.assertEqual(van["load"], 6)

    def test_deadline_tolerance_matches_run_and_step(self):
        case, plan = detour_without_events()
        case["deadline_minutes"] = 4 - 5e-10
        sim = Simulator(case, plan)
        while not sim.done:
            sim.step()
        self.assertTrue(sim.metrics()["complete"])
        self.assert_replay(sim)

    def test_drop_before_pickup(self):
        case, _, _ = fixture("edge_balanced")
        plan = {"v0": [{"station_id": "d", "pickup": 10},
                       {"station_id": "a", "drop": 10, "pickup": 10},
                       {"station_id": "d", "drop": 10}]}
        sim = Simulator(case, plan)
        self.assertTrue(sim.run()["complete"])
        transfers = [entry["type"] for entry in sim.journal() if entry["type"] in ("pickup", "drop")]
        self.assertEqual(transfers, ["pickup", "drop", "pickup", "drop"])
        self.assert_replay(sim)

    def test_invalid_stop_is_atomic_and_vans_share_stock(self):
        case, _ = detour_without_events()
        case["trucks"][1]["start_node_id"] = "A"
        plan = [{"truck_id": truck, "stops": [{"station_id": "a", "pickup": 6},
                                             {"station_id": "d", "drop": 6}]}
                for truck in ("v1", "v0")]
        sim = Simulator(case, plan)
        sim.step()
        self.assertEqual(sim.snapshot()["trucks"]["v0"]["load"], 6)
        self.assertEqual(sim.snapshot()["trucks"]["v1"]["load"], 0)
        self.assertIn("insufficient stock", sim.metrics()["errors"][0])
        self.assertEqual(sim.snapshot()["scooter_total"], 150)

        case, _ = detour_without_events()
        sim = Simulator(case, {"v0": [{"station_id": "d", "pickup": 11}]})
        self.assertIn("capacity exceeded", sim.run()["errors"][0])
        self.assertEqual(sim.snapshot()["stock"]["d"], 138)
        self.assertEqual(sim.snapshot()["trucks"]["v0"]["load"], 0)

    def test_planner_with_router_at_each_difficulty(self):
        for difficulty in ("easy", "medium", "hard"):
            for period in ("morning", "evening"):
                case_id = f"{difficulty}_{period}_s11"
                with self.subTest(case=case_id):
                    case = load_json(CASES_DIR / f"{case_id}.json")
                    sim = Simulator(case, plan_with_router(case))
                    self.assertTrue(sim.run()["complete"])
                    self.assert_replay(sim)


if __name__ == "__main__":
    unittest.main()
