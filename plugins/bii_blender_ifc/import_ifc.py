# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
import traceback
import numpy as np
from collections import Counter
from math import radians
from pathlib import Path
from bpy_extras.io_utils import ImportHelper
from bpy.props import BoolProperty, FloatProperty, StringProperty
from mathutils import Matrix
from .mesh import add_mesh


# Warn when kilometre-scale offsets can lose millimetre precision in Blender.
PRECISION_WARNING_METRES = 10_000


class ImportIFC(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.bii_ifc"
    bl_label = "Import IFC"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".ifc"
    filter_glob: StringProperty(default="*.ifc", options={"HIDDEN"})
    near_origin: BoolProperty(
        name="Place at World Origin",
        default=True,
        description="Place the parent Empty at (0, 0, 0) while preserving relative mesh positions",
    )
    center_origins: BoolProperty(
        name="Center Mesh Origins",
        default=True,
        description="Place pivots at local bounds centers while keeping geometry in place",
    )
    weld_seams: BoolProperty(
        name="Merge by Distance",
        default=True,
        description="Join matching open edges within each connected mesh",
    )
    merge_distance: FloatProperty(
        name="Merge Distance",
        subtype="DISTANCE",
        unit="LENGTH",
        default=0.0,
        min=0.0,
        precision=6,
        description="Maximum separation between matching boundary vertices. Zero requires exact matches",
    )
    limited_dissolve: BoolProperty(name="Limited Dissolve", default=True)
    angle: FloatProperty(
        name="Angle Limit",
        subtype="ANGLE",
        default=radians(0.1),
        min=0,
        max=radians(90),
        precision=3,
    )
    import_materials: BoolProperty(
        name="Import Materials",
        default=True,
        description="Use opaque IFC surface colors for the viewport and shader",
    )

    def draw(self, context):
        layout = self.layout
        layout.label(text="Object")
        layout.prop(self, "near_origin")
        layout.prop(self, "center_origins")
        layout.label(text="Geometry")
        layout.prop(self, "weld_seams")
        row = layout.row()
        row.enabled = self.weld_seams
        row.prop(self, "merge_distance")
        layout.prop(self, "limited_dissolve")
        row = layout.row()
        row.enabled = self.limited_dissolve
        row.prop(self, "angle")
        layout.label(text="Materials")
        layout.prop(self, "import_materials")

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        path = Path(self.filepath)
        wm = context.window_manager
        units = context.scene.unit_settings
        scale = units.scale_length if units.system != "NONE" else 1.0
        counts = Counter()
        skipped = Counter()
        cache = {}
        objects = []
        parent = None
        collection = context.collection
        if collection is None or not collection.is_editable:
            collection = context.scene.collection
        wm.progress_begin(0, 100)
        try:
            from .reader import read

            for data in read(
                str(path), counts, skipped, wm.progress_update, self.import_materials
            ):
                try:
                    obj, transform, world, messages = add_mesh(data, scale, self, cache)
                except (RuntimeError, ValueError, TypeError):
                    traceback.print_exc()
                    counts["failed"] += 1
                    continue
                objects.append((obj, transform, world))
                counts.update(messages)
                if messages:
                    print("BII IFC", obj.name, ", ".join(messages))
            if not objects:
                classes = ", ".join(f"{kind} ({n})" for kind, n in skipped.most_common())
                raise ValueError(
                    f"No physical meshes found ({counts['skipped']} skipped, {counts['failed']} failed)"
                    + (f". Skipped classes: {classes}" if classes else "")
                )
            extents = np.array([pair for _, _, pair in objects])
            center = (extents[:, 0].min(axis=0) + extents[:, 1].max(axis=0)) * 0.5
            parent = bpy.data.objects.new(path.stem, None)
            if not self.near_origin:
                parent.location = center.tolist()
            else:
                print("BII IFC world offset in scene units", center.tolist())
            collection.objects.link(parent)
            for obj, transform, _ in objects:
                obj.parent = parent
                transform[:3, 3] -= center
                obj.matrix_basis = Matrix(transform.tolist())
                collection.objects.link(obj)
            context.view_layer.update()
            if parent.visible_get():
                for obj in context.selected_objects:
                    obj.select_set(False)
                parent.select_set(True)
                context.view_layer.objects.active = parent
        except Exception as error:
            traceback.print_exc()
            for obj, _, _ in objects:
                mesh = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                bpy.data.meshes.remove(mesh)
            if parent is not None:
                bpy.data.objects.remove(parent, do_unlink=True)
            self.report({"ERROR"}, f"IFC import failed — {error}")
            return {"CANCELLED"}
        finally:
            for mat in cache.values():
                if not mat.users:
                    bpy.data.materials.remove(mat)
            wm.progress_end()
        summary = f"Imported {len(objects)} meshes"
        for key in (
            "skipped",
            "failed",
            "repaired",
            "unresolved",
            "style_errors",
            "dissolve skipped",
            "weld skipped",
        ):
            if counts[key]:
                summary += f", {counts[key]} {key}"
        if (
            not self.near_origin
            and np.max(np.abs(center)) * scale > PRECISION_WARNING_METRES
        ):
            summary += ". Large coordinates - enable Place at World Origin for better precision"
        self.report(
            {"WARNING" if counts["failed"] or counts["style_errors"] else "INFO"},
            summary,
        )
        return {"FINISHED"}
