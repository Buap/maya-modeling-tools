"""Mesh selection, local topology queries and undoable vertex writing."""

import maya.cmds as cmds
import maya.api.OpenMaya as om

from mmt.core import undo as _undo

_VERT = om.MFn.kMeshVertComponent
_EDGE = om.MFn.kMeshEdgeComponent
_FACE = om.MFn.kMeshPolygonComponent
_VTXFACE = om.MFn.kMeshVtxFaceComponent

#: How straight on a candidate has to run to count as the edge loop continuing
#: through a vertex, when the topology leaves a choice: cos(~75 degrees).
_CONTINUATION_MIN_ALIGNMENT = 0.25


class MeshSelection(object):
    """Selected vertices of one mesh, plus optional soft-selection weights.

    Attributes:
        dag: ``MDagPath`` of the shape.
        path: full DAG path string (stable across undo).
        verts: sorted list of unique vertex ids.
        weights: ``{vertex_id: 0..1}`` from soft selection, or ``None`` when
            soft selection is off (treat every weight as 1.0).
        edges: the edge ids the user actually selected, or ``None`` when the
            selection was not made in edge mode.  This is what lets parallel
            loops selected side by side stay separate: the edges running
            between them were never selected, even though their vertices were.
    """

    __slots__ = ("dag", "path", "verts", "weights", "edges")

    def __init__(self, dag, verts, weights=None, edges=None):
        self.dag = dag
        self.path = dag.fullPathName()
        self.verts = verts
        self.weights = weights
        self.edges = edges

    @property
    def mesh_fn(self):
        return om.MFnMesh(self.dag)

    def __len__(self):
        return len(self.verts)


def component_selection(use_soft_selection=True, whole_object_fallback=True):
    """Collect selected mesh vertices, converting edges/faces as needed.

    Args:
        use_soft_selection: read Maya's rich selection so soft-select falloff
            becomes a per-vertex strength multiplier.
        whole_object_fallback: when a transform/shape is selected without any
            component, use all of its vertices.

    Returns:
        list of :class:`MeshSelection`, one per mesh.
    """
    if use_soft_selection:
        try:
            sel_list = om.MGlobal.getRichSelection().getSelection()
        except Exception:
            sel_list = om.MGlobal.getActiveSelectionList()
    else:
        sel_list = om.MGlobal.getActiveSelectionList()

    per_mesh = {}   # path -> [dag, {vid: weight}, has_weights, {edge ids}]

    for i in range(sel_list.length()):
        try:
            dag, comp = sel_list.getComponent(i)
        except Exception:
            continue
        if not dag.hasFn(om.MFn.kMesh):
            try:
                dag.extendToShape()
            except Exception:
                continue
            if not dag.hasFn(om.MFn.kMesh):
                continue

        path = dag.fullPathName()
        entry = per_mesh.setdefault(path, [dag, {}, False, set()])
        weights = entry[1]

        if comp.isNull():
            if whole_object_fallback:
                for v in range(om.MFnMesh(dag).numVertices):
                    weights[v] = 1.0
            continue

        api_type = comp.apiType()
        if api_type == _VERT:
            comp_fn = om.MFnSingleIndexedComponent(comp)
            has_weights = comp_fn.hasWeights
            entry[2] = entry[2] or has_weights
            for k in range(comp_fn.elementCount):
                vid = comp_fn.element(k)
                w = comp_fn.weight(k).influence if has_weights else 1.0
                weights[vid] = max(weights.get(vid, 0.0), w)
        elif api_type in (_EDGE, _FACE, _VTXFACE):
            if api_type == _EDGE:
                comp_fn = om.MFnSingleIndexedComponent(comp)
                entry[3].update(comp_fn.element(k) for k in range(comp_fn.elementCount))
            for vid in _component_vertices(dag, comp, api_type):
                weights[vid] = max(weights.get(vid, 0.0), 1.0)
        else:
            continue

    result = []
    for path, (dag, weights, has_weights, edges) in per_mesh.items():
        if not weights:
            continue
        verts = sorted(weights.keys())
        result.append(MeshSelection(dag, verts, weights if has_weights else None,
                                    edges or None))
    return result


def _component_vertices(dag, comp, api_type):
    """Expand an edge / face / vertex-face component into vertex ids."""
    mesh_fn = om.MFnMesh(dag)
    out = set()
    if api_type == _EDGE:
        comp_fn = om.MFnSingleIndexedComponent(comp)
        for k in range(comp_fn.elementCount):
            v0, v1 = mesh_fn.getEdgeVertices(comp_fn.element(k))
            out.add(v0)
            out.add(v1)
    elif api_type == _FACE:
        comp_fn = om.MFnSingleIndexedComponent(comp)
        for k in range(comp_fn.elementCount):
            out.update(int(v) for v in mesh_fn.getPolygonVertices(comp_fn.element(k)))
    else:
        # vertex-faces: fall back to the command-level conversion
        sel = om.MSelectionList()
        sel.add((dag, comp))
        names = sel.getSelectionStrings()
        converted = cmds.polyListComponentConversion(names, toVertex=True) or []
        for vtx in (cmds.ls(converted, flatten=True) or []):
            out.add(int(vtx.rsplit("[", 1)[-1].rstrip("]")))
    return out


# -- topology --------------------------------------------------------------

def connected_vertices(dag, verts):
    """Return ``(neighbours, border)`` for ``verts``.

    ``neighbours`` maps each vertex id to its edge-connected vertex ids.
    ``border`` is the set of vertices sitting on an open mesh boundary.
    """
    it = om.MItMeshVertex(dag)
    neighbours = {}
    border = set()
    for vid in verts:
        it.setIndex(vid)
        neighbours[vid] = [int(n) for n in it.getConnectedVertices()]
        try:
            if it.onBoundary():
                border.add(vid)
        except Exception:
            pass
    return neighbours, border


def vertex_loops(dag, verts, edges=None):
    """Split a selection into ordered vertex chains.

    By default any mesh edge between two selected vertices is followed, so a
    selected edge ring, the border of a hole or the outline of an n-gon each
    come back as one ordered chain.

    Pass ``edges`` -- the ids the user actually selected -- to follow only
    those.  That is what keeps parallel loops apart when they were picked side
    by side: the rungs running between neighbouring loops join their vertices,
    but were never themselves selected.

    Returns ``(loops, leftovers)``:
        loops: list of ``(ordered_vertex_ids, is_closed)``, walked end to end.
        leftovers: vertices in components that are not a simple path or cycle
            -- a filled face patch, a T junction, a lone vertex.  Callers
            normally report these as skipped.
    """
    selected = set(verts)
    if edges is None:
        it = om.MItMeshVertex(dag)
        neighbours = {}
        for vid in verts:
            it.setIndex(vid)
            neighbours[vid] = [n for n in (int(x) for x in it.getConnectedVertices())
                               if n in selected]
    else:
        mesh_fn = om.MFnMesh(dag)
        neighbours = dict((vid, []) for vid in verts)
        for edge in edges:
            first, second = mesh_fn.getEdgeVertices(edge)
            if first in selected and second in selected:
                neighbours[first].append(second)
                neighbours[second].append(first)

    loops, leftovers, visited = [], set(), set()
    for start in verts:
        if start in visited:
            continue

        component = set()
        stack = [start]
        while stack:
            current = stack.pop()
            if current in component:
                continue
            component.add(current)
            stack.extend(n for n in neighbours[current] if n not in component)
        visited |= component

        degrees = [len(neighbours[v]) for v in component]
        ends = [v for v in component if len(neighbours[v]) == 1]
        if any(d == 0 or d > 2 for d in degrees) or len(ends) not in (0, 2):
            leftovers |= component
            continue

        ordered = _walk_chain(neighbours, min(ends) if ends else min(component))
        if len(ordered) != len(component):
            leftovers |= component
            continue
        loops.append((ordered, not ends))

    return loops, leftovers


def edge_loop_continuation(dag, vertex, previous, exclude=None):
    """The vertex an edge loop runs into after passing through ``vertex``.

    Arriving at ``vertex`` along the edge from ``previous``, the loop leaves by
    the edge that shares no face with the incoming one -- the usual rule on
    quad topology.  When the vertex is not valence four the rule is ambiguous,
    so the neighbour pointing most directly onward is used instead.

    Returns None at a dead end (a border, or every candidate excluded).
    """
    exclude = exclude or set()
    it = om.MItMeshVertex(dag)
    it.setIndex(vertex)
    neighbours = [int(n) for n in it.getConnectedVertices()]
    faces = [int(f) for f in it.getConnectedFaces()]

    mesh_fn = om.MFnMesh(dag)
    face_verts = dict((f, set(int(v) for v in mesh_fn.getPolygonVertices(f)))
                      for f in faces)

    def faces_touching(other):
        return set(f for f in faces if other in face_verts[f])

    incoming_faces = faces_touching(previous)
    candidates = [n for n in neighbours
                  if n != previous and n not in exclude
                  and not (faces_touching(n) & incoming_faces)]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        # Every neighbour shares a face with the edge we came in on, so the
        # loop has nowhere to go: a border vertex approached from inside, or a
        # valence-three pole.  Falling back to "whichever neighbour points
        # onward" here would hand back the perpendicular edge and drag anything
        # using this as context sideways.
        return None

    points = mesh_fn.getPoints(om.MSpace.kObject)
    onward = om.MVector(points[vertex] - points[previous])
    if onward.length() < 1e-12:
        return candidates[0]
    onward.normalize()

    best, best_dot = None, -2.0
    for candidate in candidates:
        direction = om.MVector(points[candidate] - points[vertex])
        if direction.length() < 1e-12:
            continue
        direction.normalize()
        alignment = direction * onward
        if alignment > best_dot:
            best, best_dot = candidate, alignment

    # Among several candidates (a pole of valence five or more) take the one
    # running straightest on, and only if it really does run on.
    return best if best_dot > _CONTINUATION_MIN_ALIGNMENT else None


def _walk_chain(neighbours, start):
    """Follow a degree<=2 chain from ``start``, visiting each vertex once."""
    ordered = [start]
    seen = {start}
    current = start
    while True:
        step = None
        for candidate in neighbours[current]:
            if candidate not in seen:
                step = candidate
                break
        if step is None:
            return ordered
        ordered.append(step)
        seen.add(step)
        current = step


def local_triangles(dag, verts):
    """Triangulate the faces touching ``verts``.

    Returns ``(triangles, vertex_ids)`` where ``triangles`` is a list of
    ``(a, b, c)`` vertex-id tuples (fan triangulation per face) and
    ``vertex_ids`` is every vertex those triangles reference.
    """
    it = om.MItMeshVertex(dag)
    mesh_fn = om.MFnMesh(dag)
    faces = set()
    for vid in verts:
        it.setIndex(vid)
        faces.update(int(f) for f in it.getConnectedFaces())

    triangles = []
    touched = set()
    for fid in faces:
        face_verts = [int(v) for v in mesh_fn.getPolygonVertices(fid)]
        touched.update(face_verts)
        for k in range(1, len(face_verts) - 1):
            triangles.append((face_verts[0], face_verts[k], face_verts[k + 1]))
    return triangles, touched


class ClosestPointQuery(object):
    """Accelerated closest-point lookup against a snapshot of a mesh.

    The snapshot is independent of the live mesh, so a tool can keep
    projecting onto the *original* surface while it deforms the real one.

    The mesh data, its function set and the intersector are all kept as
    attributes on purpose: ``MMeshIntersector`` does not own the geometry it
    indexes, so letting the copy fall out of scope crashes Maya.
    """

    __slots__ = ("_data_fn", "_data", "_mesh_fn", "_intersector")

    def __init__(self, dag):
        self._data_fn = om.MFnMeshData()
        self._data = self._data_fn.create()
        self._mesh_fn = om.MFnMesh()
        self._mesh_fn.copy(dag.node(), self._data)
        self._intersector = om.MMeshIntersector()
        self._intersector.create(self._data)

    def closest(self, x, y, z):
        """Return the closest point on the snapshot as ``(x, y, z)``."""
        point = self._intersector.getClosestPoint(om.MPoint(x, y, z)).point
        return point.x, point.y, point.z


def make_intersector(dag):
    """Return a :class:`ClosestPointQuery` for ``dag``."""
    return ClosestPointQuery(dag)


# -- writing ---------------------------------------------------------------

class PointWriter(object):
    """Writes vertex positions in the way that actually sticks.

    A poly shape with construction history recomputes its points from the
    upstream node, so ``MFnMesh.setPoints`` on it is thrown away on the next
    DG evaluation.  For those meshes the writer edits the shape's ``pnts``
    tweak array instead -- exactly what Maya itself does when you move a
    vertex.  Meshes without history take the direct (and faster) path.

    Writes go through :mod:`mmt.core.undo`, so Ctrl+Z works.
    """

    def __init__(self, dag):
        self.path = dag.fullPathName()
        self.use_tweaks = self._has_history()

    # -- internals --------------------------------------------------------

    def _dag(self):
        sel = om.MSelectionList()
        sel.add(self.path)
        return sel.getDagPath(0)

    def _node(self):
        sel = om.MSelectionList()
        sel.add(self.path)
        return sel.getDependNode(0)

    def _has_history(self):
        try:
            return bool(cmds.listConnections(self.path + ".inMesh",
                                             source=True, destination=False))
        except Exception:
            return False

    def _tweak_plug(self):
        return om.MFnDependencyNode(self._node()).findPlug("pnts", False)

    def _write_points(self, ids, flat):
        mesh_fn = om.MFnMesh(self._dag())
        points = mesh_fn.getPoints(om.MSpace.kObject)
        for k, vid in enumerate(ids):
            points[vid] = om.MPoint(flat[3 * k], flat[3 * k + 1], flat[3 * k + 2])
        mesh_fn.setPoints(points, om.MSpace.kObject)
        try:
            mesh_fn.updateSurface()
        except Exception:
            pass

    def _write_tweaks(self, ids, flat):
        plug = self._tweak_plug()
        for k, vid in enumerate(ids):
            element = plug.elementByLogicalIndex(vid)
            element.child(0).setFloat(flat[3 * k])
            element.child(1).setFloat(flat[3 * k + 1])
            element.child(2).setFloat(flat[3 * k + 2])

    def _read_tweaks(self, ids):
        plug = self._tweak_plug()
        flat = []
        for vid in ids:
            element = plug.elementByLogicalIndex(vid)
            flat.extend((element.child(0).asFloat(),
                         element.child(1).asFloat(),
                         element.child(2).asFloat()))
        return flat

    # -- public -----------------------------------------------------------

    def read(self):
        """Current object-space positions as an ``MPointArray``."""
        return om.MFnMesh(self._dag()).getPoints(om.MSpace.kObject)

    def read_flat(self, ids):
        """Positions of ``ids`` as a flat ``[x, y, z, x, y, z, ...]`` list."""
        points = self.read()
        flat = []
        for vid in ids:
            p = points[vid]
            flat.extend((p.x, p.y, p.z))
        return flat

    def set_positions(self, ids, target_flat):
        """Move ``ids`` to absolute object-space positions, undoably."""
        if not ids:
            return
        ids = list(ids)
        if self.use_tweaks:
            current = self.read()
            old = self._read_tweaks(ids)
            new = []
            for k, vid in enumerate(ids):
                p = current[vid]
                new.extend((old[3 * k] + target_flat[3 * k] - p.x,
                            old[3 * k + 1] + target_flat[3 * k + 1] - p.y,
                            old[3 * k + 2] + target_flat[3 * k + 2] - p.z))
            writer = self._write_tweaks
        else:
            old = self.read_flat(ids)
            new = list(target_flat)
            writer = self._write_points

        _undo.apply(lambda: writer(ids, new), lambda: writer(ids, old))
