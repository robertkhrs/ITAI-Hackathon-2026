"""Time-aware road closures.

The evaluator applies an event when a van is popped at minute ``m`` such that
``event.at_minute <= m + EPS``.  Edges only ever close (never reopen), so a
schedule can be reduced to "first minute at which the edge is closed".
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Iterable, Mapping, Tuple

from .model import EPS, Case, Closure


@dataclass(frozen=True)
class ClosureSchedule:
    """Maps edge id -> first minute at which the edge is unusable."""

    closing: Mapping[str, float] = field(default_factory=dict)

    # ---------------------------------------------------------------- builders
    @classmethod
    def empty(cls) -> "ClosureSchedule":
        return cls({})

    @classmethod
    def from_case(cls, case: Case, static: Iterable[str] = ()) -> "ClosureSchedule":
        closing: Dict[str, float] = {}
        for event in case.events:
            for edge_id in event.edge_ids:
                current = closing.get(edge_id)
                if current is None or event.at_minute < current:
                    closing[edge_id] = float(event.at_minute)
        for edge_id in static:
            closing[str(edge_id)] = -math.inf
        return cls(closing)

    @classmethod
    def at_minute(cls, edges: Iterable[str], minute: float = 0.0) -> "ClosureSchedule":
        """Convenience for ad-hoc scenarios: everything is closed from ``minute``."""

        return cls({str(edge_id): float(minute) for edge_id in edges})

    # ----------------------------------------------------------------- queries
    def closing_minute(self, edge_id: str) -> float:
        return self.closing.get(edge_id, math.inf)

    def is_closed(self, edge_id: str, minute: float) -> bool:
        limit = self.closing.get(edge_id)
        return limit is not None and minute + EPS >= limit

    def closed_at(self, minute: float) -> FrozenSet[str]:
        return frozenset(edge_id for edge_id, limit in self.closing.items()
                         if minute + EPS >= limit)

    def any_closed_between(self, minute: float) -> bool:
        return any(minute + EPS >= limit for limit in self.closing.values())

    # ------------------------------------------------------------------ combinators
    def with_static(self, edge_ids: Iterable[str]) -> "ClosureSchedule":
        """Return a schedule where ``edge_ids`` are closed from the very start."""

        merged = dict(self.closing)
        for edge_id in edge_ids:
            merged[str(edge_id)] = -math.inf
        return ClosureSchedule(merged)

    def merged(self, other: "ClosureSchedule") -> "ClosureSchedule":
        merged = dict(self.closing)
        for edge_id, minute in other.closing.items():
            current = merged.get(edge_id)
            if current is None or minute < current:
                merged[edge_id] = minute
        return ClosureSchedule(merged)

    def version(self) -> Tuple[Tuple[str, float], ...]:
        """Hashable identity, used as part of router cache keys."""

        return tuple(sorted(self.closing.items()))

    def describe(self) -> str:
        if not self.closing:
            return "no closures"
        parts = []
        for edge_id, minute in sorted(self.closing.items(), key=lambda item: (item[1], item[0])):
            when = "start" if math.isinf(minute) and minute < 0 else f"minute {minute:g}"
            parts.append(f"{edge_id} from {when}")
        return "; ".join(parts)
