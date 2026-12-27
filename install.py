"""Installer for the MMT modeling toolkit.

Drag this file into a Maya viewport, or run it from the script editor::

    import sys
    sys.path.append(r"C:/tools/maya-modeling-tools")
    import install
    install.install()

It writes a ``.mod`` file into your Maya modules folder so the package is on
``sys.path`` in every future session, makes the toolkit importable right now,
and offers to drop a button on the current shelf.
"""

import os
import sys

MODULE_NAME = "mmt"
VERSION = "1.0.0"


def module_root():
    return os.path.dirname(os.path.abspath(__file__)).replace("\\", "/")


def modules_dir():
    import maya.cmds as cmds
    path = os.path.join(cmds.internalVar(userAppDir=True), "modules")
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


def write_module_file():
    """Create ``<maya user dir>/modules/mmt.mod`` pointing at this folder."""
    root = module_root()
    target = os.path.join(modules_dir(), MODULE_NAME + ".mod")
    contents = (
        "+ {name} {version} {root}\n"
        "scripts: scripts\n"
        "plug-ins: plug-ins\n"
        "icons: icons\n"
    ).format(name=MODULE_NAME, version=VERSION, root=root)
    with open(target, "w") as handle:
        handle.write(contents)
    return target


def add_to_path():
    """Make ``mmt`` importable in the running session."""
    scripts = os.path.join(module_root(), "scripts").replace("\\", "/")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    plugins = os.path.join(module_root(), "plug-ins").replace("\\", "/")
    existing = os.environ.get("MAYA_PLUG_IN_PATH", "")
    if plugins.lower() not in existing.lower():
        os.environ["MAYA_PLUG_IN_PATH"] = (plugins + os.pathsep + existing) if existing else plugins
    return scripts


def make_shelf_button(shelf=None):
    """Add an MMT button to the active (or named) shelf."""
    import maya.cmds as cmds
    import maya.mel as mel
    if shelf is None:
        shelf = mel.eval("global string $gShelfTopLevel; tabLayout -q -st $gShelfTopLevel;")
    label = "MMT"
    for child in (cmds.shelfLayout(shelf, query=True, childArray=True) or []):
        if cmds.shelfButton(child, query=True, exists=True):
            if cmds.shelfButton(child, query=True, label=True) == label:
                cmds.deleteUI(child)
    cmds.setParent(shelf)
    return cmds.shelfButton(
        label=label,
        annotation="Open the MMT modeling toolbox",
        image="polyAverageVertex.png",
        imageOverlayLabel="MMT",
        sourceType="python",
        command="import mmt\nmmt.show()",
    )


def install(shelf_button=True, open_toolbox=True):
    import maya.cmds as cmds
    mod_file = write_module_file()
    add_to_path()

    import mmt
    if shelf_button:
        try:
            make_shelf_button()
        except Exception as exc:
            cmds.warning("[mmt] could not create the shelf button: %s" % exc)

    print("[mmt] module file written to %s" % mod_file)
    print("[mmt] installed from %s" % module_root())
    if open_toolbox:
        mmt.show()
    return mod_file


def onMayaDroppedPythonFile(*_args):  # noqa: N802 - Maya's callback name
    """Entry point used when this file is dropped into a Maya viewport."""
    install()
