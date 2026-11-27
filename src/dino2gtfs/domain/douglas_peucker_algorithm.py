"""Douglas-Peucker polyline simplification."""
import math
from collections.abc import Sequence

Point = tuple[float, float]


def _offset(point: Point, start: Point, end: Point) -> float:
    """Return the distance of a point from the segment between start and end."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    if length == 0:
        return math.dist(point, start)

    ratio = max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length))
    return math.dist(point, (start[0] + ratio * dx, start[1] + ratio * dy))


def douglas_peucker(points: Sequence[Point], tolerance: float) -> list[Point]:
    """Simplify a polyline of planar points; the first and last point are always kept.

    Points further than the tolerance from the simplified line are retained. The tolerance uses the units
    of the point coordinates.
    """
    if len(points) < 3:
        return list(points)

    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    pending = [(0, len(points) - 1)]
    while pending:
        first, last = pending.pop()
        farthest, index = 0.0, -1
        for candidate in range(first + 1, last):
            offset = _offset(points[candidate], points[first], points[last])
            if offset > farthest:
                farthest, index = offset, candidate

        if index >= 0 and farthest > tolerance:
            keep[index] = True
            pending.extend(((first, index), (index, last)))

    return [point for point, kept in zip(points, keep) if kept]
