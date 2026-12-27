"""mmtUndo -- undo bridge command for the MMT modeling toolkit.

The command carries no arguments.  It pops a ``(redo, undo)`` pair of Python
callables from :mod:`mmt.core.undo` and hands ownership of them to Maya's
undo queue.  This lets tools edit the scene through the (fast) OpenMaya API
while still being fully undoable.

Loaded automatically by the toolkit; you never call this by hand.
"""

import maya.api.OpenMaya as om


def maya_useNewAPI():
    """Tell Maya this plugin uses the Python API 2.0."""
    pass


class MmtUndoCmd(om.MPxCommand):

    kPluginCmdName = "mmtUndo"

    def __init__(self):
        om.MPxCommand.__init__(self)
        self._redo = None
        self._undo = None

    @staticmethod
    def creator():
        return MmtUndoCmd()

    def doIt(self, args):
        from mmt.core import undo as _undo
        self._redo, self._undo = _undo._pop()
        self._redo()

    def redoIt(self):
        if self._redo is not None:
            self._redo()

    def undoIt(self):
        if self._undo is not None:
            self._undo()

    def isUndoable(self):
        return True


def initializePlugin(plugin):
    fn = om.MFnPlugin(plugin, "MMT", "1.0.0", "Any")
    fn.registerCommand(MmtUndoCmd.kPluginCmdName, MmtUndoCmd.creator)


def uninitializePlugin(plugin):
    fn = om.MFnPlugin(plugin)
    fn.deregisterCommand(MmtUndoCmd.kPluginCmdName)
