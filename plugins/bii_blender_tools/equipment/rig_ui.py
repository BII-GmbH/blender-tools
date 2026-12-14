"""Sidebar panels (View3D > Sidebar > BII Equipment), operators and File > Export entry."""

import math
import os

import bpy
from bpy_extras.io_utils import ExportHelper

from . import ik_chain, ik_mode, rig_api, rig_export, rig_nodes, rig_props, simbox_export
from .rig_props import RigError

CATEGORY = "BII Equipment"


def _root(context):
    """The rig of the active object; for a generator, the rig it builds."""
    o = context.object
    root = rig_props.rig_root(o)
    if root is None and rig_nodes.is_generator(o):
        root = rig_nodes.root_of(o)
    return root


def _synced(context):
    """_root, brought up to date with its generator first (raises RigError)."""
    root = _root(context)
    if root is not None and root.bii_rig.generator is not None:
        root = rig_nodes.sync(root.bii_rig.generator)
    return root


# ------------------------------------------------------------------ operators

class BII_RIG_OT_make_root(bpy.types.Operator):
    bl_idname = "bii_rig.make_root"
    bl_label = "Make Rig"
    bl_description = ("The active object and its children become a dProB equipment. "
                      "Its origin becomes the equipment's origin")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and _root(context) is None

    def execute(self, context):
        try:
            rig_api.make_rig(context.object)
        except RigError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


def _generator(context):
    """The generator of the active object's rig, or the active object if it is one."""
    o = context.object
    root = _root(context)
    if root is not None:
        return root.bii_rig.generator
    return o if rig_nodes.is_generator(o) else None


class BII_RIG_OT_add_part_group(bpy.types.Operator):
    bl_idname = "bii_rig.add_part_group"
    bl_label = "Add BII Part Node Group"
    bl_description = ("Adds the node group BII Part to the file (Add > Group in the Geometry Nodes editor): "
                      "a part of a rig built from Geometry Nodes")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        rig_api.part_node_group()
        return {"FINISHED"}


class BII_RIG_OT_remove_root(bpy.types.Operator):
    bl_idname = "bii_rig.remove_root"
    bl_label = "Remove Rig"
    bl_description = "The object is no rig root any more. The joint settings stay on the objects"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        root = _root(context)
        return root is not None and root.bii_rig.generator is None

    def execute(self, context):
        rig_api.remove_rig(_root(context))
        return {"FINISHED"}


class BII_RIG_OT_select(bpy.types.Operator):
    bl_idname = "bii_rig.select"
    bl_label = "Select"
    bl_description = "Select this part"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()

    def execute(self, context):
        obj = bpy.data.objects.get(self.name)
        if obj is None or obj.name not in context.view_layer.objects:
            return {"CANCELLED"}
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


class BII_RIG_OT_pivot_to_cursor(bpy.types.Operator):
    bl_idname = "bii_rig.pivot_to_cursor"
    bl_label = "Pivot to 3D Cursor"
    bl_description = ("Moves the active object's origin (the joint's pivot) to the 3D cursor. "
                      "Its geometry and children stay in place")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.mode == "OBJECT"

    def execute(self, context):
        rig_api.set_pivot(context.object, context.scene.cursor.location)
        return {"FINISHED"}


class BII_RIG_OT_align_to_equipment(bpy.types.Operator):
    bl_idname = "bii_rig.align_to_equipment"
    bl_label = "Align with Equipment Axes"
    bl_description = ("Turns this fixed part so its frame in dProB has the equipment's axes at rest (up as "
                      "up, forward to the model's front): rotations given to its IK capability, as Lift and "
                      "Deliver give them, then have up as up. Children stay in place")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.object
        return (o is not None and context.mode == "OBJECT" and o.bii_rig.joint_type == "FIXED"
                and rig_props.rig_root(o) is not None)

    def execute(self, context):
        try:
            angle = rig_api.align_to_equipment(context.object)
        except RigError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Turned {angle:.1f} degrees")
        return {"FINISHED"}


class BII_RIG_OT_copy_joint(bpy.types.Operator):
    bl_idname = "bii_rig.copy_joint"
    bl_label = "Copy Joint to Selected"
    bl_description = "Gives the selected objects the active object's joint type, axis and limits"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and len(context.selected_objects) > 1

    def execute(self, context):
        src = context.object.bii_rig
        keys = ("joint_type", "axis", "custom_axis", "use_limits", "angle_min", "angle_max",
                "length_min", "length_max")
        for o in context.selected_objects:
            if o is context.object or rig_props.rig_root(o) is None or o.bii_rig.generator is not None:
                continue
            for k in keys:
                setattr(o.bii_rig, k, getattr(src, k))
        return {"FINISHED"}


class BII_RIG_OT_follow_add(bpy.types.Operator):
    bl_idname = "bii_rig.follow_add"
    bl_label = "Add Leader"
    bl_description = "This joint also follows another joint (factor x its value)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.bii_rig.joint_type in ("REVOLUTE", "PRISMATIC")

    def execute(self, context):
        j = context.object.bii_rig
        t = j.drive_terms.add()
        # a selected joint of the same type is the likely leader
        for o in context.selected_objects:
            if o is not context.object and o.bii_rig.joint_type == j.joint_type:
                t.leader = o
                break
        j.drive = "FOLLOW"
        return {"FINISHED"}


class BII_RIG_OT_follow_remove(bpy.types.Operator):
    bl_idname = "bii_rig.follow_remove"
    bl_label = "Remove Leader"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        j = context.object.bii_rig
        if 0 <= self.index < len(j.drive_terms):
            j.drive_terms.remove(self.index)
            rig_props.update_followers(rig_props.rig_root(context.object))
        return {"FINISHED"}


def _export(op, context, path):
    try:
        res = rig_export.export(_synced(context), path)
    except RigError as e:
        op.report({"ERROR"}, str(e))
        return {"CANCELLED"}
    msg = f"Wrote {os.path.basename(res['path'])}: {res['elements']} parts, {len(res['joints'])} joints"
    op.report({"INFO"}, msg)
    for w in res["warnings"]:
        op.report({"WARNING"}, w)
    return {"FINISHED"}


class BII_RIG_OT_export_simbox(bpy.types.Operator):
    bl_idname = "bii_rig.export_simbox"
    bl_label = "Export Simbox Bundle"
    bl_description = ("Writes the rig as a Simbox entity bundle folder into the chosen folder; upload that folder "
                      "to the Simbox library as a bundled entity")

    directory: bpy.props.StringProperty(subtype="DIR_PATH")
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _root(context) is not None

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        try:
            res = simbox_export.export(_synced(context), self.directory)
        except (RigError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Wrote {res['path']}: {res['kind']}, {res['nodes']} parts, {len(res['joints'])} joints, "
                              f"{res['triangles']} triangles")
        for n in res["notes"]:
            self.report({"WARNING"}, n)
        return {"FINISHED"}


class BII_RIG_OT_export_simbox_fbx(bpy.types.Operator):
    bl_idname = "bii_rig.export_simbox_fbx"
    bl_label = "Export Simbox Crane FBX"
    bl_description = ("Writes the crane rig as one FBX for Simbox's crane import: upload it into a Simbox project "
                      "and drop it on the viewport (needs a crane hook)")

    directory: bpy.props.StringProperty(subtype="DIR_PATH")
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        root = _root(context)
        return root is not None and root.bii_rig.crane_hook is not None

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        try:
            res = simbox_export.export_fbx(_synced(context), self.directory)
        except (RigError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Wrote {res['path']}: {res['nodes']} parts, {len(res['joints'])} joints")
        for n in res["notes"]:
            self.report({"WARNING"}, n)
        return {"FINISHED"}


class BII_RIG_OT_export(bpy.types.Operator):
    bl_idname = "bii_rig.export"
    bl_label = "Export"
    bl_description = "Writes the rig to its .dequip file (asks for a file the first time)"

    @classmethod
    def poll(cls, context):
        return _root(context) is not None

    def invoke(self, context, event):
        root = _root(context)
        if not root.bii_rig.export_path:
            return bpy.ops.bii_rig.export_as("INVOKE_DEFAULT")
        return self.execute(context)

    def execute(self, context):
        return _export(self, context, None)


class BII_RIG_OT_export_as(bpy.types.Operator, ExportHelper):
    bl_idname = "bii_rig.export_as"
    bl_label = "Export dProB Equipment"
    bl_description = "Writes the rig of the active object as a dProB scriptable equipment (.dequip)"

    filename_ext = ".dequip"
    filter_glob: bpy.props.StringProperty(default="*.dequip", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _root(context) is not None

    def invoke(self, context, event):
        root = _root(context)
        r = root.bii_rig
        self.filepath = bpy.path.abspath(r.export_path) if r.export_path else (
            os.path.join(os.path.dirname(bpy.data.filepath), bpy.path.clean_name(root.name) + ".dequip")
            if bpy.data.filepath else bpy.path.clean_name(root.name) + ".dequip")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        return _export(self, context, self.filepath)


class BII_RIG_OT_check(bpy.types.Operator):
    bl_idname = "bii_rig.check"
    bl_label = "Check File"
    bl_description = ("Compares the written .dequip with the Blender preview: random joint values, "
                      "evaluated as dProB does")

    @classmethod
    def poll(cls, context):
        root = _root(context)
        return root is not None and os.path.isfile(bpy.path.abspath(root.bii_rig.export_path))

    def execute(self, context):
        try:
            res = rig_export.check(_synced(context))
        except (RigError, ValueError, KeyError) as e:
            self.report({"ERROR"}, f"Check failed: {e}")
            return {"CANCELLED"}
        if res["max_error"] < 1e-4:
            self.report({"INFO"}, f"File matches the preview (deviation {res['max_error'] * 1000:.3f} mm)")
        else:
            self.report({"WARNING"}, f"File differs from the preview by {res['max_error']:.4f} m at "
                                     f"{res['worst']}; export again")
        return {"FINISHED"}


# ------------------------------------------------------------------ panels

def _value_prop(j):
    return {"REVOLUTE": "preview_angle", "PRISMATIC": "preview_length", "BALL": "preview_ball"}.get(j.joint_type)


def _value_text(j):
    """The joint's preview value as text, in the scene's units."""
    if j.joint_type == "REVOLUTE":
        return f"{math.degrees(j.preview_angle):.1f}°"
    us = bpy.context.scene.unit_settings
    return bpy.utils.units.to_string(us.system, "LENGTH", j.preview_length * us.scale_length, precision=3)


def _draw_value(layout, j, text=None):
    """A limited joint: a slider over its whole limit range, labeled with the value. Otherwise
    the value field."""
    if rig_props.limits(j) is not None:
        layout.prop(j, "preview_position", text=_value_text(j) if text is None else f"{text}: {_value_text(j)}",
                    slider=True)
    else:
        layout.prop(j, _value_prop(j), text="" if text is None else text)


class VIEW3D_PT_bii_rig(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_label = "Equipment Rig"

    def draw(self, context):
        layout = self.layout
        root = _root(context)
        gen = _generator(context)
        error = rig_nodes.sync_error(gen) if gen is not None else None
        if root is None:
            if gen is not None:
                layout.label(text=error or "Generator: its rig is built from its nodes.",
                             icon="ERROR" if error else "INFO")
            else:
                layout.label(text="Select the top object of the equipment.", icon="INFO")
                layout.operator("bii_rig.make_root", icon="ARMATURE_DATA")
            layout.operator("bii_rig.add_part_group", icon="NODETREE")
            return
        r = root.bii_rig
        row = layout.row(align=True)
        row.operator("bii_rig.select", text=root.name, icon="OUTLINER_OB_EMPTY" if root.type == "EMPTY"
                     else "OBJECT_DATA").name = root.name
        if r.generator is None:
            row.operator("bii_rig.remove_root", text="", icon="X")
        joints = rig_props.joints(root)
        layout.label(text=f"{len(rig_props.rig_objects(root))} parts, {len(joints)} joints")
        if r.generator is not None:
            layout.operator("bii_rig.select", text=r.generator.name, icon="GEOMETRY_NODES").name = r.generator.name
            if error:
                col = layout.column()
                col.alert = True
                col.label(text="Not updated: " + error, icon="ERROR")
        layout.prop(r, "forward")
        layout.prop(r, "show_axes")
        if not joints:
            layout.label(text="Give parts a joint in the Joint panel.", icon="INFO")
            return
        col = layout.column(align=True)
        for o in joints:
            j = o.bii_rig
            row = col.row(align=True)
            icon = next(i[3] for i in rig_props.JOINT_ITEMS if i[0] == j.joint_type)
            sub = row.row(align=True)
            sub.scale_x = 0.9
            sub.operator("bii_rig.select", text=o.name, icon=icon, depress=o == context.object).name = o.name
            prop = _value_prop(j)
            if j.joint_type == "BALL":
                row.prop(j, prop, text="")
            else:
                sub = row.row(align=True)
                sub.enabled = j.drive != "FOLLOW"
                _draw_value(sub, j)
                if j.drive != "FREE":
                    row.label(text="", icon="LINKED" if j.drive == "FOLLOW" else "LOCKED")
        row = layout.row(align=True)
        row.operator("bii_rig.sweep", icon="PLAY")
        row.operator("bii_rig.reset_preview", icon="LOOP_BACK")


class VIEW3D_PT_bii_rig_joint(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_label = "Joint"

    @classmethod
    def poll(cls, context):
        return rig_props.rig_root(context.object) is not None

    def draw(self, context):
        layout = self.layout
        obj = context.object
        j = obj.bii_rig
        layout.label(text=obj.name, icon="OBJECT_DATA")
        owned = layout.column()
        if j.generator is not None:
            owned.label(text=f"Set by the nodes of {j.generator.name}", icon="GEOMETRY_NODES")
            owned.enabled = False
        owned.prop(j, "joint_type", text="")
        if j.joint_type in ("REVOLUTE", "PRISMATIC"):
            owned.prop(j, "axis", expand=True)
            if j.axis == "CUSTOM":
                owned.prop(j, "custom_axis", text="")
        col = owned.column(align=True)
        if j.joint_type == "REVOLUTE":
            col.prop(j, "use_limits")
            if j.use_limits:
                row = col.row(align=True)
                row.prop(j, "angle_min")
                row.prop(j, "angle_max")
        elif j.joint_type == "PRISMATIC":
            row = col.row(align=True)
            row.prop(j, "length_min")
            row.prop(j, "length_max")
        prop = _value_prop(j)
        if prop:
            col = layout.column(align=True)
            col.enabled = j.drive != "FOLLOW" or j.joint_type == "BALL"
            if j.joint_type == "BALL":
                col.prop(j, prop, text="Preview")
            else:
                if rig_props.limits(j) is not None:
                    _draw_value(col, j, text="Preview")
                col.prop(j, prop, text="Value")
        if j.joint_type in ("REVOLUTE", "PRISMATIC"):
            row = layout.row(align=True)
            row.enabled = j.generator is None
            row.prop(j, "max_speed", text="Simbox Speed")
            row.prop(j, "outrigger", toggle=True)
            box = layout.box()
            box.prop(j, "drive")
            if j.drive == "FOLLOW":
                col = box.column(align=True)
                for i, t in enumerate(j.drive_terms):
                    row = col.row(align=True)
                    row.prop(t, "factor", text="")
                    row.label(text="×")
                    row.prop(t, "leader", text="")
                    row.operator("bii_rig.follow_remove", text="", icon="X").index = i
                row = box.row(align=True)
                row.operator("bii_rig.follow_add", icon="ADD")
                row.prop(j, "drive_offset_angle" if j.joint_type == "REVOLUTE" else "drive_offset_length")
                for e in rig_props.drive_problems(obj):
                    box.label(text=e, icon="ERROR")
                if not j.drive_terms:
                    box.label(text="No leader: the joint stays at the offset", icon="INFO")
            elif j.drive == "HOLD":
                box.label(text="IK capabilities do not move it", icon="INFO")
        if j.joint_type != "FIXED" and j.generator is None:
            row = layout.row(align=True)
            row.operator("bii_rig.pivot_to_cursor", icon="PIVOT_CURSOR")
            row.operator("bii_rig.copy_joint", text="", icon="COPYDOWN")
            if not (j.preview_owned or rig_props._deltas_clean(obj)):
                layout.label(text="Uses delta transforms: preview off", icon="ERROR")
        col = layout.column(heading="dProB")
        col.enabled = j.generator is None
        col.prop(j, "visible")
        col.prop(j, "attachment_point")


class VIEW3D_PT_bii_rig_ik(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_label = "Inverse Kinematics"

    @classmethod
    def poll(cls, context):
        return rig_props.rig_root(context.object) is not None

    def draw_header(self, context):
        j = context.object.bii_rig
        self.layout.enabled = j.generator is None
        self.layout.prop(j, "ik_target", text="")

    def draw(self, context):
        layout = self.layout
        obj = context.object
        j = obj.bii_rig
        active = ik_mode.session is not None
        if ik_chain.end_joint(obj)[0] is None:
            layout.label(text="No joint above this part moves it", icon="INFO")
            return
        col = layout.column()
        col.active = j.ik_target
        col.prop(j, "ik_name")
        col.prop(j, "ik_description")
        col.prop(j, "ik_root")
        row = col.row(align=True)
        sub = row.row(align=True)
        sub.enabled = j.generator is None
        sub.prop(j, "ik_iterations")
        row.prop(j, "ik_loops")
        col.prop(j, "ik_orientation_weight")
        col.prop(j, "ik_seed_margin")
        col.prop(j, "ik_path_previews")
        col.prop(j, "ik_global_destination")
        row = col.row(align=True)
        row.prop(j, "ik_use_max_distance")
        sub = row.row(align=True)
        sub.active = j.ik_use_max_distance
        sub.prop(j, "ik_max_distance", text="")
        if j.joint_type == "FIXED" and j.generator is None:
            col.operator("bii_rig.align_to_equipment", icon="ORIENTATION_GLOBAL")
        row = layout.row()
        row.scale_y = 1.3
        row.operator("bii_rig.ik_preview", text="End IK Preview" if active else "IK Preview",
                     icon="CANCEL" if active else "CON_KINEMATIC", depress=active)
        if active:
            s = ik_mode.session
            box = layout.box()
            if s.error:
                box.label(text=s.error, icon="ERROR")
            elif s.last is not None:
                _, pos_err, rot_err, secs = s.last
                box.label(text=f"Off by {pos_err * 1000:.1f} mm, {rot_err:.2f}°  ({secs * 1000:.0f} ms)")
            (x, y, z), (qx, qy, qz, qw) = s.destination()
            box.label(text="Destination (dProB, relative to the equipment):")
            box.label(text=f"Position  {x:.3f}  {y:.3f}  {z:.3f} m")
            box.label(text=f"Rotation  {qx:.4f}  {qy:.4f}  {qz:.4f}  {qw:.4f}")


class VIEW3D_PT_bii_rig_export(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_label = "Export"

    @classmethod
    def poll(cls, context):
        return _root(context) is not None

    def draw(self, context):
        layout = self.layout
        root = _root(context)
        r = root.bii_rig
        layout.prop(r, "export_path", text="")
        layout.prop(r, "asset_description")
        row = layout.row()
        row.enabled = r.generator is None
        row.prop(r, "crane_hook", icon="CON_KINEMATIC")
        if r.crane_hook is not None:
            layout.label(text="Exports as Crane: Move Arm, Lift, Deliver", icon="INFO")
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator("bii_rig.export", icon="EXPORT")
        row.operator("bii_rig.check", text="", icon="CHECKMARK")
        box = layout.box()
        box.label(text="Simbox")
        box.prop(r, "simbox_id")
        row = box.row(align=True)
        row.operator("bii_rig.export_simbox", text="Bundle", icon="EXPORT")
        row.operator("bii_rig.export_simbox_fbx", text="Crane FBX", icon="EXPORT")
        for severity, text in rig_export.problems(root)[:8]:
            layout.label(text=text, icon="ERROR" if severity == "ERROR" else "INFO")


def menu_export(self, context):
    self.layout.operator(BII_RIG_OT_export_as.bl_idname, text="dProB Equipment (.dequip)")
    self.layout.operator(BII_RIG_OT_export_simbox.bl_idname, text="Simbox Bundle (folder)")


classes = (
    BII_RIG_OT_make_root, BII_RIG_OT_add_part_group, BII_RIG_OT_remove_root,
    BII_RIG_OT_select, BII_RIG_OT_pivot_to_cursor,
    BII_RIG_OT_align_to_equipment, BII_RIG_OT_copy_joint, BII_RIG_OT_follow_add, BII_RIG_OT_follow_remove,
    BII_RIG_OT_export, BII_RIG_OT_export_as, BII_RIG_OT_export_simbox, BII_RIG_OT_export_simbox_fbx,
    BII_RIG_OT_check,
    VIEW3D_PT_bii_rig, VIEW3D_PT_bii_rig_joint, VIEW3D_PT_bii_rig_ik, VIEW3D_PT_bii_rig_export,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.TOPBAR_MT_file_export.append(menu_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
