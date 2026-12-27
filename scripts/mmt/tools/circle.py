"""Fit selected vertex loops to a circle -- Blender's LoopTools > Circle.

Each connected chain of selected vertices is treated as one loop. The loop's
best-fit plane comes from Newell's method over the ordered ring, the centre is
the loop's centroid, and every vertex is moved onto a circle in that plane.

Closed rings and open chains both work; the tool handles several loops, and
several meshes, in one go.
"""

import math

import maya.api.OpenMaya as om

from mmt.core import meshutil, registry
from mmt.core.options import Option, FLOAT, BOOL
from mmt.core.tool import ComponentTool

TWO_PI = math.pi * 2.0


@registry.register
class Circle(ComponentTool):

    name = "circle"
    label = "Circle"
    category = "Components"
    icon = "polyCircularize.png"
    order = 20
    tooltip = ("Fit the selected vertex loop to a circle.\n"
               "Works on closed rings (hole borders, edge loops) and on open "
               "chains. Select several loops to do them all at once.")

    options = (
        Option("custom_radius", "Custom radius", False, BOOL,
               tooltip="Off: each loop keeps its own average radius, so it only "
                       "gets rounder, not bigger or smaller."),
        Option("radius", "Radius", 1.0, FLOAT, 0.0, 100.0, decimals=4,
               enabled_by=("custom_radius", True),
               tooltip="Radius in local units, applied to every selected loop."),
        Option("regular", "Regular", True, BOOL,
               tooltip="Space the vertices evenly around the circle. Off keeps "
                       "each vertex at its own angle, so only the distance from "
                       "the centre is corrected."),
        Option("flatten", "Flatten", True, BOOL,
               tooltip="Pull the loop into its best-fit plane. Off keeps each "
                       "vertex at its original height above that plane, so a "
                       "loop lying on a curved surface stays on it."),
        Option("influence", "Influence", 100.0, FLOAT, -100.0, 100.0, decimals=1,
               tooltip="Blend between the original shape (0) and the full circle "
                       "(100). Negative values push away from the circle."),
        Option("lock_x", "Lock X", False, BOOL,
               tooltip="Keep the original X of every vertex (object space)."),
        Option("lock_y", "Lock Y", False, BOOL,
               tooltip="Keep the original Y of every vertex (object space)."),
        Option("lock_z", "Lock Z", False, BOOL,
               tooltip="Keep the original Z of every vertex (object space)."),
    )

    # -- work --------------------------------------------------------------

    def begin(self, values):
        self._loops = 0
        self._skipped = 0

    def compute(self, selection, values):
        loops, leftovers = meshutil.vertex_loops(selection.dag, selection.verts,
                                                 selection.edges)
        self._skipped += len(leftovers)

        points = om.MFnMesh(selection.dag).getPoints(om.MSpace.kObject)
        ids, flat = [], []
        for ordered, closed in loops:
            if len(ordered) < 3:
                self._skipped += len(ordered)
                continue
            result = _circle_loop(ordered, closed, points, values, selection.dag)
            if result is None:
                self._skipped += len(ordered)
                continue
            ids.extend(ordered)
            flat.extend(result)
            self._loops += 1

        return (ids, flat) if ids else None

    def summary(self, moved, values, elapsed):
        text = "Circle: {0} loop{1}, {2} vertices".format(
            self._loops, "" if self._loops == 1 else "s", moved)
        if self._skipped:
            text += " ({0} vertices skipped -- not a simple loop)".format(self._skipped)
        return text

    def nothing_moved(self, values):
        if self._skipped:
            om.MGlobal.displayWarning(
                "[mmt] Circle: the selection is not a vertex loop. Select an edge "
                "loop, the border of a hole, or a chain of vertices -- a filled "
                "patch of faces has no single ring to fit.")
        else:
            om.MGlobal.displayWarning(
                "[mmt] Circle: need at least 3 vertices in a loop.")


def _circle_loop(ordered, closed, points, values, dag):
    """Return flat target positions for one loop, or None if it degenerates."""
    custom_radius = bool(values.get("custom_radius", False))
    radius_value = float(values.get("radius", 1.0))
    regular = bool(values.get("regular", True))
    flatten = bool(values.get("flatten", True))
    influence = float(values.get("influence", 100.0)) / 100.0
    locks = (bool(values.get("lock_x", False)),
             bool(values.get("lock_y", False)),
             bool(values.get("lock_z", False)))

    count = len(ordered)
    pts = [(points[v].x, points[v].y, points[v].z) for v in ordered]

    centre = (sum(p[0] for p in pts) / count,
              sum(p[1] for p in pts) / count,
              sum(p[2] for p in pts) / count)

    normal = _newell_normal(pts)
    if normal is None:
        normal = _average_vertex_normal(dag, ordered)
    if normal is None:
        return None

    # Anchor the in-plane basis on the vertex furthest from the centre: the
    # most numerically stable choice, and the result does not depend on it.
    basis_u = None
    best = 0.0
    for p in pts:
        planar = _reject(_sub(p, centre), normal)
        length = _length(planar)
        if length > best:
            best, basis_u = length, planar
    if basis_u is None or best < 1e-9:
        return None
    basis_u = _scale(basis_u, 1.0 / best)
    basis_v = _cross(normal, basis_u)

    angles, radii, heights = [], [], []
    for p in pts:
        offset = _sub(p, centre)
        along_u = _dot(offset, basis_u)
        along_v = _dot(offset, basis_v)
        angles.append(math.atan2(along_v, along_u))
        radii.append(math.sqrt(along_u * along_u + along_v * along_v))
        heights.append(_dot(offset, normal))

    radius = radius_value if custom_radius else sum(radii) / count
    targets = _target_angles(angles, count, closed) if regular else angles

    flat = []
    for i in range(count):
        angle = targets[i]
        height = 0.0 if flatten else heights[i]
        target = (centre[0] + radius * (math.cos(angle) * basis_u[0] + math.sin(angle) * basis_v[0])
                  + height * normal[0],
                  centre[1] + radius * (math.cos(angle) * basis_u[1] + math.sin(angle) * basis_v[1])
                  + height * normal[1],
                  centre[2] + radius * (math.cos(angle) * basis_u[2] + math.sin(angle) * basis_v[2])
                  + height * normal[2])
        original = pts[i]
        for axis in range(3):
            value = original[axis] + (target[axis] - original[axis]) * influence
            flat.append(original[axis] if locks[axis] else value)
    return flat


def _target_angles(angles, count, closed):
    """Evenly spaced angles, rotated to sit as close to the original as possible."""
    unwrapped = _unwrap(angles)

    if not closed:
        span = unwrapped[-1] - unwrapped[0]
        return [unwrapped[0] + span * i / float(count - 1) for i in range(count)]

    direction = 1.0 if unwrapped[-1] >= unwrapped[0] else -1.0
    step = TWO_PI / count * direction
    # Pick the rotation that moves the vertices least: the circular mean of
    # each vertex's angle minus the slot it is heading for.
    sin_sum = cos_sum = 0.0
    for i, angle in enumerate(angles):
        residual = angle - i * step
        sin_sum += math.sin(residual)
        cos_sum += math.cos(residual)
    offset = math.atan2(sin_sum, cos_sum) if (sin_sum or cos_sum) else angles[0]
    return [offset + i * step for i in range(count)]


def _unwrap(angles):
    """Remove the 2*pi jumps so the sequence reads as continuous travel."""
    out = [angles[0]]
    for angle in angles[1:]:
        step = angle - out[-1]
        while step > math.pi:
            step -= TWO_PI
        while step < -math.pi:
            step += TWO_PI
        out.append(out[-1] + step)
    return out


def _newell_normal(pts):
    """Best-fit plane normal of an ordered ring, or None if it is degenerate."""
    nx = ny = nz = 0.0
    count = len(pts)
    for i in range(count):
        ax, ay, az = pts[i]
        bx, by, bz = pts[(i + 1) % count]
        nx += (ay - by) * (az + bz)
        ny += (az - bz) * (ax + bx)
        nz += (ax - bx) * (ay + by)
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-12:
        return None
    return (nx / length, ny / length, nz / length)


def _average_vertex_normal(dag, verts):
    """Fallback plane normal for a straight or self-cancelling loop."""
    mesh_fn = om.MFnMesh(dag)
    nx = ny = nz = 0.0
    for vid in verts:
        normal = mesh_fn.getVertexNormal(vid, True, om.MSpace.kObject)
        nx += normal.x
        ny += normal.y
        nz += normal.z
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-12:
        return None
    return (nx / length, ny / length, nz / length)


# -- small vector helpers ---------------------------------------------------

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _length(a):
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _reject(vector, unit_normal):
    """The part of ``vector`` lying in the plane with this normal."""
    along = _dot(vector, unit_normal)
    return (vector[0] - along * unit_normal[0],
            vector[1] - along * unit_normal[1],
            vector[2] - along * unit_normal[2])
