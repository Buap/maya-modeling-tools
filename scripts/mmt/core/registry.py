"""Tool discovery and registration.

Tools are found in three places, in this order:

1. ``mmt/tools/`` inside the module (the shipped tools);
2. every folder listed in the ``MMT_TOOL_PATH`` environment variable
   (``os.pathsep`` separated);
3. ``<maya user app dir>/mmt_tools/`` -- the recommended spot for your own
   tools, since it survives module updates.

Files starting with ``_`` are skipped, so ``_template.py`` can live next to
real tools without showing up in the UI.
"""

import os
import sys
import glob
import traceback
import importlib
import importlib.util

import maya.cmds as cmds
import maya.api.OpenMaya as om

_REGISTRY = {}          # name -> tool class
_LOAD_ERRORS = []       # (path, message)
_discovered = False


def register(cls):
    """Class decorator that adds a :class:`ModelingTool` to the toolbox."""
    name = getattr(cls, "name", None)
    if not name or name == "unnamed":
        raise ValueError("tool {0} must define a unique 'name'".format(cls))
    _REGISTRY[name] = cls
    return cls


def unregister(name):
    _REGISTRY.pop(name, None)


def get(name):
    return _REGISTRY.get(name)


def all_tools():
    """Every registered tool class, sorted by category then order."""
    return sorted(_REGISTRY.values(), key=lambda c: (c.category, c.order, c.label))


def by_category():
    """``[(category, [tool_class, ...]), ...]`` in display order."""
    groups = {}
    for cls in _REGISTRY.values():
        groups.setdefault(cls.category, []).append(cls)
    ordered = []
    for category, tools in groups.items():
        tools.sort(key=lambda c: (c.order, c.label))
        ordered.append((category, tools))
    ordered.sort(key=lambda item: (min(t.order for t in item[1]), item[0]))
    return ordered


def load_errors():
    return list(_LOAD_ERRORS)


# -- discovery -------------------------------------------------------------

def user_tool_dir():
    """The per-user folder for custom tools; created on first use."""
    try:
        base = cmds.internalVar(userAppDir=True)
    except Exception:
        base = os.path.expanduser("~")
    path = os.path.join(base, "mmt_tools")
    if not os.path.isdir(path):
        try:
            os.makedirs(path)
        except OSError:
            pass
    return path


def search_paths():
    paths = []
    for entry in os.environ.get("MMT_TOOL_PATH", "").split(os.pathsep):
        entry = entry.strip()
        if entry and os.path.isdir(entry):
            paths.append(os.path.normpath(entry))
    user = user_tool_dir()
    if os.path.isdir(user):
        paths.append(os.path.normpath(user))
    seen, unique = set(), []
    for p in paths:
        key = p.lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _builtin_modules():
    here = os.path.dirname(os.path.abspath(__file__))
    tools_dir = os.path.join(os.path.dirname(here), "tools")
    names = []
    for path in sorted(glob.glob(os.path.join(tools_dir, "*.py"))):
        base = os.path.basename(path)
        if base.startswith("_"):
            continue
        names.append("mmt.tools." + base[:-3])
    return names


def _load_file(path):
    base = os.path.basename(path)[:-3]
    mod_name = "mmt_user_" + base
    spec = importlib.util.spec_from_file_location(mod_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)


def discover(force=False):
    """Import every tool module.  ``force`` re-imports already loaded ones."""
    global _discovered
    if _discovered and not force:
        return _REGISTRY
    del _LOAD_ERRORS[:]
    if force:
        _REGISTRY.clear()

    for mod_name in _builtin_modules():
        try:
            if mod_name in sys.modules and force:
                importlib.reload(sys.modules[mod_name])
            else:
                importlib.import_module(mod_name)
        except Exception:
            _record_error(mod_name)

    for folder in search_paths():
        for path in sorted(glob.glob(os.path.join(folder, "*.py"))):
            if os.path.basename(path).startswith("_"):
                continue
            try:
                _load_file(path)
            except Exception:
                _record_error(path)

    _discovered = True
    return _REGISTRY


def _record_error(source):
    message = traceback.format_exc()
    _LOAD_ERRORS.append((source, message))
    om.MGlobal.displayWarning("[mmt] failed to load {0}".format(source))
    sys.stderr.write(message)
