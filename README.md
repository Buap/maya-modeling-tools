# Maya Modeling Tools

[Download v1.0.0](https://github.com/Buap/maya-modeling-tools/releases/download/v1.0.0/maya-modeling-tools-1.0.0.zip) · [По-русски](README.ru.md) · [MIT](LICENSE)

A small, dockable modeling toolbox for Maya in the spirit of the Modeling
Toolkit: category sections, icon buttons, and a settings box on every button.
It is built to be extended — adding a tool means dropping one Python file into
a folder.

Ships with four tools:

- **Smooth** — a position blur for selected components, equivalent to
  Houdini's Attribute Blur on `P`, with volume preservation.
- **Circle** — fit a selected vertex loop to a circle, like Blender's
  LoopTools > Circle.
- **Set Curve** — smooth a selected edge chain onto the curve its neighbours
  describe, keeping the path and losing the wobble, like the Set Curve
  operator in Blender's Edge Flow addon.
- **Set Flow** — pull selected edge loops into the curvature of the surface
  around them, several side by side at once, like Set Edge Flow from the same
  addon.

The four tools passed edit, undo and redo checks in Maya 2024. The UI includes a PySide6 compatibility layer for newer Maya versions.

---

## Install

Extract the ZIP to a permanent folder. Drag `install.py` into a Maya viewport. That writes
`<maya user dir>/modules/mmt.mod`, so the toolkit loads in every future
session, adds an **MMT** button to the current shelf and opens the panel.

Or, from the script editor:

```python
import sys
sys.path.append(r"C:/tools/maya-modeling-tools")
import install
install.install()
```

Afterwards, open the panel any time with:

```python
import mmt
mmt.show()
```

The panel is a Maya workspace control, so it docks, tears off and remembers
its place like any native panel.

---

## The Smooth tool

Select vertices, edges or faces and press **Smooth**. Each selected vertex
moves toward the weighted average of its edge-connected neighbours. Topology
is never touched — only positions change.

Press the small box on the right of the button to open the settings.

| Setting | What it does |
| --- | --- |
| **Iterations** | How many blur passes. More passes spread the smoothing wider. |
| **Strength** | How far each pass moves a vertex toward the neighbour average. 1.0 lands exactly on it. |
| **Weighting** | `Uniform` — every neighbour counts the same; evens out edge lengths as it smooths, and the right choice for relaxing retopology. `Inverse distance` — closer neighbours pull harder; a gentler version of the same. `Cotangent` — the discrete Laplace–Beltrami operator; best shape fidelity on irregular meshes, but by construction it ignores vertex spacing, so it will *not* even out edge flow. |
| **Preserve volume** | Taubin λ/μ smoothing (see below). |
| **Pass band** | Taubin's cut-off frequency. Lower keeps the silhouette more strictly and smooths more slowly. |
| **Constrain** | `Free` — vertices move anywhere. `Tangent plane` — the normal component of each step is removed, so edge flow relaxes while the surface keeps its shape. `Original surface` — vertices are re-projected onto the pre-smooth mesh every iteration; this is the retopology relax. |
| **Pin mesh border** | Leave vertices on an open boundary of the mesh alone. |
| **Pin selection border** | Leave selected vertices that have unselected neighbours alone, so the patch keeps its outline. On by default — turn it off if a narrow selection refuses to move. |
| **Use soft selection** | Maya's soft-select falloff becomes a per-vertex strength multiplier. |

**Live** in the settings panel previews while you drag the sliders; the result
only reaches the undo queue when you press **Apply**. Clicking the button
itself applies immediately with the stored settings.

### How volume preservation works

A plain Laplacian smooth always shrinks: every vertex crawls toward its
neighbours, so the whole form deflates. Smoothing a noisy unit sphere for 10
passes at strength 0.5 pulls its radius down to about 0.936.

**Preserve volume** switches to Taubin's λ/μ scheme: each smoothing pass is
followed by an inflating pass with a negative factor, chosen so the two cancel
at low frequencies and reinforce at high ones. Noise still goes; the
silhouette stays. The same sphere ends at radius 1.0015 — a drift of 0.15%.

One honest caveat, inherent to the method rather than this implementation:
frequencies *below* the pass band gain a fraction of a percent per iteration,
so very high counts slowly puff the shape up. Measured on that sphere:

| Iterations | Noise remaining | Mean radius |
| --- | --- | --- |
| 5 | 54% | 1.0000 |
| 10 | 45% | 1.0015 |
| 20 | 38% | 1.0044 |
| 40 | 31% | 1.0101 |
| 80 | 23% | 1.0217 |
| 200 | 12% | 1.0578 |

At normal counts the drift is invisible. If you need hundreds of iterations,
lower the pass band or use `Constrain: Original surface`, which pins the result
to the source shape regardless.

### Performance

Roughly, on 8000 selected vertices with 10 iterations: 0.3 s for
uniform weighting, 0.5 s with surface re-projection, 0.7 s with cotangent
weights and the tangent constraint. All pure Python — Maya ships no numpy.

### Meshes with construction history

Writing points with `MFnMesh.setPoints` on a shape that has history is thrown
away the next time the DG evaluates. The toolkit detects this and edits the
shape's `pnts` tweak array instead — exactly what Maya does when you move a
vertex by hand — so the result sticks either way. Undo works in both cases.

---

## The Circle tool

Select an edge loop, the border of a hole, the outline of an n-gon or any chain
of vertices, and press **Circle**. Each connected chain becomes one loop, and
each loop is fitted to a circle: the centre is the loop's centroid, the plane
comes from Newell's method over the ordered ring, and the radius defaults to
the loop's own average — so a loop only gets rounder, never bigger or smaller,
unless you ask.

Closed rings and open chains both work. Select several separate loops, across
several meshes, and they are all done in one step.

| Setting | What it does |
| --- | --- |
| **Custom radius** / **Radius** | Off, each loop keeps its own average radius. On, every selected loop gets exactly this radius. |
| **Regular** | Space the vertices evenly around the circle. Off keeps each vertex at its own angle, so only the distance from the centre is corrected. |
| **Flatten** | Pull the loop into its best-fit plane. Off keeps each vertex at its original height above that plane, so a loop lying on a curved surface stays on it. |
| **Influence** | Blend between the original shape (0) and the full circle (100). Negative values push away from the circle. |
| **Lock X / Y / Z** | Keep the original component on that axis, in object space. |

**Live** works here too, which is the comfortable way to dial in Influence and
Radius.

With **Regular** on, the ring is rotated to whichever alignment moves the
vertices least, so the result does not visibly snap to an arbitrary vertex.

### What counts as a loop

Only edges *between two selected vertices* are followed. A chain qualifies when
every vertex has one or two selected neighbours — that is, a path or a cycle.
Anything else is reported as skipped:

- A filled patch of faces has no single ring to fit.
- Both rings of a cylinder selected together are joined by the vertical edges,
  which gives every vertex three neighbours. Do one ring at a time.

### Compared to Maya's Circularize

Maya has `Mesh Tools > Circularize Components`, and for a plain closed edge
loop or face selection it does the same job with a history node you can tweak
later. This tool exists for the things it does not cover: open vertex chains,
Influence blending, keeping the loop on a curved surface (`Flatten` off), axis
locks, and driving many loops at once. It edits points directly and leaves no
history node.

---

## The Set Curve tool

Select a run of connected edges or vertices and press **Set Curve**. Each
vertex is pulled onto the curve its own neighbours describe — the vertex is
left out of its own fit, which is what lets it be corrected.

It keeps the path you drew and takes the wobble out of it. It does not replace
the chain with a new curve. On a torus loop with a vertex-to-vertex zigzag of
0.02 and a smooth bump of 0.06 riding on it, six passes leave the zigzag at
0.0013 and the bump at 0.06002 — the kink goes, the shape stays.

Vertices at the ends of the selection borrow their missing neighbours from the
edge loop continuing past them, so a partial selection blends into the
surrounding geometry rather than stopping in a corner. Open chains and closed
loops both work, and several chains across several meshes go in one press.

| Setting | What it does |
| --- | --- |
| **Iterations** | How many passes. Each takes a damped step toward the curve, so more is smoother — and a chain that is already clean stays put however many you ask for. |
| **Tension** | How much of the neighbours' curvature to carry through each vertex. 100% reproduces a circular arc, so curved chains keep their curve. Lower bleeds toward plain relaxation; 0% pulls each vertex onto the straight line between its two neighbours, which cuts corners. |
| **Spacing** | `Keep original` — a vertex stays where it sits between its neighbours, so the density you modelled survives. `Even` — centre each vertex between them, evening the spacing out as it smooths. |
| **Pin selection ends** | Hold the two end vertices of an open selection. Off, they are smoothed too using the loop past the selection, which keeps the join with the untouched geometry clean. Ends on a mesh border have nothing to continue into and are always held. |
| **Influence** | Blend between the original chain (0) and the smoothed result (100). |

### Why it fits circles rather than a polynomial

(The fit lives in `mmt/core/curvefit.py` and is shared with Set Flow, which
asks the same question across the loop instead of along it.)

The obvious construction is to interpolate a cubic through the four
neighbours: it is cheaper, and it reproduces a circular arc to within 0.08% in
a single pass. It is also wrong to iterate, because its fixed point is a cubic
in the vertex index — run enough passes and the chain slides toward one global
cubic. That is the "this is a different curve" failure, arriving slowly.

So each vertex is instead placed on the average of two circles, one through
`a2, a1, b1` and one through `a1, b1, b2`. Every circular arc is an exact
fixed point of that, which is why the numbers above hold at any iteration
count: a clean arc measures a largest vertex move of 0.000000 after 20 passes,
and the mean tube radius of a torus loop stays at 0.5000.

Interpolating through neighbours amplifies a vertex-to-vertex zigzag on its
own, so each pass only travels 35% of the way to the fit. That figure is close
to critically damped: it cuts the zigzag to a few percent per pass and leaves
everything gentler alone.

### Where the smoothing stops

Random noise carries low-frequency content as well as high, and the tool keeps
low frequencies on purpose — a gentle bend is shape, not error. So on heavily
scattered input the improvement plateaus rather than converging to a perfect
curve. That is the tool doing its job; reach for **Smooth** with volume
preservation if you want the large-scale wobble gone too.

---

## The Set Flow tool

Select edge loops and press **Set Flow**. Where Set Curve reads the neighbours
*along* the selection, this reads them *across* it: at each vertex the edge
loop crossing the selection is followed one step out either side, and one step
further again, and the vertex is placed on the curve those four describe. The
loops end up following the curvature of the geometry they sit in.

That is what makes the two complementary, and it is worth seeing why. Push a
loop bodily off a curved surface and it is still a perfect circle *along*
itself — Set Curve has nothing to correct and leaves it exactly where it is
(measured: largest move 0.0000000). Only reading across the loop finds the
error, and Set Flow puts it straight back (off-surface 0.12 → 0.00000, and
back to its original position to within 0.000000).

**Select the loops in edge mode.** Several loops side by side are solved
together, and edge mode is what makes that possible: the rungs running between
neighbouring loops join their vertices but are never themselves selected, so
the loops stay distinct. Picked as vertices, a band merges into one block with
no direction to read across, and the tool says so instead of guessing.

| Setting | What it does |
| --- | --- |
| **Iterations** | A single loop is placed exactly in one pass — the curve it lands on is fixed by geometry that is not moving. With loops side by side each one's answer depends on its neighbours, so the passes let them settle together. |
| **Tension** | How much of the crossing curvature to follow. 100% puts the vertex on the curve through the neighbouring loops, so a rounded surface stays rounded. 0% puts it on the straight line between them, which flattens the surface across the loop. |
| **Even spacing** | Even out the gaps between the loops, measured along the crossing curve. 0% leaves every vertex at its own distance from its neighbours; 100% puts it halfway between them. See below. |
| **Bias** | Slide the loops along the crossing curve toward one of their neighbours, on top of whatever Even spacing decided. The side is worked out consistently along each loop, so this shifts it bodily rather than scrambling it. |
| **Min angle** | Leave a vertex alone where the surface folds more sharply across it than this (180 is flat). Raise it above 0 to stop creases being rounded off — on a cube edge, `Min angle 120` holds the whole loop. |
| **Influence** | Blend between where the loops are now (0) and the flow position (100). |

### Even spacing, and why a loop can still look crooked

Following the flow puts each vertex on the curve crossing the selection, but
by default it keeps its own distance along that curve — the distance it had
before. So the gaps between loops stay as uneven as they were, and a loop whose
vertices sit at different distances from their neighbours still reads as
crooked even though every one of them is on the surface.

**Even spacing** is the fix, and it does both jobs at once because they are the
same job. Measured on a ring deliberately made wavy, and on a band of four
loops with badly uneven gaps:

| | 0% | 50% | 100% |
| --- | --- | --- | --- |
| Wave along one loop (was 0.5633) | 0.5633 | 0.2816 | 0.0000 |
| Gaps across a band (were 0.70 / 0.15 / 0.83 / 0.22 / 0.60) | unchanged | — | 0.50 / 0.50 / 0.50 / 0.50 / 0.50 |

At 100% the loop straightens and lands back on its own level; the band settles
to equal gaps. Anything between blends the two, exactly by the percentage.

Evening a *band* spreads inward from the clean loops at either end, so it wants
a few passes — the gap spread above falls 0.68 → 0.24 → 0.066 → 0.021 at 1, 3
and 10 iterations. A single loop is exact in one pass either way.

### What a band can and cannot be told

Across a band of five loops on a torus, at the default settings:

| Error across the band | Before | After |
| --- | --- | --- |
| Alternating loop to loop | 0.0500 | 0.0061 |
| A smooth arch | 0.0426 | 0.0374 |

The alternating error goes; the arch stays, because it is shape rather than
error and there is no way to tell it from the surface genuinely curving. The
extreme case is a band pushed off the surface by the *same* amount everywhere:
from inside it, that surface looks perfectly smooth, so the correction can only
spread in from the clean loops at the edges of the selection, over many passes.
That is a property of reading geometry locally, not of this implementation. If
a whole region needs moving, move it.

Two step sizes are used, for a reason worth stating. When both flanking loops
are fixed geometry the vertex goes straight to its answer, so a lone loop is
exact in one pass. When a flank is moving too, the passes become an
interpolatory iteration across the band, and interpolating through neighbours
multiplies an alternating zigzag by about 5/3 each time — at full stride a
band shakes itself apart instead of settling. Those vertices step about a
third of the way instead, which turns the amplification into strong damping.

### What it needs from the selection

Vertices with no crossing loop are left alone — the corner of a cube, or a
border loop with nothing beyond it. It reads the surrounding geometry exactly
as it is: if the neighbouring loops are themselves distorted, the tool
faithfully follows that distortion.

---

## Adding your own tool

1. Toolbox menu (the `⋮` next to the filter box) → **Open my tools folder**.
   That is `<maya user dir>/mmt_tools/`. Any folder on the `MMT_TOOL_PATH`
   environment variable works too.
2. Copy `scripts/mmt/tools/_template.py` there and rename it to anything not
   starting with `_`. One file can hold as many tools as you like.
3. Edit, then **Reload tools** in the same menu.

There are two base classes.

**`ComponentTool`** — for anything that only moves existing vertices. You
implement `compute()`, which returns new positions for one mesh; the base
class handles the selection, the undoable write, the status line and the Live
preview. Both shipped tools work this way.

```python
import maya.api.OpenMaya as om
from mmt.core import registry
from mmt.core.options import Option, FLOAT
from mmt.core.tool import ComponentTool


@registry.register
class Flatten(ComponentTool):
    name = "flatten_y"             # unique id, also the optionVar prefix
    label = "Flatten Y"            # button text
    category = "Components"        # section heading
    icon = "polyFlattenComponents.png"   # Maya icon name, a path, or ""
    tooltip = "Drop the selected vertices onto a common Y."
    options = (
        Option("height", "Height", 0.0, FLOAT, -100.0, 100.0),
    )

    def compute(self, selection, values):
        points = selection.mesh_fn.getPoints(om.MSpace.kObject)
        flat = []
        for vid in selection.verts:
            p = points[vid]
            flat.extend((p.x, values["height"], p.z))
        return selection.verts, flat
```

**`ModelingTool`** — for anything that changes topology (extrude, bevel,
bridge). You implement `execute()` and do the work yourself; there is no Live
preview, since a topology change cannot be rolled back cheaply.

```python
@registry.register
class Bevel(ModelingTool):
    name = "quick_bevel"
    label = "Bevel"
    category = "Components"
    icon = "polyBevel.png"
    options = (Option("width", "Width", 0.2, FLOAT, 0.0, 5.0),)

    def execute(self, **values):
        import maya.cmds as cmds
        cmds.polyBevel3(offset=values["width"])
```

Every `Option` becomes a widget in the generated settings panel, is
remembered in an optionVar between sessions, and arrives in `execute` as a
keyword argument. Option kinds are `FLOAT`, `INT`, `BOOL` and `ENUM` (which
passes the selected index). `enabled_by=("other_option", value)` greys a
widget out unless another option holds that value.

Useful helpers:

- `mmt.core.meshutil.component_selection()` — selected vertices per mesh, with
  edges and faces converted for you and soft-selection weights included.
- `mmt.core.meshutil.PointWriter(dag).set_positions(ids, flat_xyz)` — writes
  positions the way that sticks (history or not) and registers undo.
- `mmt.core.meshutil.vertex_loops(dag, verts)` — split a selection into
  ordered vertex chains, with the non-loop leftovers reported separately.
- `mmt.core.meshutil.edge_loop_continuation(dag, vertex, previous)` — the
  vertex an edge loop runs into after passing through `vertex`.
- `mmt.core.meshutil.connected_vertices` / `local_triangles` /
  `make_intersector` — local topology and closest-point queries.
- `self.report("...")` — a status line in Maya's feedback area.

A `ComponentTool` gets the **Live** checkbox automatically. On a plain
`ModelingTool` you would set `supports_preview = True` and implement
`capture()` / `restore(state)` yourself.

During development, `mmt.reload_all()` re-imports the whole package and
re-opens the panel.

---

## Layout

```
maya_modeling_tools/
├── install.py                     drag-and-drop installer
├── plug-ins/mmtUndo.py            undo bridge for fast API edits
└── scripts/mmt/
    ├── core/
    │   ├── qt.py                  PySide2 / PySide6 shim
    │   ├── options.py             option descriptors + optionVar storage
    │   ├── tool.py                ModelingTool / ComponentTool base classes
    │   ├── curvefit.py            placing a vertex on its neighbours' curve
    │   ├── registry.py            discovery and registration
    │   ├── undo.py                undo queue bridge
    │   └── meshutil.py            selection, topology, point writing
    ├── tools/
    │   ├── smooth_components.py   the Smooth tool
    │   ├── circle.py              the Circle tool
    │   ├── set_curve.py           the Set Curve tool
    │   ├── set_flow.py            the Set Flow tool
    │   └── _template.py           commented example to copy
    └── ui/
        ├── widgets.py             sections, buttons, generated option panels
        └── toolbox.py             the dockable panel
```

### Why there is an undo plugin

Maya only records undo for work done through a command. Setting vertex
positions through the API is orders of magnitude faster than per-component
`cmds.xform`, but invisible to the undo queue. `mmtUndo` is a tiny command
that takes a `(redo, undo)` pair of callables from the toolkit and hands them
to Maya, so tools get API speed and normal Ctrl+Z. It loads automatically. If
it ever fails to load, edits still apply — they just are not undoable, and you
get a warning.

## Verification

Run the following from the repository root in PowerShell.

```powershell
& "C:\Program Files\Autodesk\Maya2024\bin\mayapy.exe" tests/smoke.py
```

The [smoke test](tests/smoke.py) installs into temporary preferences, creates a fresh grid for each tool, checks vertex movement and checks undo and redo. It does not open the dock or change your shelf.

## Credits

The Circle and flow tools draw on the workflows of Blender LoopTools and Edge Flow. Smooth uses Laplacian and Taubin smoothing.

[MIT](LICENSE) © 2026 Buap.
