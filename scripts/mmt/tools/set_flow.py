"""Pull selected edge loops into the flow of the surrounding surface -- the
Set Edge Flow operator from Blender's Edge Flow addon.

Set Curve reads the neighbours *along* the selected chain and takes the wobble
out of the line.  This reads them *across* it: at each selected vertex the
edge loop that crosses the selection is followed one step out on either side,
and one step further again, and the vertex is placed on the curve those four
describe.  The selected loops are left following the curvature of the geometry
they sit in.

That difference is what makes the two tools complementary.  A loop displaced
bodily off a curved surface is still perfectly smooth *along* itself, so Set
Curve leaves it exactly where it is; Set Edge Flow puts it back on the
surface.

Several loops side by side work as one job: they are solved together, so a
loop whose neighbour is also selected sees where that neighbour is going.
This relies on the loops being picked in **edge** mode -- the rungs running
between neighbouring loops join their vertices but are not themselves
selected, and that is what tells the loops apart.

The fit itself is shared with Set Curve, in :mod:`mmt.core.curvefit`.
"""

import maya.api.OpenMaya as om

from mmt.core import curvefit, meshutil, registry
from mmt.core.options import Option, FLOAT, INT
from mmt.core.tool import ComponentTool

#: How close to a flanking loop a vertex may be parameterised.
_PARAM_MARGIN = 0.02

#: Step size for a vertex whose flanking loop is also selected.
#:
#: When both flanks are fixed geometry the answer does not depend on anything
#: that is moving, so the vertex goes straight there and repeating the pass is
#: free.  When a flank is moving too, the passes become an interpolatory
#: iteration across the band, and interpolating through neighbours multiplies
#: an alternating zigzag by about 5/3 each time -- taken at full stride a band
#: shakes itself apart rather than settling.  Stepping ~a third of the way
#: turns that amplification into strong damping.
_COUPLED_STEP = 0.35


@registry.register
class SetFlow(ComponentTool):

    name = "set_flow"
    label = "Set Flow"
    category = "Components"
    icon = "polyEditEdgeFlow.png"
    order = 40
    tooltip = ("Pull the selected edge loops into the flow of the surrounding "
               "surface.\nEach vertex is placed on the curve running across the "
               "selection, read from the loops either side, so the loops follow "
               "the curvature they sit in.\nSeveral loops side by side are "
               "solved together -- pick them in edge mode so the tool can tell "
               "them apart.\nEven spacing also equalises the gaps between the "
               "loops, which is what straightens a loop left crooked by uneven "
               "spacing.\nUse Set Curve instead to take the wobble out along a "
               "loop.")

    options = (
        Option("iterations", "Iterations", 5, INT, 1, 60,
               tooltip="A single loop is placed exactly in one pass, and "
                       "repeating costs nothing because the curve it lands on "
                       "is fixed by geometry that is not moving.\nWith several "
                       "loops side by side each one's answer depends on its "
                       "neighbours, so the passes let them settle together. "
                       "Evening out the gaps across a band spreads gradually "
                       "from the loops either end of it, so that is where more "
                       "passes pay off."),
        Option("tension", "Tension", 100.0, FLOAT, 0.0, 100.0, decimals=1,
               tooltip="How much of the crossing curvature to follow.\n100% "
                       "puts the vertex on the curve through the neighbouring "
                       "loops, so a rounded surface stays rounded.\n0% puts it "
                       "on the straight line between them, which flattens the "
                       "surface across the loop."),
        Option("even_spacing", "Even spacing", 0.0, FLOAT, 0.0, 100.0, decimals=1,
               tooltip="Even out the gaps between the loops, measured along the "
                       "crossing curve.\n"
                       "0% leaves every vertex at its own distance from its "
                       "neighbours. That keeps the spacing you modelled -- and "
                       "keeps any unevenness in it, which is what leaves a loop "
                       "looking crooked even once it follows the surface.\n"
                       "100% puts every vertex halfway between its neighbours, "
                       "so the gaps equalise and the loop straightens out with "
                       "them. A band of loops evens out across the whole band, "
                       "which takes a few passes.\n"
                       "Anything between blends the two."),
        Option("bias", "Bias", 0.0, FLOAT, -100.0, 100.0, decimals=1,
               tooltip="Slide the loops along the crossing curve toward one of "
                       "their neighbours, on top of whatever Even spacing "
                       "decided. The side is worked out consistently along each "
                       "loop, so this shifts it bodily rather than scrambling "
                       "it."),
        Option("min_angle", "Min angle", 0.0, FLOAT, 0.0, 180.0, decimals=1,
               tooltip="Leave a vertex alone when the surface folds more sharply "
                       "across it than this, measured as the angle between the "
                       "two neighbouring loops (180 is flat).\nRaise it above 0 "
                       "to protect creases and hard folds from being rounded "
                       "off."),
        Option("influence", "Influence", 100.0, FLOAT, -100.0, 100.0, decimals=1,
               tooltip="Blend between where the loops are now (0) and the flow "
                       "position (100)."),
    )

    # -- work --------------------------------------------------------------

    def begin(self, values):
        self._loops = 0
        self._skipped = 0
        self._creased = 0
        self._vertex_mode_band = False

    def compute(self, selection, values):
        loops, leftovers = meshutil.vertex_loops(selection.dag, selection.verts,
                                                 selection.edges)
        self._skipped += len(leftovers)
        if leftovers and selection.edges is None:
            self._vertex_mode_band = True

        points = om.MFnMesh(selection.dag).getPoints(om.MSpace.kObject)
        selected = set(selection.verts)

        # Every selected vertex of every usable loop, gathered into one job so
        # that neighbouring loops can see each other move.
        crossings = {}
        for ordered, closed in loops:
            if len(ordered) < 2:
                self._skipped += len(ordered)
                continue
            found = _crossing_loops(selection.dag, ordered, closed, points, selected)
            if not found:
                self._skipped += len(ordered)
                continue
            for index, crossing in found.items():
                crossings[ordered[index]] = crossing
            self._skipped += len(ordered) - len(found)
            self._loops += 1

        if not crossings:
            return None
        return _solve(crossings, points, selected, values, self)

    def summary(self, moved, values, elapsed):
        text = "Set Flow: {0} loop{1}, {2} vertices".format(
            self._loops, "" if self._loops == 1 else "s", moved)
        if self._creased:
            text += " ({0} held by Min angle)".format(self._creased)
        if self._skipped:
            text += " ({0} skipped)".format(self._skipped)
        return text

    def nothing_moved(self, values):
        if self._creased:
            om.MGlobal.displayWarning(
                "[mmt] Set Flow: every vertex was held by Min angle. Lower it to "
                "let the tool work on folds this sharp.")
        elif self._vertex_mode_band:
            om.MGlobal.displayWarning(
                "[mmt] Set Flow: select the loops in edge mode. Picked as "
                "vertices, neighbouring loops merge into one block and there is "
                "no way to tell which direction is across them.")
        elif self._skipped:
            om.MGlobal.displayWarning(
                "[mmt] Set Flow: no crossing loop to read. Select edge loops "
                "that have geometry either side of them -- a border loop with "
                "nothing beyond it has no flow to follow.")
        else:
            om.MGlobal.displayWarning("[mmt] Set Flow: nothing to do.")


def _solve(crossings, points, selected, values, tool):
    """Move every gathered vertex onto its crossing curve.

    All the loops are relaxed together: within a pass every vertex reads the
    previous pass's positions, so the order they are visited in cannot matter.
    """
    iterations = max(1, int(values.get("iterations", 3)))
    tension = float(values.get("tension", 100.0)) / 100.0
    even = float(values.get("even_spacing", 0.0)) / 100.0
    bias = float(values.get("bias", 0.0)) / 200.0
    min_angle = float(values.get("min_angle", 0.0))
    influence = float(values.get("influence", 100.0)) / 100.0

    original = dict((vid, _point(points, vid)) for vid in selected)
    current = dict(original)

    def read(vid, state):
        return state[vid] if vid in state else _point(points, vid)

    # Where each vertex sits between its two flanking loops, measured once on
    # the geometry as it came in so repeated passes cannot walk it sideways.
    fractions, step_size = {}, {}
    for vid, (a1, b1, _a2, _b2) in crossings.items():
        fractions[vid] = curvefit.position_between(
            original[vid], _point(points, a1), _point(points, b1))
        coupled = a1 in selected or b1 in selected
        step_size[vid] = _COUPLED_STEP if coupled else 1.0

    moved = set()
    for step in range(iterations):
        updated = dict(current)
        for vid, (a1, b1, a2, b2) in crossings.items():
            near_a = read(a1, current)
            near_b = read(b1, current)
            if min_angle > 0.0 and curvefit.corner_angle(
                    near_a, current[vid], near_b) < min_angle:
                if step == 0:
                    tool._creased += 1
                continue

            # Blend each vertex's own place between its neighbours toward the
            # halfway point.  Frozen fractions plus repeated passes let a whole
            # band settle to even gaps rather than each vertex only centring
            # against wherever its neighbours happened to be first.
            fraction = fractions[vid] + (0.5 - fractions[vid]) * even
            fraction = max(_PARAM_MARGIN, min(1.0 - _PARAM_MARGIN, fraction + bias))

            straight = curvefit.lerp(near_a, near_b, fraction)
            curved = curvefit.point_between(
                read(a2, current) if a2 is not None else None, near_a, near_b,
                read(b2, current) if b2 is not None else None, fraction, straight)
            target = curvefit.lerp(straight, curved, tension)
            updated[vid] = curvefit.lerp(current[vid], target, step_size[vid])
            moved.add(vid)
        current = updated

    if not moved:
        return None

    ids, flat = [], []
    for vid in sorted(moved):
        ids.append(vid)
        flat.extend(original[vid][axis]
                    + (current[vid][axis] - original[vid][axis]) * influence
                    for axis in range(3))
    return ids, flat


def _crossing_loops(dag, ordered, closed, points, selected):
    """For each vertex of one loop, the loop crossing it: ``(a1, b1, a2, b2)``.

    ``a1`` and ``b1`` are the vertices either side, ``a2`` and ``b2`` one step
    further out.  The ``a`` side is kept on the same side of the loop all the
    way along, so Bias slides the whole loop rather than scrambling it.
    """
    it = om.MItMeshVertex(dag)
    crossings = {}
    previous_a = None

    for index, vertex in enumerate(ordered):
        along = _along_loop(dag, ordered, closed, index, selected)
        it.setIndex(vertex)
        options = [n for n in (int(x) for x in it.getConnectedVertices())
                   if n not in along]
        if not options:
            continue

        a1 = _pick_side(dag, options, previous_a, points)
        b1 = meshutil.edge_loop_continuation(dag, vertex, a1)
        if b1 is None or b1 in along or b1 == a1:
            continue

        crossings[index] = (a1, b1,
                            meshutil.edge_loop_continuation(dag, a1, vertex),
                            meshutil.edge_loop_continuation(dag, b1, vertex))
        previous_a = a1

    return crossings


def _along_loop(dag, ordered, closed, index, selected):
    """The two vertices the selected loop itself runs to at ``ordered[index]``.

    At the end of an open selection the loop still continues into unselected
    geometry; that vertex counts as "along" too, so it is not mistaken for the
    crossing direction.
    """
    count = len(ordered)
    vertex = ordered[index]
    along = set()
    for step in (-1, 1):
        neighbour = index + step
        if closed:
            along.add(ordered[neighbour % count])
        elif 0 <= neighbour < count:
            along.add(ordered[neighbour])
        else:
            inward = ordered[index - step] if 0 <= index - step < count else None
            if inward is not None:
                outward = meshutil.edge_loop_continuation(dag, vertex, inward)
                if outward is not None:
                    along.add(outward)
    return along


def _pick_side(dag, options, previous_a, points):
    """Choose the flanking vertex on the same side as the previous one."""
    if previous_a is None or len(options) == 1:
        return min(options)
    it = om.MItMeshVertex(dag)
    it.setIndex(previous_a)
    adjacent = set(int(x) for x in it.getConnectedVertices())
    same_side = [n for n in options if n in adjacent]
    if len(same_side) == 1:
        return same_side[0]
    # No shared edge to go on -- fall back to whichever is nearest in space.
    anchor = _point(points, previous_a)
    return min(same_side or options,
               key=lambda n: curvefit.distance(_point(points, n), anchor))


def _point(points, vertex):
    p = points[vertex]
    return (p.x, p.y, p.z)
