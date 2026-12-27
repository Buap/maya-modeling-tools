"""MMT -- Maya Modeling Tools.

A small, extensible modeling toolkit in the spirit of Maya's Modeling Toolkit.

Quick start (Maya script editor)::

    import mmt
    mmt.show()

Adding your own tool: drop a .py file into
``<maya user dir>/mmt_tools/`` (or any folder listed in the ``MMT_TOOL_PATH``
environment variable) that subclasses :class:`mmt.core.tool.ModelingTool` and
decorates it with :func:`mmt.core.registry.register`.  Then hit the reload
button in the toolbox.  See ``scripts/mmt/tools/_template.py`` for a
commented example.
"""

__version__ = "1.0.0"

import sys


def show():
    """Open (or re-open) the dockable toolbox panel."""
    from mmt.ui import toolbox
    return toolbox.show_toolbox()


def hide():
    """Close the toolbox panel."""
    from mmt.ui import toolbox
    toolbox.close_toolbox()


def reload_tools():
    """Re-scan tool folders and re-import every tool module."""
    from mmt.core import registry
    registry.discover(force=True)
    return registry.all_tools()


def reload_all():
    """Hard-reload the whole package (development helper).

    Closes the UI, drops every ``mmt.*`` module from ``sys.modules`` and
    re-opens the toolbox from the freshly imported code.
    """
    try:
        hide()
    except Exception:
        pass
    for name in [m for m in sys.modules if m == "mmt" or m.startswith("mmt.")]:
        del sys.modules[name]
    for name in [m for m in sys.modules if m.startswith("mmt_user_")]:
        del sys.modules[name]
    import mmt as _mmt
    return _mmt.show()
