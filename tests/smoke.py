"""Check four mesh operations and undo/redo on a procedural plane in mayapy."""
import math
import os
import subprocess
from pathlib import Path
import sys
import tempfile



def test():
    import maya.cmds as cmds
    import install
    install.install(shelf_button=False, open_toolbox=False)
    from mmt.core import registry, undo

    registry.discover()
    assert undo.ensure_plugin()
    assert Path(undo.plugin_path()).resolve().is_relative_to(ROOT)
    assert not registry.load_errors()
    cmds.undoInfo(state=True)
    for name in ("circle", "set_curve", "set_flow", "smooth_components"):
        cmds.file(new=True, force=True)
        plane = cmds.polyPlane(width=8, height=8, subdivisionsX=8, subdivisionsY=8,
                               constructionHistory=False)[0]
        def points():
            return cmds.xform(plane + ".vtx[*]", q=True, os=True, t=True)

        def gap(a, b):
            return max(abs(x - y) for x, y in zip(a, b))

        if name == "circle":
            ids = [30, 31, 32, 41, 50, 49, 48, 39]
        elif name == "smooth_components":
            ids = list(range(81))
        else:
            ids = list(range(37, 44))
        cmds.move(0, 0.7, 0, plane + ".vtx[40]", relative=True)
        cmds.select([plane + ".vtx[%d]" % i for i in ids], replace=True)
        original = points()
        tool = registry.get(name)()
        values = tool.defaults()
        assert tool.run(**values), name
        after = points()
        assert len(after) == len(original) and gap(after, original) > 1e-4, name
        assert all(math.isfinite(x) for x in after)
        if name == "circle":
            radii = [math.hypot(after[i*3], after[i*3+2]) for i in ids]
            assert max(radii) - min(radii) < 1e-5
        else:
            assert abs(after[121]) < 0.7, name
        cmds.undo()
        assert gap(points(), original) < 1e-5, name
        cmds.redo()
        assert gap(points(), after) < 1e-5, name
        print("PASS", name, "edit, undo and redo")


if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(ROOT))
    os.environ.pop("MMT_TOOL_PATH", None)
    if sys.argv[1:] != ["--worker"]:
        # Windows keeps mayaLog open until the host process exits.
        with tempfile.TemporaryDirectory(prefix="mmt-") as prefs:
            env = dict(os.environ, MAYA_APP_DIR=prefs, MAYA_SKIP_USERSETUP_PY="1")
            sys.exit(subprocess.call([sys.executable, "-B", __file__, "--worker"], env=env))
    import maya.standalone
    maya.standalone.initialize(name="python")
    try:
        test()
    finally:
        maya.standalone.uninitialize()
