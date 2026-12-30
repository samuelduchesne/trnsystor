"""StudioCanvas module."""

import heapq
import itertools
from collections import Counter, deque

from shapely.errors import GEOSException
from shapely.geometry import LineString, box

# Cost, in grid steps, of reusing an edge that another path already occupies.
# Only applies when no free path exists: a detour of up to this many steps is
# preferred over sharing one more edge.
_OVERLAP_PENALTY = 10


class StudioCanvas:
    """StudioCanvas class.

    Handles geometric positioning of Components on a grid.
    The grid is represented implicitly and expanded on-demand when
    searching for paths.  This avoids constructing a full NetworkX grid
    graph which can easily reach millions of nodes for large canvases.
    """

    def __init__(self, width=2000, height=1000, step=1):
        """Initialize object.

        Args:
            width (int): The width of the grid in points.
            height (int): The height of the grid in points.
            step (int): Resolution of the grid in points.
        """
        self.width = width
        self.height = height
        self.step = step
        # Keep track of edges that should not be crossed by subsequent
        # paths.  Edges are stored as sorted tuples of coordinate pairs, with
        # the number of paths using them since paths may overlap as a last
        # resort.
        self._blocked_edges = Counter()
        # Paths that block edges, by id (geometries compare by value).
        self._routed_paths = {}

    @property
    def bbox(self):
        """Return a bounding box rectangle for the canvas."""
        return box(0, 0, self.width, self.height)

    def invalidate_grid(self):
        """Reset cached path information."""
        self._blocked_edges.clear()
        self._routed_paths.clear()

    def release_path(self, path):
        """Free the edges blocked by ``path`` for subsequent searches.

        Edges shared with other paths stay blocked until those paths are
        released too. Paths that do not block edges on this canvas are ignored.

        Args:
            path (LineString): A path returned by :meth:`shortest_path`.
        """
        if self._routed_paths.pop(id(path), None) is None:
            return
        for edge in self._path_edges(path.coords):
            self._blocked_edges[edge] -= 1
            if not self._blocked_edges[edge]:
                del self._blocked_edges[edge]

    @staticmethod
    def _path_edges(coords):
        """Yield the edges of a path in the form used by the blocked edges."""
        for edge in itertools.pairwise(coords):
            yield tuple(sorted(edge))

    def resize_canvas(self, width, height):
        """Change the canvas size.

        TODO: Handle grid when canvas size is changed (e.g used paths)

        Args:
            width (int): new width.
            height (int): new height.
        """
        self.width = width
        self.height = height
        self.invalidate_grid()

    def _neighbors(self, node, blocked=False):
        """Yield neighbouring nodes joined by free (or by blocked) edges."""
        x, y = node
        step = self.step
        candidates = [
            (x + step, y),
            (x - step, y),
            (x, y + step),
            (x, y - step),
        ]
        for nx_, ny in candidates:
            if 0 <= nx_ <= self.width and 0 <= ny <= self.height:
                edge = tuple(sorted((node, (nx_, ny))))
                if (edge in self._blocked_edges) is blocked:
                    yield (nx_, ny)

    def _is_reachable(self, start, goal):
        """Return True if stepping from ``start`` lands on ``goal``.

        Ignores blocked edges. Avoids searching the whole canvas for a goal that
        is outside of it or not aligned with ``start`` on the grid.
        """
        if start == goal:
            return True
        if not (0 <= goal[0] <= self.width and 0 <= goal[1] <= self.height):
            return False
        for a, b in zip(start, goal, strict=True):
            step = self.step if b > a else -self.step
            for _ in range(round(abs(b - a) / self.step)):
                a += step
            if a != b:
                return False
        return True

    def _search_free(self, start, goal):
        """Return the shortest path using free edges only, or None.

        Breadth-first search from ``start``. A second search heads from ``goal``
        towards ``start`` at the same pace until both meet, so that when either
        end is enclosed by blocked edges the search stops after exhausting the
        smaller side rather than the whole canvas.
        """
        queue = deque([start])
        came_from: dict[tuple[float, float], tuple[float, float] | None] = {start: None}
        goal_queue = [(self._distance(goal, start), goal)]
        goal_side = {goal}
        connected = False
        while queue:
            current = queue.popleft()
            if current == goal:
                return self._trace(came_from, goal)
            for nbr in self._neighbors(current):
                if nbr not in came_from:
                    queue.append(nbr)
                    came_from[nbr] = current

            if connected:
                continue
            if not goal_queue:
                return None
            _, current = heapq.heappop(goal_queue)
            if current in came_from:
                connected = True
                continue
            for nbr in self._neighbors(current):
                if nbr not in goal_side:
                    heapq.heappush(goal_queue, (self._distance(nbr, start), nbr))
                    goal_side.add(nbr)
        return None

    def _search_overlapping(self, start, goal):
        """Return the cheapest path when blocked edges may be reused, or None.

        A* search where a free edge costs 1 and a blocked edge costs
        ``1 + _OVERLAP_PENALTY``. The finite penalty keeps the search local: its
        extent depends on the distance and overlaps, not on the canvas size.
        """

        # Anticipating the overlap needed to enter an exhausted goal avoids
        # exploring every path that does not account for it.
        goal_is_free = any(True for _ in self._neighbors(goal))
        entry_cost = 0 if goal_is_free else _OVERLAP_PENALTY

        def remaining(node):
            """Return a lower bound of the cost from ``node`` to ``goal``."""
            if node == goal:
                return 0
            return self._distance(node, goal) / self.step + entry_cost

        cost = {start: 0}
        came_from: dict[tuple[float, float], tuple[float, float] | None] = {start: None}
        # On equal estimates, expand the node closest to the goal first.
        first = remaining(start)
        queue = [(first, first, start)]
        done = set()
        while queue:
            _, _, current = heapq.heappop(queue)
            if current == goal:
                return self._trace(came_from, goal)
            if current in done:
                continue
            done.add(current)
            for blocked, edge_cost in ((False, 1), (True, 1 + _OVERLAP_PENALTY)):
                new_cost = cost[current] + edge_cost
                for nbr in self._neighbors(current, blocked):
                    if nbr not in cost or new_cost < cost[nbr]:
                        cost[nbr] = new_cost
                        came_from[nbr] = current
                        left = remaining(nbr)
                        heapq.heappush(queue, (new_cost + left, left, nbr))
        return None

    @staticmethod
    def _distance(a, b):
        """Return the Manhattan distance between two nodes."""
        return abs(a[0] - b[0]) + abs(a[1] - b[1])

    @staticmethod
    def _trace(came_from, goal):
        """Return the nodes from the start of the search to ``goal``."""
        path = []
        cur = goal
        while cur is not None:
            path.append(cur)
            cur = came_from[cur]
        path.reverse()
        return path

    def shortest_path(self, u, v, donotcross=True):
        """Return shortest path between ``u`` and ``v``.

        The search is performed on-demand without constructing a full grid
        graph.  Only nodes that are explored during the breadth-first
        search are instantiated.

        Edges used by previous paths are avoided as long as a free path exists.
        Otherwise, for example when four links already leave the same anchor
        point, the path reuses as few of them as is practical.

        Args:
            u (Point): The *from* Point geometry.
            v (Point): The *to* Point geometry.
            donotcross (bool): If true, this path will not be crossed by
                other paths (edges are blocked for subsequent searches).

        Returns:
            LineString: The path from ``u`` to ``v`` along the studio
            graph or ``None`` if the points are not aligned with each other on
            the grid or lie outside the canvas.
        """
        start = (u.x, u.y)
        goal = (v.x, v.y)

        if not self._is_reachable(start, goal):
            return None

        path = self._search_free(start, goal) or self._search_overlapping(start, goal)
        if path is None:
            return None

        try:
            line = LineString(path)
        except (ValueError, GEOSException):
            return path

        if donotcross:
            self._blocked_edges.update(self._path_edges(path))
            self._routed_paths[id(line)] = line
        return line
