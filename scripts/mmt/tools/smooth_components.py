"""Smooth selected components -- a position blur in the spirit of Houdini's
Attribute Blur on ``P``.

The tool moves each selected vertex toward the weighted average of its
edge-connected neighbours.  Unlike ``polySmooth`` it never adds geometry: the
topology is untouched, only positions change.

Volume preservation uses Taubin's lambda/mu scheme: every smoothing pass is
followed by a slightly stronger inflating pass with a negative factor, which
cancels the shrinkage a plain Laplacian smooth produces while still removing
high-frequency noise.
"""

import math

import maya.api.OpenMaya as om

from mmt.core import meshutil, registry
from mmt.core.options import Option, FLOAT, INT, BOOL, ENUM
from mmt.core.tool import ComponentTool

UNIFORM, INVERSE_DISTANCE, COTANGENT = 0, 1, 2
FREE, TANGENT_PLANE, ORIGINAL_SURFACE = 0, 1, 2


@registry.register
class SmoothComponents(ComponentTool):

    name = "smooth_components"
    label = "Smooth"
    category = "Components"
    icon = "polyAverageVertex.png"
    order = 10
    supports_preview = True
    tooltip = ("Relax the selected vertices toward their neighbours without "
               "changing topology.\nWorks on vertex, edge and face selections; "
               "respects soft selection.")

    options = (
        Option("iterations", "Iterations", 10, INT, 1, 200,
               tooltip="How many blur passes to run. More passes spread the "
                       "smoothing over a wider area."),
        Option("strength", "Strength", 0.5, FLOAT, 0.0, 1.0,
               tooltip="How far each pass moves a vertex toward the neighbour "
                       "average. 1.0 lands exactly on the average."),
        Option("weighting", "Weighting", UNIFORM, ENUM,
               items=["Uniform", "Inverse distance", "Cotangent"],
               tooltip="Uniform: every neighbour counts the same. Evens out "
                       "edge lengths as it smooths -- the one you want for "
                       "relaxing retopology.\n"
                       "Inverse distance: close neighbours pull harder. A "
                       "gentler version of the same idea.\n"
                       "Cotangent: angle-aware (discrete Laplace-Beltrami). "
                       "Best shape fidelity on irregular meshes, but by "
                       "construction it ignores vertex spacing, so it will not "
                       "even out edge flow."),
        Option("preserve_volume", "Preserve volume", True, BOOL,
               tooltip="Taubin lambda/mu smoothing: alternates a shrinking and "
                       "an inflating pass so the form does not deflate.\n"
                       "Frequencies below the pass band gain a fraction of a "
                       "percent per iteration, so several hundred iterations "
                       "will slowly puff the shape up. At normal counts the "
                       "drift is negligible (~0.2% at 10 iterations)."),
        Option("pass_band", "Pass band", 0.1, FLOAT, 0.01, 0.5, decimals=3,
               enabled_by=("preserve_volume", True),
               tooltip="Taubin pass-band frequency. Lower values preserve the "
                       "silhouette more strictly but smooth more slowly."),
        Option("constrain", "Constrain", FREE, ENUM,
               items=["Free", "Tangent plane", "Original surface"],
               tooltip="Free: vertices move anywhere.\n"
                       "Tangent plane: strips the normal component, so edge "
                       "flow relaxes but the surface keeps its shape.\n"
                       "Original surface: re-projects onto the pre-smooth mesh "
                       "each iteration -- the retopology relax."),
        Option("pin_border", "Pin mesh border", True, BOOL,
               tooltip="Do not move vertices on an open boundary of the mesh."),
        Option("pin_selection_border", "Pin selection border", True, BOOL,
               tooltip="Do not move selected vertices that have unselected "
                       "neighbours, so the patch keeps its outline."),
        Option("use_soft_selection", "Use soft selection", True, BOOL,
               tooltip="Scale the per-vertex strength by Maya's soft selection "
                       "falloff."),
    )

    # -- work --------------------------------------------------------------

    def compute(self, selection, values):
        return _smooth_mesh(selection, values)

    def summary(self, moved, values, elapsed):
        return "Smooth: {0} vertices, {1} iterations, {2:.2f}s".format(
            moved, values.get("iterations"), elapsed)

    def nothing_moved(self, values):
        om.MGlobal.displayWarning(
            "[mmt] Smooth: nothing to move -- every selected vertex is pinned. "
            "Turn off 'Pin selection border' or grow the selection.")


def _smooth_mesh(sel, values):
    """Compute new positions for one mesh.

    Returns ``(vertex_ids, flat_positions)`` or ``None`` when nothing moves.
    """
    iterations = int(values.get("iterations", 10))
    strength = float(values.get("strength", 0.5))
    weighting = int(values.get("weighting", UNIFORM))
    preserve_volume = bool(values.get("preserve_volume", True))
    pass_band = float(values.get("pass_band", 0.1))
    constrain = int(values.get("constrain", FREE))
    pin_border = bool(values.get("pin_border", True))
    pin_selection_border = bool(values.get("pin_selection_border", True))
    use_soft = bool(values.get("use_soft_selection", True))

    if strength <= 0.0 or iterations < 1:
        return None

    dag = sel.dag
    selected = set(sel.verts)
    neighbours, mesh_border = meshutil.connected_vertices(dag, sel.verts)

    movable = []
    for vid in sel.verts:
        ring = neighbours[vid]
        if not ring:
            continue
        if pin_border and vid in mesh_border:
            continue
        if pin_selection_border and any(n not in selected for n in ring):
            continue
        movable.append(vid)
    if not movable:
        return None

    # -- gather the vertices we need positions for
    needed = set(movable)
    for vid in movable:
        needed.update(neighbours[vid])

    triangles = None
    if weighting == COTANGENT or constrain == TANGENT_PLANE:
        triangles, tri_verts = meshutil.local_triangles(dag, movable)
        needed.update(tri_verts)

    ids_all = sorted(needed)
    local = dict((vid, i) for i, vid in enumerate(ids_all))

    points = om.MFnMesh(dag).getPoints(om.MSpace.kObject)
    P = []
    for vid in ids_all:
        p = points[vid]
        P.append(p.x)
        P.append(p.y)
        P.append(p.z)

    tri_local = None
    if triangles:
        tri_local = [(local[a], local[b], local[c]) for a, b, c in triangles]

    # -- neighbour weights (computed once, from the undeformed positions)
    cot = _cotangent_weights(tri_local, P) if weighting == COTANGENT else None
    nbr_idx, nbr_w = [], []
    for vid in movable:
        ring = neighbours[vid]
        idx = [local[n] for n in ring]
        i3 = local[vid] * 3
        if weighting == UNIFORM:
            w = [1.0] * len(idx)
        elif weighting == INVERSE_DISTANCE:
            w = []
            for j in idx:
                j3 = j * 3
                d = math.sqrt((P[j3] - P[i3]) ** 2 +
                              (P[j3 + 1] - P[i3 + 1]) ** 2 +
                              (P[j3 + 2] - P[i3 + 2]) ** 2)
                w.append(1.0 / d if d > 1e-9 else 0.0)
        else:
            i = local[vid]
            w = [max(cot.get((i, j) if i < j else (j, i), 0.0), 0.0) for j in idx]
        total = sum(w)
        if total <= 1e-12:
            w = [1.0 / len(idx)] * len(idx)
        else:
            w = [x / total for x in w]
        nbr_idx.append(idx)
        nbr_w.append(w)

    # -- per-vertex strength multiplier from soft selection
    if use_soft and sel.weights is not None:
        vertex_scale = [max(0.0, min(1.0, sel.weights.get(vid, 1.0))) for vid in movable]
    else:
        vertex_scale = [1.0] * len(movable)

    # -- Taubin factors
    lam = strength
    if preserve_volume:
        denominator = pass_band - 1.0 / lam
        mu = 1.0 / denominator if abs(denominator) > 1e-9 else -lam
        factors = (lam, mu)
    else:
        factors = (lam,)

    intersector = meshutil.make_intersector(dag) if constrain == ORIGINAL_SURFACE else None
    mv = [local[vid] for vid in movable]
    count = len(mv)

    for _ in range(iterations):
        normals = None
        if constrain == TANGENT_PLANE and tri_local:
            normals = _vertex_normals(tri_local, P, mv)

        for factor in factors:
            dx = [0.0] * count
            dy = [0.0] * count
            dz = [0.0] * count
            for t in range(count):
                i3 = mv[t] * 3
                idx = nbr_idx[t]
                w = nbr_w[t]
                ax = ay = az = 0.0
                for q in range(len(idx)):
                    j3 = idx[q] * 3
                    wq = w[q]
                    ax += wq * P[j3]
                    ay += wq * P[j3 + 1]
                    az += wq * P[j3 + 2]
                dx[t] = ax - P[i3]
                dy[t] = ay - P[i3 + 1]
                dz[t] = az - P[i3 + 2]

            if normals is not None:
                for t in range(count):
                    nx, ny, nz = normals[t]
                    along = dx[t] * nx + dy[t] * ny + dz[t] * nz
                    dx[t] -= along * nx
                    dy[t] -= along * ny
                    dz[t] -= along * nz

            for t in range(count):
                i3 = mv[t] * 3
                scale = factor * vertex_scale[t]
                P[i3] += scale * dx[t]
                P[i3 + 1] += scale * dy[t]
                P[i3 + 2] += scale * dz[t]

        if intersector is not None:
            for t in range(count):
                i3 = mv[t] * 3
                cx, cy, cz = intersector.closest(P[i3], P[i3 + 1], P[i3 + 2])
                P[i3] = cx
                P[i3 + 1] = cy
                P[i3 + 2] = cz

    flat = []
    for index in mv:
        i3 = index * 3
        flat.append(P[i3])
        flat.append(P[i3 + 1])
        flat.append(P[i3 + 2])
    return movable, flat


def _cotangent_weights(tri_local, P):
    """Cotangent edge weights, keyed by an ordered pair of local indices."""
    weights = {}
    if not tri_local:
        return weights
    for a, b, c in tri_local:
        for i, j, k in ((a, b, c), (b, c, a), (c, a, b)):
            i3, j3, k3 = i * 3, j * 3, k * 3
            ux = P[i3] - P[k3]
            uy = P[i3 + 1] - P[k3 + 1]
            uz = P[i3 + 2] - P[k3 + 2]
            vx = P[j3] - P[k3]
            vy = P[j3 + 1] - P[k3 + 1]
            vz = P[j3 + 2] - P[k3 + 2]
            cx = uy * vz - uz * vy
            cy = uz * vx - ux * vz
            cz = ux * vy - uy * vx
            area = math.sqrt(cx * cx + cy * cy + cz * cz)
            if area < 1e-12:
                continue
            cotangent = (ux * vx + uy * vy + uz * vz) / area
            key = (i, j) if i < j else (j, i)
            weights[key] = weights.get(key, 0.0) + 0.5 * cotangent
    return weights


def _vertex_normals(tri_local, P, targets):
    """Area-weighted vertex normals for ``targets`` (local indices)."""
    accumulator = dict((t, [0.0, 0.0, 0.0]) for t in targets)
    for a, b, c in tri_local:
        a3, b3, c3 = a * 3, b * 3, c * 3
        ux = P[b3] - P[a3]
        uy = P[b3 + 1] - P[a3 + 1]
        uz = P[b3 + 2] - P[a3 + 2]
        vx = P[c3] - P[a3]
        vy = P[c3 + 1] - P[a3 + 1]
        vz = P[c3 + 2] - P[a3 + 2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        for index in (a, b, c):
            slot = accumulator.get(index)
            if slot is not None:
                slot[0] += nx
                slot[1] += ny
                slot[2] += nz
    out = []
    for t in targets:
        nx, ny, nz = accumulator[t]
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        out.append((nx / length, ny / length, nz / length) if length > 1e-12
                   else (0.0, 0.0, 0.0))
    return out
