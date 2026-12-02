import json
from pathlib import Path
import unittest

from Benchmakrs.benchmarks_v2.benchmark import evaluate
from Vizualizer.serve import DemoRun


CASES = Path(__file__).resolve().parents[1] / "Benchmakrs" / "benchmarks_v2" / "cases"


def read_case(name):
    return json.loads((CASES / f"{name}.json").read_text(encoding="utf-8"))


class DemoRunTests(unittest.TestCase):
    def test_manual_closure_and_export(self):
        scenarios = [
            ("edge_closure_detour", ["X_D", "D_X"], 8.00, 4.90),
            ("medium_evening_s98", ["n006_n007", "n007_n006"], 56.12, 48.77),
            ("hard_evening_s45", ["n050_n051", "n051_n050"], 107.51, 142.99),
        ]
        for name, edges, minutes, km in scenarios:
            with self.subTest(case=name):
                case = read_case(name)
                run = DemoRun({**case, "events": []})
                run.advance(1)
                if name == "edge_closure_detour":
                    with self.assertRaisesRegex(ValueError, "Road occupied by v0"):
                        run.close(["A_X", "X_A"])
                    self.assertEqual(run.state()["closures"], [])
                run.close(edges)
                self.assertEqual(run.state()["closures"], [{"at_minute": 1, "edge_ids": edges}])
                run.advance(case["deadline_minutes"])
                final = run.state()
                self.assertTrue(final["finished"])
                self.assertTrue(final["metrics"]["complete"])
                self.assertEqual(final["metrics"]["reroute_count"], 1)
                exported = final["export"]
                replay = evaluate(exported["caseData"], exported["solution"])
                self.assertTrue(replay["complete"])
                self.assertEqual(replay["unmet_target"], 0)
                self.assertAlmostEqual(replay["makespan_minutes"], minutes)
                self.assertAlmostEqual(replay["distance_km"], km)

    def test_scheduled_closure_enters_forecast_when_reported(self):
        run = DemoRun(read_case("edge_closure_detour"))
        self.assertEqual(run.state()["forecast"]["metrics"]["makespan_minutes"], 4)
        run.advance(1)
        self.assertEqual(run.state()["forecast"]["metrics"]["makespan_minutes"], 8)
        self.assertEqual(run.state()["metrics"]["reroute_count"], 0)
        run.advance(2)
        reroutes = [event for event in run.state()["log"] if event["type"] == "reroute"]
        self.assertEqual(reroutes[0]["new_edge_ids"], ["X_C", "C_D"])
