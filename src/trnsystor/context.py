"""DeckContext module - scoped mutable state for a deck's lifecycle.

Instead of relying on class-level globals (Component.UNIT_GRAPH, etc.),
each Deck or standalone session owns a DeckContext that holds the
connection graph, unit counter, canvas, and name/constant registries.
"""

from __future__ import annotations

import itertools
import weakref
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from trnsystor.canvas import StudioCanvas

if TYPE_CHECKING:
    from collections.abc import Iterator

    import networkx as nx

    from trnsystor.externalfile import ExternalFile
    from trnsystor.statement.constant import Constant


def _make_graph() -> nx.MultiDiGraph:
    """Create a new MultiDiGraph, lazily importing networkx."""
    import networkx as nx

    return nx.MultiDiGraph()


@dataclass
class DeckContext:
    """Scoped mutable state for a single deck's lifecycle."""

    graph: nx.MultiDiGraph = field(default_factory=_make_graph)
    unit_counter: Iterator[int] = field(default_factory=lambda: itertools.count(1))
    canvas: StudioCanvas = field(default_factory=StudioCanvas)
    names: set[str] = field(default_factory=set)
    constants: dict[str, Constant] = field(default_factory=dict)
    file_counter: Iterator[int] = field(default_factory=lambda: itertools.count(30))
    external_files: weakref.WeakSet[ExternalFile] = field(
        default_factory=weakref.WeakSet, repr=False
    )

    def free_logical_units(self) -> Iterator[int]:
        """Allocate logical units, skipping those that external files have now."""
        for unit in self.file_counter:
            if all(unit != file._logical_unit_in_use() for file in self.external_files):
                yield unit

    def __deepcopy__(self, memo):
        """Return self on deepcopy - context is shared, not copied."""
        return self


_default_context = DeckContext()
