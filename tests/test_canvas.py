import itertools

import pytest
from shapely.geometry import Point

from trnsystor.canvas import StudioCanvas
from trnsystor.context import DeckContext
from trnsystor.trnsysmodel import TrnsysModel


def test_shortest_path_uses_step():
    canvas = StudioCanvas(width=20, height=10, step=10)
    start = Point(0, 0)
    end = Point(20, 0)
    path = canvas.shortest_path(start, end, donotcross=False)
    assert path is not None
    assert list(path.coords) == [(0, 0), (10, 0), (20, 0)]


def test_blocked_edges_prevent_reuse():
    canvas = StudioCanvas(width=20, height=10, step=10)
    start = Point(0, 0)
    end = Point(20, 0)
    first = canvas.shortest_path(start, end, donotcross=True)
    assert first is not None
    second = canvas.shortest_path(start, end, donotcross=True)
    assert list(second.coords) == [
        (0, 0),
        (0, 10),
        (10, 10),
        (20, 10),
        (20, 0),
    ]


def _edges(path):
    """Return the set of undirected unit edges of a routed path."""
    return {tuple(sorted(edge)) for edge in itertools.pairwise(path.coords)}


def test_more_than_four_links_from_same_point():
    """A grid point only has four edges; further links still get a path (#191)."""
    canvas = StudioCanvas(width=60, height=60)
    paths = [canvas.shortest_path(Point(20, 30), Point(40, 30)) for _ in range(8)]
    assert all(path is not None for path in paths)
    for path in paths:
        assert path.coords[0] == (20, 30)
        assert path.coords[-1] == (40, 30)
        assert all(
            abs(x1 - x0) + abs(y1 - y0) == 1
            for (x0, y0), (x1, y1) in itertools.pairwise(path.coords)
        )

    # The first four links have an alternative, so they never overlap.
    for a, b in itertools.combinations(paths[:4], 2):
        assert not _edges(a) & _edges(b)

    # The fifth only shares the edge leaving each exhausted anchor.
    used = set().union(*(_edges(path) for path in paths[:4]))
    shared = _edges(paths[4]) & used
    assert len(shared) == 2
    assert all((20, 30) in edge or (40, 30) in edge for edge in shared)


@pytest.mark.parametrize("reverse", [False, True])
def test_endpoint_enclosed_away_from_anchor(reverse):
    """A free anchor inside a pocket closed by other links is still reachable."""
    canvas = StudioCanvas(width=1000, height=1000)
    # Use up every edge leaving the 5x5 block of nodes centred on (500, 500).
    for i in range(498, 503):
        for inner, outer in (
            ((i, 502), (i, 503)),
            ((i, 498), (i, 497)),
            ((502, i), (503, i)),
            ((498, i), (497, i)),
        ):
            canvas.shortest_path(Point(inner), Point(outer))
    blocked = set(canvas._blocked_edges)
    assert len(blocked) == 20

    ends = (Point(500, 500), Point(520, 500))
    path = canvas.shortest_path(*(reversed(ends) if reverse else ends))
    assert path is not None
    assert len(_edges(path) & blocked) == 1


@pytest.mark.parametrize("reverse", [False, True])
def test_exhausted_anchor_does_not_search_whole_canvas(monkeypatch, reverse):
    """Failing over to an overlapping path stays local on a large canvas."""
    canvas = StudioCanvas(width=2000, height=1000)
    hub = Point(1000, 500)
    for x, y in ((1020, 500), (980, 500), (1000, 520), (1000, 480)):
        canvas.shortest_path(hub, Point(x, y))

    calls = 0
    neighbors = canvas._neighbors

    def counting(*args, **kwargs):
        nonlocal calls
        calls += 1
        return neighbors(*args, **kwargs)

    monkeypatch.setattr(canvas, "_neighbors", counting)
    ends = (hub, Point(1060, 530))
    assert canvas.shortest_path(*(reversed(ends) if reverse else ends)) is not None
    assert calls < 20_000


def test_points_off_the_grid_step():
    """Endpoints need not be multiples of the step, only aligned together."""
    canvas = StudioCanvas(width=60, height=60, step=1)
    paths = [canvas.shortest_path(Point(20.5, 30), Point(40.5, 30)) for _ in range(6)]
    assert all(path is not None for path in paths)


@pytest.mark.parametrize("goal", [(1060.5, 500), (1060, 500.5), (2010, 500)])
def test_unreachable_goal_returns_none_without_searching(monkeypatch, goal):
    """No grid path exists to a misaligned or out-of-canvas goal."""
    canvas = StudioCanvas(width=2000, height=1000)
    monkeypatch.setattr(canvas, "_neighbors", None)
    assert canvas.shortest_path(Point(1000, 500), Point(goal)) is None


def test_release_path_frees_edges_once():
    canvas = StudioCanvas(width=60, height=60)
    start, end = Point(20, 30), Point(40, 30)
    paths = [canvas.shortest_path(start, end) for _ in range(5)]
    shared = _edges(paths[4]) & set().union(*(_edges(p) for p in paths[:4]))
    assert shared

    # Edges shared with another link remain blocked until both are released.
    canvas.release_path(paths[4])
    canvas.release_path(paths[4])
    assert set(canvas._blocked_edges) == set().union(*(_edges(p) for p in paths[:4]))

    for path in paths[:4]:
        canvas.release_path(path)
    assert not canvas._blocked_edges
    assert canvas.shortest_path(start, end).length == 20


def test_release_path_ignores_paths_not_routed_on_canvas():
    canvas = StudioCanvas(width=60, height=60)
    start, end = Point(20, 30), Point(40, 30)
    stale = canvas.shortest_path(start, end)
    canvas.invalidate_grid()
    current = canvas.shortest_path(start, end)
    canvas.release_path(stale)
    canvas.release_path(None)
    assert set(canvas._blocked_edges) == _edges(current)


def _star(n):
    """Connect a hub to ``n`` components, all from the same hub anchor."""
    ctx = DeckContext()
    xml = "tests/input_files/Type951.xml"
    hub = TrnsysModel.from_xml(xml, ctx=ctx)
    hub.set_canvas_position((500, 500))
    others = []
    for i in range(n):
        other = TrnsysModel.from_xml(xml, ctx=ctx)
        other.set_canvas_position((600, 300 + 80 * i))
        hub.connect_to(
            other,
            mapping={0: 0},
            link_style_kwargs={"loc": ("center-right", "center-left")},
        )
        others.append(other)
    return ctx, hub, others


def test_components_sharing_an_anchor_all_get_a_path():
    """Connecting one model to more than four others routes every link (#191)."""
    _ctx, hub, others = _star(6)
    styles = hub.link_styles
    assert len(styles) == len(others)
    for style, other in zip(styles, others, strict=True):
        assert style.path is not None
        assert style.path.coords[0] == (520, 500)
        assert style.path.coords[-1] == (580, other.centroid.y)


def test_invalidate_connections_releases_edges():
    ctx, hub, others = _star(6)
    kept = [style.path for style in hub.link_styles[1:]]
    assert hub.link_styles[0].path is not None

    # Incoming links are released, and those of other components are kept.
    others[0].invalidate_connections()
    assert set(ctx.canvas._blocked_edges) == set().union(*map(_edges, kept))

    # Outgoing links are released.
    hub.invalidate_connections()
    assert not ctx.canvas._blocked_edges


def test_invalidate_connections_does_not_route_pending_links(monkeypatch):
    ctx, hub, _others = _star(1)
    monkeypatch.setattr(ctx.canvas, "shortest_path", None)
    hub.invalidate_connections()
    assert not hub.is_connected
