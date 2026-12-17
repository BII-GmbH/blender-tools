# SPDX-License-Identifier: GPL-3.0-or-later
from collections import Counter, defaultdict
import bmesh
from mathutils.kdtree import KDTree


def components(bm):
    groups = {}
    for vertex in bm.verts:
        if vertex in groups:
            continue
        stack = [vertex]
        while stack:
            v = stack.pop()
            if v in groups:
                continue
            groups[v] = vertex
            stack.extend(e.other_vert(v) for e in v.link_edges)
    return groups


def defects(bm):
    return (
        sum(e.is_boundary for e in bm.edges),
        sum(len(e.link_faces) > 2 or e.is_wire for e in bm.edges),
        sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
        sum(not v.is_manifold for v in bm.verts),
        sum(f.calc_area() == 0 for f in bm.faces),
    )


def signatures(bm, targets=None):
    targets = targets or {}
    return Counter(
        (f.material_index, tuple(sorted(tuple(targets.get(v, v).co) for v in f.verts)))
        for f in bm.faces
    )


def nearby_pairs(bm, groups, distance):
    # Only use mutually unique candidates. Never collapse an existing edge.
    verts = [v for v in bm.verts if v.is_boundary]
    tree = KDTree(len(verts))
    for i, v in enumerate(verts):
        tree.insert(v.co, i)
    tree.balance()
    candidates = {}
    for v in verts:
        matches = [
            verts[i]
            for _, i, _ in tree.find_range(v.co, distance)
            if verts[i] != v and groups[v] == groups[verts[i]]
        ]
        if len(matches) == 1 and not bm.edges.get((v, matches[0])):
            candidates[v] = matches[0]
    return {
        v: w
        for v, w in candidates.items()
        if candidates.get(w) == v and v.index > w.index
    }


def weld(bm, distance):
    groups = components(bm)
    bm.verts.index_update()
    nearby = nearby_pairs(bm, groups, distance) if distance else {}

    def key(v):
        return nearby.get(v, v).index if distance else tuple(v.co)

    pairs = defaultdict(list)
    for edge in bm.edges:
        if edge.is_boundary:
            loop = edge.link_loops[0]
            a, b = loop.vert, loop.link_loop_next.vert
            pairs[tuple(sorted((key(a), key(b))))].append((a, b, edge))
    targets = {}
    for matches in pairs.values():
        if len(matches) != 2:
            continue
        (a, b, e), (d, c, other) = matches
        if (
            groups[a] != groups[c]
            or key(a) != key(c)
            or key(b) != key(d)
            or any(x.seam or not x.smooth for x in (e, other))
        ):
            continue
        for v, w in ((a, c), (b, d)):
            if v != w:
                src, dst = sorted((v, w), key=lambda x: x.index, reverse=True)
                if src in targets and targets[src] != dst:
                    return False
                targets[src] = dst
    if not targets or set(targets).intersection(targets.values()):
        return False
    before = signatures(bm, targets)
    bmesh.ops.weld_verts(bm, targetmap=targets)
    return signatures(bm) == before


def areas(bm):
    result = Counter()
    for face in bm.faces:
        result[face.material_index] += face.calc_area()
    return result


# Allow floating-point roundoff when comparing triangulated surface areas.
AREA_REL_TOL = 1e-5


def dissolve(bm, angle):
    original = areas(bm)
    protected = {
        tuple(v.co)
        for e in bm.edges
        if e.is_boundary
        or not e.smooth
        or e.seam
        or len({f.material_index for f in e.link_faces}) > 1
        for v in e.verts
    }
    bmesh.ops.dissolve_limit(
        bm,
        angle_limit=angle,
        use_dissolve_boundaries=False,
        verts=[v for v in bm.verts if tuple(v.co) not in protected],
        edges=[e for e in bm.edges if e.is_manifold and e.is_contiguous],
        delimit={"MATERIAL", "SHARP", "SEAM"},
    )
    after = areas(bm)
    return (
        protected.issubset({tuple(v.co) for v in bm.verts})
        and original.keys() == after.keys()
        and all(abs(after[k] - a) <= a * AREA_REL_TOL for k, a in original.items())
    )


def clean(mesh, options):
    bm = bmesh.new()
    bm.from_mesh(mesh)
    messages = []
    try:
        problems = defects(bm)
        for step in ("weld", "dissolve"):
            if step == "weld" and not (options.weld_seams and problems[0]):
                continue
            if step == "dissolve" and not (
                options.limited_dissolve and options.angle > 0
            ):
                continue
            trial = bm.copy()
            try:
                if step == "weld":
                    valid = weld(trial, options.merge_distance)
                else:
                    valid = dissolve(trial, options.angle)
                updated = defects(trial)
                if step == "weld":
                    valid &= updated[0] < problems[0]
                if valid and all(a <= b for a, b in zip(updated, problems)):
                    bm, trial = trial, bm
                    problems = updated
                    if step == "weld":
                        messages.append("repaired")
                elif step != "weld":
                    messages.append(step + " skipped")
            except (RuntimeError, ValueError):
                messages.append(step + " skipped")
            finally:
                trial.free()
        if any(problems):
            messages.append("unresolved")
        bm.to_mesh(mesh)
        return messages
    finally:
        bm.free()
