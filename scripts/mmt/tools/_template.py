"""Copy me to add your own tool.

This file starts with an underscore, so the registry skips it.  To turn it
into a real tool:

1. Copy it to your personal tool folder -- the toolbox menu (the three dots
   next to the filter box) has "Open my tools folder", which is
   ``<maya user dir>/mmt_tools/``.  Any folder listed in the ``MMT_TOOL_PATH``
   environment variable works too.
2. Rename it to something without a leading underscore, e.g. ``my_tools.py``.
   One file may hold as many tools as you like.
3. Give the class a unique ``name``, edit the code and press "Reload tools"
   in the toolbox menu.

Everything below is a working example: it pushes the selected vertices along
their normals.
"""

import maya.api.OpenMaya as om

from mmt.core import registry
from mmt.core.options import Option, FLOAT, INT, BOOL, ENUM
from mmt.core.tool import ComponentTool, ModelingTool


@registry.register
class PushComponents(ComponentTool):
    """Derive from ComponentTool when the tool only moves existing vertices.

    You implement compute(); the base class reads the selection, writes the
    result undoably, prints the status line and gives you the Live preview for
    free.  For tools that change topology (extrude, bevel, bridge...) derive
    from ModelingTool and implement execute() instead -- see the bottom of
    this file.
    """

    # -- identity ----------------------------------------------------------
    name = "push_components"          # unique id, also the optionVar prefix
    label = "Push"                    # button text
    category = "Components"           # section the button lands in
    icon = "polyExtrudeVertex.png"    # Maya icon name, a file path, or ""
    order = 50                        # sort key inside the category
    tooltip = "Move the selected vertices along their normals."

    # -- settings ----------------------------------------------------------
    # Each Option becomes a widget in the panel, is remembered between
    # sessions, and arrives in compute() inside `values`.
    # Kinds: FLOAT, INT, BOOL, ENUM (ENUM passes the selected index).
    options = (
        Option("distance", "Distance", 0.1, FLOAT, -5.0, 5.0,
               tooltip="How far to move, in local units."),
        Option("use_soft_selection", "Use soft selection", True, BOOL),
    )

    # -- behaviour ---------------------------------------------------------
    def compute(self, selection, values):
        """Return (vertex_ids, [x, y, z, x, y, z, ...]) for one mesh, or None.

        `selection` carries `.dag`, `.verts` and `.weights` (soft selection
        falloff, or None).  Positions are object space.
        """
        distance = values["distance"]
        mesh_fn = selection.mesh_fn
        points = mesh_fn.getPoints(om.MSpace.kObject)

        flat = []
        for vid in selection.verts:
            normal = mesh_fn.getVertexNormal(vid, True, om.MSpace.kObject)
            weight = 1.0
            if values["use_soft_selection"] and selection.weights is not None:
                weight = selection.weights.get(vid, 1.0)
            p = points[vid]
            step = distance * weight
            flat.extend((p.x + normal.x * step,
                         p.y + normal.y * step,
                         p.z + normal.z * step))
        return selection.verts, flat

    # Optional: tailor the status line and the "nothing happened" warning.
    def summary(self, moved, values, elapsed):
        return "Push: {0} vertices by {1}".format(moved, values["distance"])


# ---------------------------------------------------------------------------
# A tool that changes topology derives from ModelingTool and does its own
# work in execute().  There is no Live preview for these, since there is no
# cheap way to roll a topology change back.
#
# @registry.register
# class QuickBevel(ModelingTool):
#     name = "quick_bevel"
#     label = "Bevel"
#     category = "Components"
#     icon = "polyBevel.png"
#     tooltip = "Bevel the selected edges."
#     options = (
#         Option("width", "Width", 0.2, FLOAT, 0.0, 5.0),
#         Option("segments", "Segments", 1, INT, 1, 10),
#     )
#
#     def execute(self, **values):
#         import maya.cmds as cmds
#         cmds.polyBevel3(offset=values["width"], segments=values["segments"])
#         return self.report("Bevel applied.")
