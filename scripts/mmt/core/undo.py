"""Undo support for API-level (fast) scene edits.

Maya only records undo for things that go through a command.  Writing vertex
positions with ``MFnMesh.setPoints`` or ``MPlug.setFloat`` is orders of
magnitude faster than ``cmds.xform``/``cmds.setAttr`` per component, but it is
invisible to the undo queue.

This module bridges the two: a tool hands over a ``redo`` and an ``undo``
callable, they are pushed onto a queue and a tiny command plugin
(``mmtUndo``) pops the pair and executes it.  Maya then owns the undo entry
and Ctrl+Z / Ctrl+Shift+Z work exactly as expected.

If the plugin cannot be loaded the edit still happens -- it just is not
undoable, and a warning is printed once.
"""

import os
import contextlib

import maya.cmds as cmds
import maya.api.OpenMaya as om

COMMAND_NAME = "mmtUndo"
PLUGIN_FILE = "mmtUndo.py"

_PENDING = []
_plugin_state = None       # None = untested, True = loaded, False = unavailable
_warned = False

#: When True, :func:`apply` runs the redo callable directly without touching
#: the undo queue.  Used for interactive preview where every slider tick would
#: otherwise flood the queue.
DISABLED = False


def plugin_path():
    """Absolute path of the bundled undo plugin."""
    here = os.path.dirname(os.path.abspath(__file__))            # .../scripts/mmt/core
    root = os.path.dirname(os.path.dirname(os.path.dirname(here)))  # module root
    return os.path.join(root, "plug-ins", PLUGIN_FILE)


def ensure_plugin():
    """Load the undo plugin if needed.  Returns True when it is available."""
    global _plugin_state, _warned
    if _plugin_state is not None:
        return _plugin_state
    try:
        if not cmds.pluginInfo(PLUGIN_FILE, query=True, loaded=True):
            path = plugin_path()
            cmds.loadPlugin(path if os.path.isfile(path) else PLUGIN_FILE, quiet=True)
        _plugin_state = hasattr(cmds, COMMAND_NAME)
    except Exception as exc:  # pragma: no cover - depends on install layout
        _plugin_state = False
        if not _warned:
            om.MGlobal.displayWarning(
                "[mmt] undo plugin could not be loaded (%s). Edits will not be undoable." % exc)
            _warned = True
    return _plugin_state


def _pop():
    """Called by the plugin command to claim the queued callables."""
    return _PENDING.pop(0)


@contextlib.contextmanager
def disabled():
    """Context manager that suppresses undo recording (preview mode)."""
    global DISABLED
    previous = DISABLED
    DISABLED = True
    try:
        yield
    finally:
        DISABLED = previous


def apply(redo, undo):
    """Run ``redo`` now and register ``undo`` with Maya's undo queue."""
    global _warned
    if DISABLED:
        redo()
        return False
    if not ensure_plugin():
        redo()
        if not _warned:
            om.MGlobal.displayWarning("[mmt] undo plugin unavailable -- this edit is not undoable.")
            _warned = True
        return False
    _PENDING.append((redo, undo))
    try:
        getattr(cmds, COMMAND_NAME)()
    except Exception as exc:
        if _PENDING:
            _PENDING.pop()
        redo()
        om.MGlobal.displayWarning("[mmt] undo command failed (%s) -- edit applied without undo." % exc)
        return False
    return True


@contextlib.contextmanager
def chunk(name):
    """Group everything inside into a single named undo entry."""
    if DISABLED:
        yield
        return
    cmds.undoInfo(openChunk=True, chunkName=name)
    try:
        yield
    finally:
        cmds.undoInfo(closeChunk=True)
