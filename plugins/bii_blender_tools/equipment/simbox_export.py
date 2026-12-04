"""Simbox entity bundle export.

A bundle is a folder that the Simbox library takes as one item (upload the folder "as a bundled
entity"):

    entity.json          id, names, description, model, interfaces
    model.glb            the whole equipment at rest (thumbnail, drag preview)
    parts/<node>.glb     one mesh per node, origin on the node's pivot
    high-rise.json       crane rig (a rig with a crane hook): read by the high-rise kit, which
                         solves its own IK and runs Pick Up / Swing to Position / Drop
    rig/parts.json       other machines: the base kit's multi-part model (hinge / slide), with
    rig/root.glb         the part of the machine that does not move

Simbox's frame is glTF: metres, +Y up, +Z to the model's front, +X to its left. Every node rests
with identity rotation, so each part's mesh is baked in that frame around its pivot, and a joint
axis is the same in the node's frame and the equipment's.

What Simbox does itself replaces the dProB workarounds: a hoist (a prismatic joint above the crane
hook that points down) becomes a Global-axis joint that hangs the hook upright, so a level joint
in between is not needed; a part fitted with fit_follow_aim becomes a tracked part that points at
its target exactly; telescope sections that follow each other stay joints of their own (Simbox
spreads the travel). Other Follow joints, Hold, IK capabilities and the dProB Crane type do not
exist in Simbox.

main() is the headless entry point:
    blender -b --disable-autoexec model.blend --python-expr "from bl_ext.user_default.bii_blender_tools.equipment
        import simbox_export; simbox_export.main()" -- --out <folder> [--root <rig root>]
It exports every rig of the file and writes <folder>/report.json; exit code 0 ok, 1 a rig failed,
2 the file has no rig. --fbx writes the crane FBX (export_fbx) instead of the bundle.
"""

import json
import os
import re
import shutil
import sys

import bpy
import numpy as np
from mathutils import Matrix

from . import ik_chain, rig_export, rig_props
from .rig_props import RigError

# Blender world (after the Forward turn: front +Y, up +Z) -> glTF (+X left, +Y up, +Z front)
G = np.array([[-1.0, 0, 0], [0, 0, 1.0], [0, 1.0, 0]])
# The glTF exporter writes Blender (x, y, z) as (x, z, -y); a mesh baked with Z_TURN @ forward
# turn comes out in the frame above
Z_TURN = Matrix.Rotation(np.pi, 3, "Z")
MESH_TYPES = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
HOIST_VERTICAL = 0.99   # |z| of a hoist's axis: a prismatic joint this close to straight down is the rope
ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z0-9-]+)*$")


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "part"


def bundle_id(root):
    """The bundle's Simbox id: the root's setting, else bii.<root name>."""
    bid = root.bii_rig.simbox_id.strip() or f"bii.{slug(root.name)}"
    if not ID_PATTERN.match(bid):
        raise RigError(f"Simbox id {bid!r}: lowercase dotted segments of a-z, 0-9 and -, such as bii.my-crane")
    return bid


class _Frame:
    """Equipment frame of a rig at rest: Blender world points and vectors in glTF metres."""

    def __init__(self, root):
        self.worlds = {o: Matrix(m.tolist()) for o, m in ik_chain.rest_worlds(root).items()}
        self.origin = self.worlds[root].translation.copy()
        self.k = ik_chain.unit_scale()
        self.turn = rig_props.forward_turn(root)
        self.R = Matrix((G @ np.array(self.turn)).tolist())

    def pivot(self, obj):
        return self.worlds[obj].translation

    def point(self, p):
        return [round(v, 6) for v in self.R @ (p - self.origin) * self.k]

    def vector(self, v):
        return [round(v, 6) for v in (self.R @ v).normalized()]

    def bake(self, pivot):
        """Matrix that moves a Blender world mesh so that the glTF exporter writes it in this
        frame around pivot."""
        return (Z_TURN @ self.turn).to_4x4() @ Matrix.Scale(self.k, 4) @ Matrix.Translation(-pivot)


def _xyz(v):
    return {"X": v[0], "Y": v[1], "Z": v[2]}


def _write_glb(path, objs, bake, worlds):
    """Exports objs (meshes, curves, text, modifiers applied) baked by bake into one .glb, every
    vertex in the glTF frame and every node without transform; returns its triangle count and its
    corner points (glTF frame)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    view_layer = bpy.context.view_layer
    old_selected = [o for o in view_layer.objects if o.select_get()]
    old_active = view_layer.objects.active
    dg = bpy.context.evaluated_depsgraph_get()
    copies = []
    try:
        for o in old_selected:
            o.select_set(False)
        tris, corners = 0, []
        for o in objs:
            mesh = bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True,
                                                   depsgraph=dg)
            m = bake @ worlds[o]
            mesh.transform(m)
            if m.determinant() < 0:
                mesh.flip_normals()
            mesh.calc_loop_triangles()
            tris += len(mesh.loop_triangles)
            corners += [tuple(v.co) for v in mesh.vertices]
            c = bpy.data.objects.new(o.name, mesh)
            bpy.context.scene.collection.objects.link(c)
            c.select_set(True)
            copies.append(c)
        if copies:
            view_layer.objects.active = copies[0]
            result = bpy.ops.export_scene.gltf(
                filepath=path, check_existing=False, export_format="GLB", use_selection=True,
                export_yup=True, export_apply=False, export_animations=False, export_cameras=False,
                export_lights=False, export_extras=False)
            if "FINISHED" not in result:
                raise RigError(f"the glTF export of {os.path.basename(path)} failed")
        else:
            _write_empty_glb(path)
        return tris, [(x, z, -y) for x, y, z in corners]
    finally:
        for c in copies:
            mesh = c.data
            bpy.data.objects.remove(c)
            bpy.data.meshes.remove(mesh)
        for o in old_selected:
            if o.name in view_layer.objects:
                o.select_set(True)
        view_layer.objects.active = old_active


def _write_empty_glb(path):
    """A .glb with one node and no mesh (a part that only carries other parts)."""
    doc = json.dumps({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
                      "nodes": [{"name": "pivot"}]}).encode()
    doc += b" " * (-len(doc) % 4)
    with open(path, "wb") as f:
        f.write(b"glTF" + (2).to_bytes(4, "little") + (12 + 8 + len(doc)).to_bytes(4, "little"))
        f.write(len(doc).to_bytes(4, "little") + b"JSON" + doc)


def _rig(root, frame):
    """The rig as Simbox sees it: nodes (root, joints, crane hook, aim targets), the meshes that
    move with each, the joints, tracked parts and notes about what Simbox does differently."""
    r = root.bii_rig
    objs = rig_props.rig_objects(root)
    hook = r.crane_hook if r.crane_hook in objs else None
    targets = [o.bii_rig.aim_target for o in objs if o.bii_rig.joint_type == "REVOLUTE"
               and o.bii_rig.drive == "FOLLOW" and o.bii_rig.aim_target in objs]
    special = {root, hook, *targets} | {o for o in objs if o.bii_rig.joint_type != "FIXED"}
    ids, nodes, meshes = {}, [], {}
    for o in objs:                                      # parents before children
        if o in special:
            ids[o] = "base" if o is root else slug(o.name)
            n = 2
            while ids[o] in [ids[p] for p in nodes]:
                ids[o] = f"{slug(o.name)}-{n}"
                n += 1
            nodes.append(o)
            meshes[o] = []
        owner = next(p for p in [o] + rig_props.ancestors(o) if p in special)
        if o.type in MESH_TYPES and o.bii_rig.visible:
            meshes[owner].append(o)

    def parent_node(o):
        return next((p for p in rig_props.ancestors(o) if p in special and p in ids), None)

    hoist = None
    if hook is not None:
        for o in [hook] + rig_props.ancestors(hook):
            j = o.bii_rig
            if j.joint_type == "PRISMATIC" and abs(rig_props.world_axis(o).z) > HOIST_VERTICAL:
                hoist = o
                break
    joints, tracked, notes = [], [], []
    for o in nodes:
        j = o.bii_rig
        if j.joint_type == "FIXED":
            continue
        if j.joint_type == "BALL":
            notes.append(f"{o.name}: Simbox has no ball joints; it does not move")
            continue
        leaders = [t.leader for t in j.drive_terms if t.leader is not None]
        if j.drive == "FOLLOW":
            if j.joint_type == "REVOLUTE" and j.aim_target in targets:
                tracked.append({"Id": ids[o], "NodeId": ids[o], "TargetNodeId": ids[j.aim_target],
                                "Axis": _xyz(frame.vector(frame.pivot(j.aim_target) - frame.pivot(o)))})
                continue
            if not (j.joint_type == "PRISMATIC" and leaders
                    and all(p.bii_rig.joint_type == "PRISMATIC" for p in leaders)):
                if hoist is not None and o in rig_props.ancestors(hoist):
                    why = " (the hoist hangs the hook upright)"
                elif j.joint_type == "REVOLUTE":
                    why = " (a cylinder: fit_follow_aim with its target makes it point at the target in Simbox)"
                else:
                    why = ""
                notes.append(f"{o.name} follows {', '.join(p.name for p in leaders) or 'a constant'}: Simbox has "
                             f"no couplings, it stays at rest{why}")
                continue
        lim = rig_props.limits(j)
        revolute = j.joint_type == "REVOLUTE"
        scale = 180 / np.pi if revolute else frame.k
        joints.append({"obj": o, "Id": ids[o], "Type": "Revolute" if revolute else "Prismatic",
                       "NodeId": ids[o], "Axis": frame.vector(rig_props.world_axis(o)),
                       "Min": None if lim is None else round(lim[0] * scale, 4),
                       "Max": None if lim is None else round(lim[1] * scale, 4),
                       "AxisSpace": "Global" if o is hoist else "Local",
                       "MaxSpeed": j.max_speed or None})
    # Toggle Outriggers slides prismatic joints only; a swinging outrigger arm stays at rest
    exported = {j["obj"] for j in joints}
    outriggers = {o for o in nodes if o.bii_rig.outrigger and o.bii_rig.joint_type == "PRISMATIC" and o in exported}
    notes += [f"{o.name}: Simbox's Toggle Outriggers only slides prismatic joints; this one is no outrigger there "
              "and stays at rest" for o in nodes if o.bii_rig.outrigger and o not in outriggers]
    return {"ids": ids, "nodes": nodes, "parent": {o: parent_node(o) for o in nodes}, "meshes": meshes,
            "outriggers": outriggers,
            "joints": joints, "tracked": tracked, "notes": notes, "hook": hook, "hoist": hoist}


def _crane_sidecar(rig, frame):
    ids, parent = rig["ids"], rig["parent"]
    nodes = []
    for o in rig["nodes"]:
        p = parent[o]
        tags = (["outrigger"] if o in rig["outriggers"] else []) + (["hook"] if o is rig["hoist"] else []) + (
            ["end-effector"] if o is rig["hook"] else [])
        nodes.append({"Id": ids[o], "ModelId": rig["model_ids"].get(o), "ParentId": ids[p] if p else None,
                      "LocalPose": {"Position": _xyz(frame.point(frame.pivot(o)) if p is None else
                                                     [a - b for a, b in zip(frame.point(frame.pivot(o)),
                                                                            frame.point(frame.pivot(p)))]),
                                    "Rotation": {"X": 0, "Y": 0, "Z": 0, "W": 1}},
                      "Tags": tags})
    lines = []
    hoist = rig["hoist"]
    if hoist is not None and parent[hoist] is not None:
        # the rope starts where the hoist rests and stays there; the hoist node moves down
        top = f"{ids[hoist]}-top"
        nodes.append({"Id": top, "ModelId": None, "ParentId": ids[parent[hoist]],
                      "LocalPose": {"Position": _xyz([a - b for a, b in zip(frame.point(frame.pivot(hoist)),
                                                                            frame.point(frame.pivot(parent[hoist])))]),
                                    "Rotation": {"X": 0, "Y": 0, "Z": 0, "W": 1}}, "Tags": []})
        # the rope ends at the hook block: the first node with a mesh from the hoist down to the hook
        path = [o for o in [rig["hook"]] + rig_props.ancestors(rig["hook"]) if o in ids]
        path = path[:path.index(hoist) + 1][::-1]
        end = next((o for o in path if rig["model_ids"].get(o)), hoist)
        lines.append({"Id": "rope", "StartNodeId": top, "EndNodeId": ids[end], "DisplayName": "Rope"})
    joints = []
    for j in rig["joints"]:
        d = {k: v for k, v in j.items() if k != "obj" and v is not None}
        d["Axis"] = _xyz(j["Axis"])
        joints.append(d)
    return {"// generated": "BII Tools (blender-tools) Simbox export; re-export from the .blend instead of editing",
            "crane": {"Nodes": nodes, "Joints": joints, "Lines": lines, "TrackedParts": rig["tracked"],
                      "DefaultIkTargetNodeId": rig["ids"][rig["hook"]]}}


def _parts_file(rig, frame, notes):
    ids, parent = rig["ids"], rig["parent"]
    by_obj = {j["obj"]: j for j in rig["joints"]}
    if rig["tracked"]:
        notes.append("Simbox's multi-part models have no tracked parts: the cylinders stay at rest")
    parts = []
    for o in rig["nodes"][1:]:
        p = parent[o]
        part = {"name": ids[o], "modelPath": f"parts/{ids[o]}.glb", "parent": ids[p] if p is not rig["nodes"][0] else None,
                "localPosition": [a - b for a, b in zip(frame.point(frame.pivot(o)), frame.point(frame.pivot(p)))]}
        j = by_obj.get(o)
        if j and j["Type"] == "Revolute":
            lo, hi = (-180.0, 180.0) if j["Min"] is None else (j["Min"], j["Max"])
            if lo > 0 or hi < 0:
                notes.append(f"{o.name}: a Simbox hinge rests inside its limits; {lo:g}..{hi:g} deg widened to include 0")
            part.update(kind="hinge", axis=j["Axis"], minDeg=min(lo, 0.0), maxDeg=max(hi, 0.0))
        elif j:
            lo, hi = j["Min"], j["Max"]
            axis = j["Axis"] if hi >= -lo else [-a for a in j["Axis"]]
            if lo > 0 or hi < 0:
                notes.append(f"{o.name}: a Simbox slide rests inside its limits; {lo:g}..{hi:g} m widened to include 0")
            elif lo < 0 < hi:
                notes.append(f"{o.name}: a Simbox slide moves one way from rest; {lo:g}..{hi:g} m cut to the longer side")
            part.update(kind="slide", axis=axis, rangeMeters=max(hi, -lo))
        parts.append(part)
    return {"frame": "glTF Y-up metres (+Z front, +Y up, +X left); localPosition is parent-local (parent null = the "
                     "model origin); every part rests with identity rotation; 0 deg / 0 m = the pose of model.glb",
            "rootModelPath": "rig/root.glb", "parts": parts}


def export(root, folder):
    """See _export; with the joint preview taken off, so axes and pivots are at rest."""
    root = rig_props.rig_root(root)
    if root is None:
        raise RigError("the object is not part of a rig (no rig root above it)")
    with rig_export._PreviewStash(rig_props.rig_objects(root)):
        return _export(root, folder)


def _export(root, folder):
    """Writes the Simbox bundle of the rig of root into folder/<root name>/ (replacing an earlier
    export there) and returns a report: path, id, kind (crane or machine), joints, triangles and the
    budget of Simbox's model-detail standard, and notes on what Simbox does differently."""
    bid = bundle_id(root)
    frame = _Frame(root)
    rig = _rig(root, frame)
    crane = rig["hook"] is not None
    notes = rig["notes"]
    path = os.path.join(bpy.path.abspath(folder), rig_export._safe_name(root.name))
    if os.path.exists(path):
        if not os.path.isfile(os.path.join(path, "entity.json")):
            raise RigError(f"{path} exists and is no bundle; choose another folder")
        shutil.rmtree(path)
    os.makedirs(path)

    everything = [o for ms in rig["meshes"].values() for o in ms]
    if not everything:
        raise RigError("the rig has no visible mesh")
    tris, corners = _write_glb(os.path.join(path, "model.glb"), everything, frame.bake(frame.origin), frame.worlds)
    rig["model_ids"] = {}
    for o in rig["nodes"]:
        ms = rig["meshes"][o]
        if o is root and not crane:
            if ms:
                _write_glb(os.path.join(path, "rig", "root.glb"), ms, frame.bake(frame.pivot(o)), frame.worlds)
            continue
        if ms or not crane:
            _write_glb(os.path.join(path, "parts", f"{rig['ids'][o]}.glb"), ms, frame.bake(frame.pivot(o)),
                       frame.worlds)
            if ms:
                rig["model_ids"][o] = f"{bid}-{rig['ids'][o]}"
    if crane:
        with open(os.path.join(path, "high-rise.json"), "w", encoding="utf-8") as f:
            json.dump(_crane_sidecar(rig, frame), f, indent=1)
    else:
        parts = _parts_file(rig, frame, notes)
        if not any(rig["meshes"][root]):
            del parts["rootModelPath"]
        os.makedirs(os.path.join(path, "rig"), exist_ok=True)
        with open(os.path.join(path, "rig", "parts.json"), "w", encoding="utf-8") as f:
            json.dump(parts, f, indent=1)

    description = root.bii_rig.asset_description.replace("\\n", "\n") or root.name
    entity = {"version": 1, "id": bid, "displayName": {"en": root.name, "de": root.name},
              "description": {"en": description, "de": description},
              "model": {"assetPath": "model.glb", "modelId": bid},
              "interfaces": ["high-rise.Crane"] if crane else ["base.Prop"]}
    with open(os.path.join(path, "entity.json"), "w", encoding="utf-8") as f:
        json.dump(entity, f, indent=1, ensure_ascii=False)

    # model-detail standard, level Standard: 20000 + 2500 x A triangles (A: bounding box surface, m2)
    c = np.array(corners)
    dx, dy, dz = c.max(0) - c.min(0)
    budget = int(20000 + 2500 * 2 * (dx * dy + dy * dz + dz * dx))
    if tris > budget:
        notes.append(f"{tris} triangles, more than Simbox's standard budget of {budget} for this size: reduce "
                     "the moving parts by hand (automatic reduction suits static models only)")
    sizes = {os.path.relpath(os.path.join(d, f), path).replace("\\", "/"): os.path.getsize(os.path.join(d, f))
             for d, _, fs in os.walk(path) for f in fs if f.endswith(".glb")}
    notes += [f"{f}: {s / 1e6:.1f} MB, more than Simbox's 25 MB per model" for f, s in sizes.items() if s > 25e6]
    return {"path": path, "id": bid, "kind": "crane" if crane else "machine",
            "nodes": len(rig["nodes"]), "joints": [j["Id"] for j in rig["joints"]],
            "tracked_parts": [t["Id"] for t in rig["tracked"]], "hoist": rig["hoist"].name if rig["hoist"] else None,
            "triangles": tris, "triangle_budget": budget, "glb_bytes": sizes, "notes": notes}


def export_fbx(root, folder):
    """See _export_fbx; with the joint preview taken off, so axes and pivots are at rest."""
    root = rig_props.rig_root(root)
    if root is None:
        raise RigError("the object is not part of a rig (no rig root above it)")
    with rig_export._PreviewStash(rig_props.rig_objects(root)):
        return _export_fbx(root, folder)


def _export_fbx(root, folder):
    """Writes the crane rig of root as one binary FBX for Simbox's crane FBX flow (high-rise kit,
    crane FBX import): folder/<root name> crane.fbx. Upload it into a project and drop it on the
    viewport (or pick it in Spawn Crane); Simbox builds a crane bundle from it. Needs a crane hook.

    Every node is an FBX model in the bundle's frame (identity rotation, position relative to its
    parent, meshes around its pivot), its rig in simbox.* custom properties. The FBX flow knows no
    joint speeds, outriggers and description: those only travel in the bundle. Returns a report."""
    frame = _Frame(root)
    rig = _rig(root, frame)
    if rig["hook"] is None:
        raise RigError("the Simbox crane FBX needs a crane hook (set_crane_hook)")
    rig["model_ids"] = {o: "mesh" for o in rig["nodes"] if rig["meshes"][o]}
    crane = _crane_sidecar(rig, frame)["crane"]
    name = rig_export._safe_name(root.name)
    if "crane" not in name.lower():
        name += " crane"          # Simbox routes a dropped .fbx to its crane import by the name
    path = os.path.join(bpy.path.abspath(folder), name + ".fbx")
    os.makedirs(os.path.dirname(path), exist_ok=True)

    by_id = {rig["ids"][o]: o for o in rig["nodes"]}
    props = {n["Id"]: {} for n in crane["Nodes"]}
    for j in crane["Joints"]:
        a = j["Axis"]
        props[j["NodeId"]].update({"joint.type": j["Type"], "joint.id": j["Id"], "joint.axis": f"{a['X']},{a['Y']},{a['Z']}",
                                   "joint.axisSpace": j["AxisSpace"]})
        props[j["NodeId"]].update({f"joint.{k.lower()}": str(j[k]) for k in ("Min", "Max") if k in j})
    for line in crane["Lines"]:
        for end in ("StartNodeId", "EndNodeId"):
            props[line[end]].update({"line.id": line["Id"], "line.displayName": line["DisplayName"]})
    props[crane["DefaultIkTargetNodeId"]]["ik.target"] = "true"

    dg = bpy.context.evaluated_depsgraph_get()
    view_layer = bpy.context.view_layer
    old_selected = [o for o in view_layer.objects if o.select_get()]
    old_active = view_layer.objects.active
    made, created, meshes, tris = {}, [], [], 0
    try:
        for o in old_selected:
            o.select_set(False)
        for n in crane["Nodes"]:                      # parents before children
            o = by_id.get(n["Id"])
            parts = []
            for src in (rig["meshes"][o] if o is not None else ()):
                mesh = bpy.data.meshes.new_from_object(src.evaluated_get(dg), preserve_all_data_layers=True,
                                                       depsgraph=dg)
                m = frame.R.to_4x4() @ Matrix.Scale(frame.k, 4) @ Matrix.Translation(-frame.pivot(o)) @ frame.worlds[src]
                mesh.transform(m)
                if m.determinant() < 0:
                    mesh.flip_normals()
                tris += sum(len(p.vertices) - 2 for p in mesh.polygons)
                meshes.append(mesh)
                part = bpy.data.objects.new(n["Id"], mesh)
                bpy.context.scene.collection.objects.link(part)
                parts.append(part)
                created.append(part)
            if len(parts) > 1:
                with bpy.context.temp_override(active_object=parts[0], object=parts[0],
                                               selected_editable_objects=parts, selected_objects=parts):
                    bpy.ops.object.join()
            ob = parts[0] if parts else bpy.data.objects.new(n["Id"], None)
            if not parts:
                bpy.context.scene.collection.objects.link(ob)
                created.append(ob)
            if n["ParentId"]:
                ob.parent = made[n["ParentId"]]
            ob.location = [n["LocalPose"]["Position"][k] for k in "XYZ"]
            for k, v in props[n["Id"]].items():
                ob["simbox." + k] = v
            made[n["Id"]] = ob
        for t in crane["TrackedParts"]:
            a = t["Axis"]
            made[t["NodeId"]]["simbox.track.target"] = made[t["TargetNodeId"]].name
            made[t["NodeId"]]["simbox.track.axis"] = f"{a['X']},{a['Y']},{a['Z']}"
        view_layer.update()
        for ob in made.values():
            ob.select_set(True)
        view_layer.objects.active = made[crane["Nodes"][0]["Id"]]
        # identity axes and the unit scale applied: Simbox reads the coordinates as written,
        # glTF frame in meters, with no root rotation or scale (Simbox drops node scale)
        result = bpy.ops.export_scene.fbx(
            filepath=path, check_existing=False, use_selection=True, object_types={"EMPTY", "MESH"},
            axis_forward="Y", axis_up="Z", apply_unit_scale=True, apply_scale_options="FBX_SCALE_UNITS",
            bake_space_transform=False, global_scale=1.0, use_mesh_modifiers=False, mesh_smooth_type="FACE",
            use_custom_props=True, add_leaf_bones=False, bake_anim=False, path_mode="COPY", embed_textures=True)
        if "FINISHED" not in result:
            raise RigError("the FBX export failed")
    finally:
        for ob in created:
            try:
                bpy.data.objects.remove(ob)
            except ReferenceError:              # joined into another part
                pass
        for mesh in meshes:
            if mesh.name in bpy.data.meshes and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        for o in old_selected:
            if o.name in view_layer.objects:
                o.select_set(True)
        view_layer.objects.active = old_active
    notes = rig["notes"] + ["the FBX carries no joint speeds, outriggers or description: Simbox's FBX flow does "
                            "not read them (they travel in the bundle export only)"]
    return {"path": path, "nodes": len(crane["Nodes"]), "joints": [j["Id"] for j in crane["Joints"]],
            "tracked_parts": [t["Id"] for t in crane["TrackedParts"]], "lines": len(crane["Lines"]),
            "triangles": tris, "notes": notes}


def _addon_version():
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "blender_manifest.toml"),
                  encoding="utf-8") as f:
            return re.search(r'^version\s*=\s*"([^"]+)"', f.read(), re.M).group(1)
    except (OSError, AttributeError):
        return None


def main(argv=None):
    """Headless entry point (see the module docstring): exports every rig of the open file."""
    argv = argv if argv is not None else (sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    args = dict(zip([a for a in argv if a != "--fbx"][::2], [a for a in argv if a != "--fbx"][1::2]))
    out = args.get("--out")
    if not out:
        print("simbox_export: --out <folder> is required", file=sys.stderr)
        sys.exit(2)
    roots = [o for o in rig_props.rig_roots() if args.get("--root") in (None, o.name)]
    report = {"blend": bpy.data.filepath, "addon_version": _addon_version(), "bundles": []}
    code = 0 if roots else 2
    for root in roots:
        try:
            report["bundles"].append(export_fbx(root, out) if "--fbx" in argv else export(root, out))
        except (RigError, OSError) as e:
            report["bundles"].append({"root": root.name, "error": str(e)})
            code = 1
    if not roots:
        report["error"] = "the file has no rig (no object is a rig root)"
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, ensure_ascii=False)
    print(json.dumps(report, indent=1, ensure_ascii=False))
    sys.exit(code)
