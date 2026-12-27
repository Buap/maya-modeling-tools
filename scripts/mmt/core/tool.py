"""Base classes every MMT tool derives from."""

import time

import maya.api.OpenMaya as om

from mmt.core import meshutil as _meshutil
from mmt.core import options as _options
from mmt.core import undo as _undo


class ModelingTool(object):
    """A single button in the toolbox.

    Subclasses set the class attributes below and implement :meth:`execute`.
    Everything else -- the button, the option panel, persistence, undo
    grouping -- is provided by the toolkit.

    Class attributes:
        name: unique identifier (also the optionVar prefix).
        label: button text.
        category: section the button is grouped under.
        icon: Maya icon resource name (``"polyAverageVertex.png"``) or an
            absolute path.  Falls back to a generated letter chip.
        tooltip: hover help / option panel header.
        options: sequence of :class:`mmt.core.options.Option`.
        order: sort key inside the category.
        supports_preview: set True when :meth:`capture` / :meth:`restore` are
            implemented, which enables live drag-to-preview in the UI.
    """

    name = "unnamed"
    label = "Unnamed"
    category = "General"
    icon = ""
    tooltip = ""
    options = ()
    order = 100
    supports_preview = False

    # -- interface ---------------------------------------------------------

    def execute(self, **values):
        """Do the work.  ``values`` holds one entry per declared option."""
        raise NotImplementedError

    def capture(self):
        """Snapshot the scene state a preview may be rolled back to."""
        return None

    def restore(self, state):
        """Roll the scene back to a :meth:`capture` snapshot."""

    def preview(self, state, **values):
        """Re-run the tool from a captured state without touching undo."""
        with _undo.disabled():
            self.restore(state)
            return self.execute(**values)

    # -- plumbing ----------------------------------------------------------

    @classmethod
    def defaults(cls):
        return dict((o.name, o.default) for o in cls.options if o.kind != _options.LABEL)

    @classmethod
    def stored_values(cls):
        """Current settings, read back from optionVars."""
        return _options.load(cls.name, cls.options)

    @classmethod
    def store_values(cls, values):
        _options.save(cls.name, cls.options, values)

    @classmethod
    def reset_values(cls):
        return _options.reset(cls.name, cls.options)

    def run(self, **overrides):
        """Execute with the stored settings, as one undoable step."""
        values = self.stored_values()
        values.update(overrides)
        with _undo.chunk(self.label):
            return self.execute(**values)

    def report(self, message):
        """Print a short status line to Maya's command feedback area."""
        om.MGlobal.displayInfo("[mmt] {0}".format(message))
        return message


class ComponentTool(ModelingTool):
    """Base for tools that move existing vertices around.

    A subclass only implements :meth:`compute`, which returns new positions
    for one mesh.  This class takes care of reading the selection, writing the
    result undoably, printing the status line, and -- at no extra cost -- the
    Live preview, since capturing and restoring positions is the same work for
    every tool of this kind.

    Topology-changing tools (extrude, bevel, bridge...) should derive from
    :class:`ModelingTool` directly instead.
    """

    supports_preview = True

    # -- what a subclass implements ---------------------------------------

    def compute(self, selection, values):
        """Return ``(vertex_ids, flat_positions)`` for one mesh, or None.

        ``selection`` is a :class:`mmt.core.meshutil.MeshSelection`;
        ``flat_positions`` is ``[x, y, z, x, y, z, ...]`` in object space,
        one triplet per id, in the same order.
        """
        raise NotImplementedError

    def begin(self, values):
        """Hook called once before each run or preview; reset counters here."""

    def summary(self, moved, values, elapsed):
        """The status line shown after a successful run."""
        return "{0}: {1} vertices, {2:.2f}s".format(self.label, moved, elapsed)

    def nothing_moved(self, values):
        """Called when the run produced no movement at all."""
        om.MGlobal.displayWarning("[mmt] {0}: nothing to change.".format(self.label))

    def gather(self):
        """The selection this tool works on."""
        return _meshutil.component_selection(use_soft_selection=True)

    # -- provided ---------------------------------------------------------

    def execute(self, **values):
        started = time.time()
        selections = self.gather()
        if not selections:
            om.MGlobal.displayWarning(
                "[mmt] {0}: select some vertices, edges or faces first.".format(self.label))
            return None
        moved = self.write(selections, values)
        if not moved:
            self.nothing_moved(values)
            return None
        if not _undo.DISABLED:
            self.report(self.summary(moved, values, time.time() - started))
        return moved

    def write(self, selections, values, writers=None):
        """Run :meth:`compute` per mesh and push the results into the scene."""
        self.begin(values)
        moved = 0
        for selection in selections:
            result = self.compute(selection, values)
            if not result:
                continue
            ids, flat = result
            writer = (writers or {}).get(selection.path) or _meshutil.PointWriter(selection.dag)
            writer.set_positions(ids, flat)
            moved += len(ids)
        return moved

    def capture(self):
        state = []
        for selection in self.gather():
            writer = _meshutil.PointWriter(selection.dag)
            state.append({"selection": selection,
                          "writer": writer,
                          "ids": list(selection.verts),
                          "flat": writer.read_flat(selection.verts)})
        return state

    def restore(self, state):
        if not state:
            return
        with _undo.disabled():
            for item in state:
                item["writer"].set_positions(item["ids"], item["flat"])

    def preview(self, state, **values):
        if not state:
            return None
        with _undo.disabled():
            self.restore(state)
            return self.write([item["selection"] for item in state], values,
                              dict((item["selection"].path, item["writer"]) for item in state))
