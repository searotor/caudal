"""Geometry of the Sankey diagram (SPEC 5.11): pure, `Decimal`, no styles and no scripts.

Three columns: the sources, one central node and the destinations. Every node is a rectangle
whose height is proportional to its value, and every link a closed SVG path between a node and
the central one. The template draws them with presentation attributes and classes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Final, Literal

from app.core.calc.reports import Flow, FlowNode

NODE_WIDTH: Final = 14
GAP: Final = 6
LABEL_GAP: Final = 15  # between two labels of a column, in viewBox units (13 px text)
SMALL_NODE: Final = 34  # below it, narrow screens leave the name to the table
_Q = Decimal("0.01")

Column = Literal["left", "center", "right"]


@dataclass(frozen=True)
class SankeyNode:
    key: str
    column: Column
    label_kind: str
    category_id: int | None
    x: str
    y: str
    width: str
    height: str
    label_y: str  # middle of the node, moved down when the label above would cover it
    small: bool


@dataclass(frozen=True)
class SankeyLink:
    key: str  # of the outer node
    column: Column
    label_kind: str
    d: str  # SVG path


@dataclass(frozen=True)
class SankeyGeometry:
    width: int
    height: int
    nodes: tuple[SankeyNode, ...]
    links: tuple[SankeyLink, ...]


def _n(value: Decimal) -> str:
    return format(value.quantize(_Q, rounding=ROUND_HALF_EVEN), "f")


def _band(x0: Decimal, y0: Decimal, x1: Decimal, y1: Decimal, h0: Decimal, h1: Decimal) -> str:
    """A ribbon from (x0, y0) of height h0 to (x1, y1) of height h1."""
    mid = _n((x0 + x1) / 2)
    return (
        f"M{_n(x0)},{_n(y0)} C{mid},{_n(y0)} {mid},{_n(y1)} {_n(x1)},{_n(y1)} "
        f"L{_n(x1)},{_n(y1 + h1)} C{mid},{_n(y1 + h1)} {mid},{_n(y0 + h0)} "
        f"{_n(x0)},{_n(y0 + h0)} Z"
    )


def _label_rows(middles: Sequence[Decimal], height: int) -> list[Decimal]:
    """The vertical place of each label of a column: at the middle of its node, kept
    ``LABEL_GAP`` from the one above and, when the column is full, pushed back up."""
    rows: list[Decimal] = []
    for middle in middles:
        rows.append(middle if not rows else max(middle, rows[-1] + LABEL_GAP))
    limit = Decimal(height)
    for index in range(len(rows) - 1, -1, -1):
        rows[index] = min(rows[index], limit)
        limit = rows[index] - LABEL_GAP
    return rows


def sankey_layout(flow: Flow, width: int, height: int) -> SankeyGeometry:
    """`width` × `height` viewBox; an empty flow has no nodes."""
    if flow.total <= 0:
        return SankeyGeometry(width, height, (), ())
    with localcontext() as ctx:
        ctx.prec = 34
        rows = max(len(flow.left), len(flow.right))
        scale = Decimal(height - GAP * (rows - 1)) / flow.total
        center_height = flow.total * scale
        center_x = Decimal(width - NODE_WIDTH) / 2
        center_y = (Decimal(height) - center_height) / 2
        nodes = [
            SankeyNode(
                "period",
                "center",
                "period",
                None,
                _n(center_x),
                _n(center_y),
                _n(Decimal(NODE_WIDTH)),
                _n(center_height),
                _n(center_y + center_height / 2),
                False,
            )
        ]
        links: list[SankeyLink] = []

        def side(items: Sequence[FlowNode], column: Column, x: Decimal) -> None:
            used = sum((n.value for n in items), Decimal(0)) * scale + GAP * (len(items) - 1)
            y = (Decimal(height) - used) / 2
            inner = center_y
            middles: list[Decimal] = []
            top = y
            for node in items:
                middles.append(top + node.value * scale / 2)
                top += node.value * scale + GAP
            for node, label_y in zip(items, _label_rows(middles, height), strict=True):
                size = node.value * scale
                nodes.append(
                    SankeyNode(
                        node.key,
                        column,
                        node.label_kind,
                        node.category_id,
                        _n(x),
                        _n(y),
                        _n(Decimal(NODE_WIDTH)),
                        _n(size),
                        _n(label_y),
                        size <= SMALL_NODE,
                    )
                )
                if column == "left":
                    d = _band(x + NODE_WIDTH, y, center_x, inner, size, size)
                else:
                    d = _band(center_x + NODE_WIDTH, inner, x, y, size, size)
                links.append(SankeyLink(node.key, column, node.label_kind, d))
                y += size + GAP
                inner += size

        side(flow.left, "left", Decimal(0))
        side(flow.right, "right", Decimal(width - NODE_WIDTH))
    return SankeyGeometry(width, height, tuple(nodes), tuple(links))
