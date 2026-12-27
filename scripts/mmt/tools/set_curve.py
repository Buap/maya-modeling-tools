"""Smooth a selected edge chain onto the curve its own neighbours describe --
the Set Curve operator from Blender's Edge Flow addon.

This is deliberately a *local* operation. Each vertex is pulled toward the
curve through its four nearest neighbours along the chain, with the vertex
itself left out of that fit -- which is what lets it be corrected. The path
the chain takes is kept; only the wobble along it goes.

Set Edge Flow (:mod:`mmt.tools.set_flow`) is the same idea read across the
chain instead of along it.

Vertices at the ends of the selection borrow their missing neighbours from the
edge loop continuing past them, so a partial selection blends into the
surrounding geometry instead of stopping in a corner.

Two properties matter and are checked by the tests:

* A chain that is already smooth is a fixed point.  The fit
  (:mod:`mmt.core.curvefit`) is built from circles through the neighbours, so
  a circular arc reproduces exactly and a clean loop comes back unchanged
  rather than being flattened or replaced -- however many passes are run.
* Repeating the pass converges.  Interpolating through neighbours amplifies a
  vertex-to-vertex zigzag on its own, so each pass only takes a damped step
  toward the fit; see :data:`_RELAXATION`.
"""

import maya.api.OpenMaya as om

from mmt.core import curvefit, meshutil, registry
from mmt.core.options import Option, FLOAT, INT, BOOL, ENUM
from mmt.core.tool import ComponentTool

KEEP_SPACING, EVEN_SPACING = 0, 1

#: Fraction of the way to the fitted curve that one pass travels.
#:
#: The fit reproduces smooth chains but, being interpolatory, multiplies an
#: alternating zigzag by -5/3.  Stepping only part of the way turns that into
#: ``1 - 8/3 * step``: at 0.35 the zigzag is cut to 7% of itself per pass while
#: everything gentler is barely touched, which is as close to critically damped
#: as makes no difference.
_RELAXATION = 0.35

#: How close to a neighbour a vertex is allowed to be parameterised, so that a
#: badly displaced vertex cannot ask for a point outside the fitted span.
_PARAM_MARGIN = 0.05


@registry.register
class SetCurve(ComponentTool):

    name = "set_curve"
    label = "Set Curve"
    category = "Components"
    icon = "curveEP.png"
    order = 30
    tooltip = ("Smooth a selected edge chain onto the curve its neighbours "
               "describe.\nThe line keeps the path you gave it and loses the "
               "wobble; it is not replaced by a new curve.\nWorks on open "
               "chains and closed loops, and reads the loop continuing past "
               "the selection as context.")

    options = (
        Option("iterations", "Iterations", 3, INT, 1, 50,
               tooltip="How many passes to run. Each pass takes a damped step "
                       "toward the curve, so more passes means smoother; a "
                       "chain that is already clean stays put however many you "
                       "ask for."),
        Option("tension", "Tension", 100.0, FLOAT, 0.0, 100.0, decimals=1,
               tooltip="How much of the neighbours' curvature to carry through "
                       "each vertex.\n100% follows the cubic through them, "
                       "which reproduces a circular arc -- curved chains keep "
                       "their curve.\nLower values bleed toward plain "
                       "relaxation; 0% pulls each vertex onto the straight line "
                       "between its two neighbours, which cuts corners and "
                       "flattens the chain out."),
        Option("spacing", "Spacing", KEEP_SPACING, ENUM,
               items=["Keep original", "Even"],
               tooltip="Keep original: a vertex stays where it sits between its "
                       "neighbours, so the density you modelled survives.\n"
                       "Even: centre each vertex between its neighbours, which "
                       "evens the spacing out as it smooths."),
        Option("pin_ends", "Pin selection ends", False, BOOL,
               tooltip="Hold the two end vertices of an open selection still. "
                       "Off, they are smoothed too using the loop continuing "
                       "past the selection, which is what keeps the join with "
                       "the untouched geometry clean.\nEnds on a mesh border "
                       "have nothing to continue into and are always held."),
        Option("influence", "Influence", 100.0, FLOAT, -100.0, 100.0, decimals=1,
               tooltip="Blend between the original chain (0) and the smoothed "
                       "result (100). Negative values exaggerate the wobble."),
    )

    # -- work --------------------------------------------------------------

    def begin(self, values):
        self._chains = 0
        self._skipped = 0

    def compute(self, selection, values):
        loops, leftovers = meshutil.vertex_loops(selection.dag, selection.verts,
                                                 selection.edges)
        self._skipped += len(leftovers)

        points = om.MFnMesh(selection.dag).getPoints(om.MSpace.kObject)
        selected = set(selection.verts)
        ids, flat = [], []
        for ordered, closed in loops:
            if len(ordered) < 3:
                self._skipped += len(ordered)
                continue
            result = _curve_chain(selection.dag, ordered, closed, points,
                                  selected, values)
            if result is None:
                self._skipped += len(ordered)
                continue
            chain_ids, chain_flat = result
            ids.extend(chain_ids)
            flat.extend(chain_flat)
            self._chains += 1

        return (ids, flat) if ids else None

    def summary(self, moved, values, elapsed):
        text = "Set Curve: {0} chain{1}, {2} vertices".format(
            self._chains, "" if self._chains == 1 else "s", moved)
        if self._skipped:
            text += " ({0} vertices skipped -- not an edge chain)".format(self._skipped)
        return text

    def nothing_moved(self, values):
        if self._skipped:
            om.MGlobal.displayWarning(
                "[mmt] Set Curve: the selection is not an edge chain. Select a "
                "run of connected vertices or edges -- a filled patch of faces "
                "has no single chain to follow.")
        else:
            om.MGlobal.displayWarning(
                "[mmt] Set Curve: need at least 3 connected vertices.")


def _curve_chain(dag, ordered, closed, points, selected, values):
    """Return ``(vertex_ids, flat_positions)`` for one chain, or None."""
    iterations = max(1, int(values.get("iterations", 3)))
    tension = float(values.get("tension", 100.0)) / 100.0
    even = int(values.get("spacing", KEEP_SPACING)) == EVEN_SPACING
    pin_ends = bool(values.get("pin_ends", False))
    influence = float(values.get("influence", 100.0)) / 100.0

    count = len(ordered)
    current = [(points[v].x, points[v].y, points[v].z) for v in ordered]
    original = list(current)

    # Two vertices of context past each end, from the edge loop continuing
    # outside the selection.  They never move.
    if closed:
        before = after = []
    else:
        before = _context(dag, points, ordered[0], ordered[1], selected)
        after = _context(dag, points, ordered[-1], ordered[-2], selected)

    def sample(index, positions):
        if closed:
            return positions[index % count]
        if 0 <= index < count:
            return positions[index]
        if index < 0:
            step = -index - 1
            return before[step] if step < len(before) else None
        step = index - count
        return after[step] if step < len(after) else None

    candidates = list(range(count))
    if not closed and pin_ends:
        candidates = candidates[1:-1]

    # Where each vertex sits between its neighbours, measured once on the
    # chain as it came in.  Recomputing this every pass lets a vertex creep
    # along the chain as its neighbours move, which over many iterations
    # redistributes the whole run -- the opposite of keeping the spacing.
    fractions = {}
    for i in candidates:
        a1 = sample(i - 1, original)
        b1 = sample(i + 1, original)
        if a1 is None or b1 is None:
            continue
        fractions[i] = max(_PARAM_MARGIN, min(1.0 - _PARAM_MARGIN,
                                              curvefit.position_between(original[i], a1, b1)))

    moved = set()
    for _pass in range(iterations):
        updated = list(current)
        for i in candidates:
            a1 = sample(i - 1, current)
            b1 = sample(i + 1, current)
            if a1 is None or b1 is None:
                continue        # nothing to span: an end on a border, held still

            fraction = 0.5 if even else fractions[i]

            # Nodes sit at their index offsets from the vertex; the vertex
            # itself is deliberately absent, so the fit can correct it.
            straight = curvefit.lerp(a1, b1, fraction)
            curved = curvefit.point_between(sample(i - 2, current), a1, b1,
                                            sample(i + 2, current), fraction, straight)
            target = curvefit.lerp(straight, curved, tension)
            updated[i] = curvefit.lerp(current[i], target, _RELAXATION)
            moved.add(i)
        current = updated

    if not moved:
        return None

    ids, flat = [], []
    for i in sorted(moved):
        ids.append(ordered[i])
        flat.extend(original[i][axis] + (current[i][axis] - original[i][axis]) * influence
                    for axis in range(3))
    return ids, flat


def _context(dag, points, end_vertex, inward_neighbour, selected):
    """The next two vertices of the edge loop past ``end_vertex``, if any."""
    out = []
    previous, vertex = inward_neighbour, end_vertex
    for _step in range(2):
        nxt = meshutil.edge_loop_continuation(dag, vertex, previous, exclude=selected)
        if nxt is None:
            break
        point = points[nxt]
        out.append((point.x, point.y, point.z))
        previous, vertex = vertex, nxt
    return out
