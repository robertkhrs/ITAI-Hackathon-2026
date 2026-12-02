"""CLI smoke tests: info, route, sheet, simulate, bench, demo, validate."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from router import cli
from tests.support import REFERENCE_DIR, evaluator, load_json


CASE = REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json"


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([str(item) for item in argv])
        return code, out.getvalue(), err.getvalue()

    def test_info(self):
        code, out, _ = self.run_cli(["info", CASE, "--strict", "--verbose"])
        self.assertEqual(code, 0)
        self.assertIn("edge_closure_detour", out)
        self.assertIn("X_D", out)

    def test_route_json(self):
        code, out, _ = self.run_cli(["route", CASE, "--from", "A", "--to", "D", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["edge_ids"], ["A_X", "X_C", "C_D"])
        self.assertEqual(payload["minutes"], 8.0)

    def test_route_unknown_node_fails(self):
        code, out, _ = self.run_cli(["route", CASE, "--from", "A", "--to", "Z"])
        self.assertEqual(code, 1)
        self.assertIn("no path", out)

    def test_route_with_timed_closure(self):
        code, out, _ = self.run_cli(["route", CASE, "--from", "X", "--to", "D",
                                     "--depart", "0", "--at", "0:X_D", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["edge_ids"], ["X_C", "C_D"])

    def test_sheet_and_simulate_round_trip(self):
        plan = load_json(REFERENCE_DIR / "edge_closure_detour.json")["solution"]
        with tempfile.TemporaryDirectory() as folder:
            plan_path = Path(folder) / "plan.json"
            solution_path = Path(folder) / "solution.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            code, out, _ = self.run_cli(["sheet", CASE, plan_path, "--out", solution_path])
            self.assertEqual(code, 0, out)
            self.assertTrue(solution_path.exists())
            solution = load_json(solution_path)
            self.assertEqual(len(solution["routes"]), 2)
            checked = evaluator().evaluate(load_json(CASE), solution)
            self.assertTrue(checked["complete"])
            code, out, _ = self.run_cli(["simulate", CASE, solution_path, "--json"])
            self.assertEqual(code, 0)
            metrics = json.loads(out)
            self.assertAlmostEqual(metrics["makespan_minutes"], 8.0)

    def test_sheet_with_reactive_strategy(self):
        plan = load_json(REFERENCE_DIR / "edge_closure_detour.json")["solution"]
        with tempfile.TemporaryDirectory() as folder:
            plan_path = Path(folder) / "plan.json"
            solution_path = Path(folder) / "solution.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            code, out, _ = self.run_cli(["sheet", CASE, plan_path, "--strategy", "reactive",
                                         "--out", solution_path])
            self.assertEqual(code, 0, out)
            checked = evaluator().evaluate(load_json(CASE), load_json(solution_path))
            self.assertTrue(checked["complete"])

    def test_bench(self):
        code, out, _ = self.run_cli(["bench", CASE, "--pairs", "20"])
        self.assertEqual(code, 0)
        self.assertIn("arrival mismatches: 0", out)

    def test_demo(self):
        code, out, _ = self.run_cli(["demo", CASE])
        self.assertEqual(code, 0)
        self.assertIn("closure hit", out)
        self.assertIn("makespan_minutes", out)

    def test_validate(self):
        code, out, _ = self.run_cli(["validate", CASE])
        self.assertEqual(code, 0)
        self.assertIn("valid", out)

    def test_missing_file_fails(self):
        code, _, err = self.run_cli(["info", "does-not-exist.json"])
        self.assertEqual(code, 1)
        self.assertIn("Cannot read case", err)


if __name__ == "__main__":
    unittest.main()
