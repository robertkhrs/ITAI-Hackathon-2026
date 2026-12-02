"""Closure schedule semantics (must match the evaluator's event timing)."""

from __future__ import annotations

import math
import unittest

from router import Case, ClosureSchedule
from tests.support import REFERENCE_DIR


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.case = Case.load(REFERENCE_DIR.parent / "cases" / "edge_closure_detour.json")
        self.schedule = ClosureSchedule.from_case(self.case)

    def test_closing_minute(self):
        self.assertEqual(self.schedule.closing_minute("X_D"), 1.0)
        self.assertEqual(self.schedule.closing_minute("D_X"), 1.0)
        self.assertEqual(self.schedule.closing_minute("A_X"), math.inf)

    def test_event_applies_from_its_minute_inclusive(self):
        self.assertFalse(self.schedule.is_closed("X_D", 0.0))
        self.assertFalse(self.schedule.is_closed("X_D", 0.999))
        self.assertTrue(self.schedule.is_closed("X_D", 1.0))
        self.assertTrue(self.schedule.is_closed("X_D", 1.0000000001))
        self.assertTrue(self.schedule.is_closed("X_D", 2.0))

    def test_closed_at(self):
        self.assertEqual(self.schedule.closed_at(0.0), frozenset())
        self.assertEqual(self.schedule.closed_at(1.0), frozenset({"X_D", "D_X"}))
        self.assertEqual(self.schedule.closed_at(50.0), frozenset({"X_D", "D_X"}))

    def test_static_and_merged(self):
        static = self.schedule.with_static(["A_X"])
        self.assertTrue(static.is_closed("A_X", -10.0))
        self.assertFalse(static.is_closed("X_D", 0.0))
        merged = static.merged(ClosureSchedule({"X_C": 5.0}))
        self.assertTrue(merged.is_closed("A_X", 0.0))
        self.assertTrue(merged.is_closed("X_C", 5.0))
        self.assertFalse(merged.is_closed("X_C", 4.999))
        self.assertEqual(merged.closing_minute("X_D"), 1.0)

    def test_version_is_stable_and_hashable(self):
        same = ClosureSchedule.from_case(self.case)
        self.assertEqual(same.version(), self.schedule.version())
        self.assertEqual(hash(same.version()), hash(self.schedule.version()))
        self.assertNotEqual(same.with_static(["A_X"]).version(), self.schedule.version())

    def test_empty(self):
        empty = ClosureSchedule.empty()
        self.assertFalse(empty.any_closed_between(0.0))
        self.assertEqual(empty.closed_at(10.0), frozenset())
        self.assertEqual(empty.describe(), "no closures")

    def test_describe(self):
        text = self.schedule.describe()
        self.assertIn("X_D", text)
        self.assertIn("minute 1", text)


if __name__ == "__main__":
    unittest.main()
