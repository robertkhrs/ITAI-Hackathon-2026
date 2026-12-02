"""Public API of the participant-2 router.

    from router import Case, Router, ClosureSchedule, build_solution, simulate

The module is dependency-free (Python standard library only) and targets
Python 3.9+.
"""

from .algorithms import ALGORITHMS, Traversal, check_path, shortest_path, shortest_paths_to_many
from .engine import RoutePath, RoutePlan, Router
from .graph import RoadGraph
from .model import PERIODS, WINDOWS, Case, CaseError, Closure, Edge, Node, Station, Truck, parse_plan
from .schedule import ClosureSchedule
from .sheet import BuildResult, build_solution, simulate, solution_summary

__all__ = [
    "ALGORITHMS",
    "PERIODS",
    "WINDOWS",
    "BuildResult",
    "Case",
    "CaseError",
    "Closure",
    "ClosureSchedule",
    "Edge",
    "Node",
    "RoadGraph",
    "RoutePath",
    "RoutePlan",
    "Router",
    "Station",
    "Traversal",
    "Truck",
    "build_solution",
    "check_path",
    "parse_plan",
    "shortest_path",
    "shortest_paths_to_many",
    "simulate",
    "solution_summary",
]

__version__ = "0.1.0"
