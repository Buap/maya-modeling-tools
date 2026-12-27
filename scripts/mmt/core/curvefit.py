"""Placing a vertex on the curve its neighbours describe.

Shared by the tools that correct a vertex from the geometry around it: Set
Curve reads the neighbours *along* a selected chain, Set Edge Flow reads them
*across* it.  Both then ask the same question -- given the two vertices either
side and the two beyond those, where should the one in the middle sit?

The answer is built from circles rather than from a polynomial, and that
choice matters.  Interpolating a cubic through the four neighbours is cheaper
and reproduces a circular arc to within 0.08% in a single pass, but its fixed
point is a cubic in the vertex index: run enough passes and the run of
vertices slides toward one global cubic, quietly replacing the shape instead
of cleaning it.  Every circular arc is an exact fixed point of the circle fit,
so repeated passes converge on the shape that is there.
"""

import math


def point_between(a2, a1, b1, b2, fraction, fallback):
    """Where the curve through the neighbours passes, between ``a1`` and ``b1``.

    Two circles are fitted -- one through ``a2, a1, b1`` and one through
    ``a1, b1, b2`` -- and the point at ``fraction`` along each is averaged.
    ``a2`` and ``b2`` may be None at the end of a run; with neither, there is
    no curvature to read and ``fallback`` is returned.
    """
    picks = []
    for outer, first, second in ((a2, a1, b1), (a1, b1, b2)):
        if outer is None or second is None:
            continue
        centre = circumcentre(outer, first, second)
        if centre is None:
            continue
        point = arc_point(centre, a1, b1, fraction)
        if point is not None:
            picks.append(point)
    if not picks:
        return fallback
    count = float(len(picks))
    return (sum(p[0] for p in picks) / count,
            sum(p[1] for p in picks) / count,
            sum(p[2] for p in picks) / count)


def circumcentre(p, q, r):
    """Centre of the circle through three points, or None if they are straight."""
    a = (q[0] - r[0], q[1] - r[1], q[2] - r[2])
    b = (p[0] - r[0], p[1] - r[1], p[2] - r[2])
    normal = cross(a, b)
    area = dot(normal, normal)
    if area < 1e-16 or area < dot(a, a) * dot(b, b) * 1e-12:
        return None                     # collinear: no circle worth having
    left = (dot(a, a) * b[0] - dot(b, b) * a[0],
            dot(a, a) * b[1] - dot(b, b) * a[1],
            dot(a, a) * b[2] - dot(b, b) * a[2])
    offset = cross(left, normal)
    return (r[0] + offset[0] / (2.0 * area),
            r[1] + offset[1] / (2.0 * area),
            r[2] + offset[2] / (2.0 * area))


def arc_point(centre, a1, b1, fraction):
    """Point at ``fraction`` of the way round the short arc from a1 to b1."""
    ra = (a1[0] - centre[0], a1[1] - centre[1], a1[2] - centre[2])
    rb = (b1[0] - centre[0], b1[1] - centre[1], b1[2] - centre[2])
    length_a, length_b = length(ra), length(rb)
    if length_a < 1e-12 or length_b < 1e-12:
        return None
    normal = cross(ra, rb)
    if length(normal) < 1e-12:
        return None
    normal = scale(normal, 1.0 / length(normal))
    u = scale(ra, 1.0 / length_a)
    v = cross(normal, u)
    sweep = math.atan2(dot(rb, v), dot(rb, u)) * fraction
    radius = (length_a + length_b) * 0.5
    return (centre[0] + radius * (math.cos(sweep) * u[0] + math.sin(sweep) * v[0]),
            centre[1] + radius * (math.cos(sweep) * u[1] + math.sin(sweep) * v[1]),
            centre[2] + radius * (math.cos(sweep) * u[2] + math.sin(sweep) * v[2]))


def position_between(point, a1, b1):
    """Where ``point`` sits between two others, as a 0..1 fraction."""
    to_a = distance(point, a1)
    to_b = distance(point, b1)
    total = to_a + to_b
    return 0.5 if total < 1e-12 else to_a / total


def corner_angle(a1, point, b1):
    """Angle in degrees at ``point``; 180 is a straight run, 0 a fold shut."""
    first = (a1[0] - point[0], a1[1] - point[1], a1[2] - point[2])
    second = (b1[0] - point[0], b1[1] - point[1], b1[2] - point[2])
    length_first, length_second = length(first), length(second)
    if length_first < 1e-12 or length_second < 1e-12:
        return 180.0
    cosine = dot(first, second) / (length_first * length_second)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


# -- small vector helpers ---------------------------------------------------

def lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def length(a):
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def scale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def distance(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)
