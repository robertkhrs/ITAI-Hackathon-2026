"""Render the figures used in docs/ROUTER_GUIDE.md and docs/RESULTS.md.

    python3 tools/make_figures.py

Requires matplotlib (only this optional tool needs it; the router itself is
standard-library only).
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", tempfile.mkdtemp(prefix="router-mpl-"))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from router import Case, Router  # noqa: E402

FIGURES = ROOT / "docs" / "figures"


def positions(case: Case) -> dict:
    if all(node.has_position for node in case.nodes.values()):
        return {node_id: (node.x_km, node.y_km) for node_id, node in case.nodes.items()}
    radius = 1.0
    names = sorted(case.nodes)
    return {
        name: (radius * math.cos(2 * math.pi * index / len(names)),
               radius * math.sin(2 * math.pi * index / len(names)))
        for index, name in enumerate(names)
    }


def draw_network(ax, case: Case, routes=(), closed=(), title="", station_nodes=()):
    points = positions(case)
    if not case.nodes[next(iter(case.nodes))].has_position and len(case.nodes) <= 6:
        # Hand layout for the tiny reference cases (A, B, C, D, X).
        fixed = {"A": (0, 0), "X": (1.4, 0), "D": (3.3, 0), "C": (1.4, 1.5), "B": (3.3, -1.5)}
        points = {name: fixed.get(name, points[name]) for name in case.nodes}
    for edge in case.edges.values():
        start, end = points[edge.source], points[edge.target]
        is_closed = edge.id in closed
        ax.plot([start[0], end[0]], [start[1], end[1]],
                color="#c0392b" if is_closed else "#b8b8b8",
                linestyle="--" if is_closed else "-",
                linewidth=2.2 if is_closed else 1.0, zorder=1)
    for index, route in enumerate(routes):
        offset = (index - (len(routes) - 1) / 2) * 0.05
        for edge_id in route["edge_ids"]:
            edge = case.edges[edge_id]
            (x1, y1), (x2, y2) = points[edge.source], points[edge.target]
            nx, ny = -(y2 - y1), (x2 - x1)
            length = math.hypot(nx, ny) or 1.0
            dx, dy = nx / length * offset, ny / length * offset
            ax.annotate("", xy=(x2 + dx, y2 + dy), xytext=(x1 + dx, y1 + dy),
                        arrowprops=dict(arrowstyle="-|>", color=route["color"],
                                        lw=route.get("width", 2.4), shrinkA=8, shrinkB=8),
                        zorder=3)
    for name, (x, y) in points.items():
        ax.scatter([x], [y], s=420, color="white", edgecolor="#2c3e50", zorder=4, linewidth=1.4)
        ax.text(x, y, name, ha="center", va="center", fontsize=10, fontweight="bold", zorder=5)
    ax.set_title(title, fontsize=11)
    ax.set_aspect("equal")
    ax.margins(0.14)
    ax.axis("off")


def detour_figure():
    case = Case.load(ROOT / "Benchmakrs" / "benchmarks_v2" / "cases" / "edge_closure_detour.json")
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    draw_network(ax, case, routes=[
        {"edge_ids": ["A_X", "X_C", "C_D"], "color": "#1f77b4", "width": 3.0},
        {"edge_ids": ["A_X", "X_D"], "color": "#7f8c8d", "width": 1.6},
    ], closed=("X_D", "D_X"), title="edge_closure_detour: direct road closed at minute 1")
    ax.legend(handles=[
        Line2D([0], [0], color="#1f77b4", lw=3, label="router: A_X, X_C, C_D (8 min, 3.4 km)"),
        Line2D([0], [0], color="#7f8c8d", lw=1.6, label="planned before the event: A_X, X_D"),
        Line2D([0], [0], color="#c0392b", lw=2, linestyle="--", label="closed: X_D, D_X"),
    ], loc="lower center", frameon=False, fontsize=8, bbox_to_anchor=(0.5, -0.12))
    fig.tight_layout()
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / "detour_closure.png", dpi=160, bbox_inches="tight")
    plt.close(fig)


def ring_figure():
    case = Case.load(ROOT / "tests" / "fixtures" / "custom_ring_traffic.json")
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 4.0))
    for ax, period in zip(axes, ("morning", "night")):
        router = Router(case, period=period)
        path = router.route("n0", "n3")
        draw_network(ax, case, routes=[{"edge_ids": path.edge_ids, "color": "#e67e22"}],
                     closed=("n1_n2", "n2_n1"),
                     title=f"{period}: {path.minutes:g} min, {path.distance_km:g} km")
    fig.suptitle("custom_ring_traffic: traffic flips the direction; n1-n2 closes at minute 4",
                 fontsize=10, y=0.99)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(FIGURES / "ring_periods.png", dpi=160, bbox_inches="tight")
    plt.close(fig)


def main() -> int:
    detour_figure()
    ring_figure()
    print(f"figures written to {FIGURES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
