"""Tests of the plan import inside Blender: import, copies, outline, point values.

Runs only in Blender, see run_in_blender.py. Skipped elsewhere.
"""

import os
import tempfile
import unittest

try:
    import bpy
    import numpy as np
    from PIL import Image, ImageDraw
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest(f"needs Blender and Pillow: {e}")

import bii_blender_import  # noqa: E402  (run_in_blender.py puts plugins/ on sys.path)
from bii_blender_import import import_plan, plan_geo, plan_georef  # noqa: E402


def setUpModule():
    bii_blender_import.register()


def tearDownModule():
    bii_blender_import.unregister()


class PlanImportTest(unittest.TestCase):

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self._dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.png = os.path.join(self._dir.name, "Lageplan.png")
        image = Image.new("RGB", (600, 400), (255, 255, 255))
        ImageDraw.Draw(image).line((0, 200, 599, 200), fill=(0, 0, 0), width=3)
        image.save(self.png, dpi=(300, 300))
        bpy.ops.import_image.bii_plan(filepath=self.png, massstab=1000)
        self.plan = bpy.context.view_layer.objects.active

    def tearDown(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self._dir.cleanup()

    def test_true_size(self):
        pg = self.plan.bii_plan
        self.assertTrue(pg.is_plan)
        self.assertAlmostEqual(pg.width, 600 / 300 * 0.0254, places=6)
        self.assertAlmostEqual(pg.massstab, 1000)
        self.assertEqual(pg.background, 1.0)  # without add-on preferences
        self.assertEqual(pg.image.alpha_mode, 'NONE')  # Solid view shows the paper

    def test_modifier_sets_uv_from_positions(self):
        depsgraph = bpy.context.evaluated_depsgraph_get()
        mesh = self.plan.evaluated_get(depsgraph).to_mesh()
        try:
            uv = mesh.attributes["UVMap"]
            corner = max(range(len(mesh.loops)), key=lambda i: sum(uv.data[i].vector))
            self.assertAlmostEqual(uv.data[corner].vector[0], 1.0, places=5)
            self.assertAlmostEqual(uv.data[corner].vector[1], 1.0, places=5)
            self.assertEqual(mesh.materials[0].original, self.plan.bii_plan.material)
        finally:
            self.plan.evaluated_get(depsgraph).to_mesh_clear()

    def test_copy_gets_its_own_material_on_change(self):
        bpy.ops.object.duplicate()
        copy = bpy.context.view_layer.objects.active
        self.assertIsNot(copy, self.plan)
        self.assertEqual(copy.bii_plan.material, self.plan.bii_plan.material)
        copy.bii_plan.opacity = 0.3
        original_mat, copy_mat = self.plan.bii_plan.material, copy.bii_plan.material
        self.assertNotEqual(copy_mat, original_mat)
        self.assertAlmostEqual(
            original_mat.node_tree.nodes[import_plan.OPACITY_NODE].outputs[0].default_value, 1.0)
        self.assertAlmostEqual(
            copy_mat.node_tree.nodes[import_plan.OPACITY_NODE].outputs[0].default_value, 0.3)
        self.assertAlmostEqual(original_mat.diffuse_color[3], 1.0)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        mesh = copy.evaluated_get(depsgraph).to_mesh()
        try:
            self.assertEqual(mesh.materials[0].original, copy_mat)
        finally:
            copy.evaluated_get(depsgraph).to_mesh_clear()

    def test_set_origin_is_detected(self):
        self.assertFalse(import_plan.outline_off_sheet(self.plan))
        bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY')
        self.assertTrue(import_plan.outline_off_sheet(self.plan))
        bpy.ops.bii_plan.crop_reset()
        self.assertFalse(import_plan.outline_off_sheet(self.plan))

    def test_crop_inside_sheet_is_fine(self):
        pg = self.plan.bii_plan
        import_plan.set_sheet_rectangle(self.plan, 0.01, 0.01, pg.width / 2, pg.height / 2)
        self.assertFalse(import_plan.outline_off_sheet(self.plan))

    def test_point_value_from_code_keeps_its_state(self):
        p = self.plan.bii_plan.points.add()
        self.assertEqual((p.easting_state, p.northing_state), ('EMPTY', 'EMPTY'))
        import_plan.set_point_value(p, "easting", 3588400, 'GUESSED')
        import_plan.set_point_value(p, "northing", 5520000, 'READ')
        self.assertTrue(p.easting_guessed)
        self.assertEqual(p.northing_state, 'READ')
        p.easting = 3588500  # as typed in the sidebar: read from the plan
        self.assertEqual(p.easting_state, 'READ')
        p.easting = 0  # cleared
        self.assertEqual(p.easting_state, 'EMPTY')

    def test_question_toggle(self):
        p = self.plan.bii_plan.points.add()
        p.easting_guessed = True  # an empty value stays empty
        self.assertEqual(p.easting_state, 'EMPTY')
        import_plan.set_point_value(p, "easting", 3588400, 'GUESSED')
        p.easting_guessed = False  # confirmed as read from the plan
        self.assertEqual(p.easting_state, 'READ')
        p.easting_guessed = True
        self.assertEqual(p.easting_state, 'GUESSED')


class FbxExportTest(unittest.TestCase):
    """Plans keep their image when exported as FBX."""

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self._dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        png = os.path.join(self._dir.name, "Lageplan.png")
        image = Image.new("RGB", (600, 400), (255, 255, 255))
        ImageDraw.Draw(image).line((0, 200, 599, 200), fill=(200, 0, 0), width=3)
        image.save(png, dpi=(300, 300))
        bpy.ops.import_image.bii_plan(filepath=png, massstab=1000)
        self.plan = bpy.context.view_layer.objects.active

    def tearDown(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self._dir.cleanup()

    def test_blender_draws_the_plan_shader(self):
        nodes = self.plan.bii_plan.material.node_tree.nodes
        export = nodes[import_plan.EXPORT_OUTPUT]
        self.assertFalse(export.is_active_output)
        active = [n for n in nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output]
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].inputs["Surface"].links[0].from_node.type, 'MIX_SHADER')

    def test_older_plans_get_the_export_shader(self):
        mat = self.plan.bii_plan.material
        for name in (import_plan.EXPORT_SHADER, import_plan.EXPORT_OUTPUT):
            mat.node_tree.nodes.remove(mat.node_tree.nodes[name])
        import_plan._add_export_shaders()
        self.assertIsNotNone(mat.node_tree.nodes.get(import_plan.EXPORT_SHADER))
        self.assertFalse(import_plan.add_export_shader(mat))  # only once

    def test_fbx_keeps_the_texture(self):
        fbx = os.path.join(self._dir.name, "plan.fbx")
        bpy.ops.export_scene.fbx(filepath=fbx, use_selection=True, path_mode='COPY',
                                 embed_textures=True)
        bpy.ops.wm.read_homefile(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=fbx)
        obj = next(o for o in bpy.data.objects if o.type == 'MESH')
        mat = obj.material_slots[0].material
        # The importer links color and alpha, each with its own copy of the image.
        images = [n.image for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image]
        self.assertTrue(images)
        for image in images:
            self.assertEqual(tuple(image.size), (600, 400))
        self.assertTrue(obj.data.uv_layers)
        uvs = [tuple(d.uv) for d in obj.data.uv_layers[0].data]
        self.assertAlmostEqual(max(u for u, _ in uvs), 1.0, places=4)
        self.assertAlmostEqual(min(v for _, v in uvs), 0.0, places=4)

    def _export_and_import(self):
        fbx = os.path.join(self._dir.name, "plan.fbx")
        bpy.ops.export_scene.fbx(filepath=fbx, use_selection=True, path_mode='COPY',
                                 embed_textures=True)
        bpy.ops.wm.read_homefile(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=fbx)
        obj = next(o for o in bpy.data.objects if o.type == 'MESH')
        return next(n for n in obj.material_slots[0].material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')

    def test_bake_pixels(self):
        gray = np.array([[255, 0, 128]], dtype=np.uint8)
        la = import_plan.bake_pixels(gray, 1.0, 0.0)
        self.assertEqual(la[0, 0, 1], 0)                    # Background 0: paper vanishes
        self.assertEqual(tuple(la[0, 1]), (0, 255))         # black stays black and opaque
        self.assertEqual(tuple(import_plan.bake_pixels(gray, 1.0, 1.0)[0, 0]), (255, 255))  # paper
        mid = import_plan.bake_pixels(gray, 0.5, 0.5)[0, 2]
        m = 128 / 255
        alpha = 1 - 0.5 * m
        self.assertAlmostEqual(mid[1] / 255, alpha * 0.5, delta=0.01)   # Opacity scales the alpha
        self.assertAlmostEqual(mid[0] / 255, (m - 0.5 * m) / alpha, delta=0.01)
        red = import_plan.bake_pixels(np.array([[[255, 0, 0]]], dtype=np.uint8), 1.0, 0.0)
        self.assertEqual(tuple(red[0, 0]), (255, 0, 0, 255))

    def test_bake_has_no_light_outline(self):
        # a red line on white paper, Background 0: the paper around it is transparent and has
        # the line's color, so filtering the texture does not lighten the line's edge
        sheet = np.full((3, 20, 3), 255, dtype=np.uint8)
        sheet[:, 5] = (255, 0, 0)
        px = import_plan.bake_pixels(sheet, 1.0, 0.0)
        self.assertEqual(tuple(px[1, 5]), (255, 0, 0, 255))
        self.assertEqual(tuple(px[1, 7]), (255, 0, 0, 0))            # 2 px away: line color, transparent
        self.assertEqual(tuple(px[1, 19]), (0, 0, 0, 0))             # far away: black, transparent
        gray = import_plan.bake_pixels(np.full((4, 4), 255, dtype=np.uint8), 1.0, 0.0)
        self.assertEqual(int(gray[..., 0].max()), 0)                 # no white under the paper

    def test_bake_keeps_blender_drawing_the_plan(self):
        pg = self.plan.bii_plan
        self.assertFalse(import_plan.export_baked(self.plan))
        pg.background = 0.5
        self.assertEqual(bpy.ops.bii_plan.bake_export(), {'FINISHED'})
        self.assertTrue(import_plan.export_baked(self.plan))
        nodes = pg.material.node_tree.nodes
        self.assertNotEqual(nodes[import_plan.EXPORT_IMAGE].image, pg.image)
        self.assertEqual(nodes.active.image, pg.image)                  # Solid view keeps the plan
        self.assertEqual(pg.image.alpha_mode, 'NONE')                   # unchanged by the bake
        pg.opacity = 0.7
        self.assertFalse(import_plan.export_baked(self.plan))           # out of date again

    def test_copy_bakes_its_own_export_image(self):
        bpy.ops.bii_plan.bake_export()
        a_image = self.plan.bii_plan.material.node_tree.nodes[import_plan.EXPORT_IMAGE].image
        bpy.ops.object.duplicate()
        copy = bpy.context.view_layer.objects.active
        copy.bii_plan.background = 1.0                                   # gets its own material
        self.assertFalse(import_plan.export_baked(copy))
        self.assertEqual(bpy.ops.bii_plan.bake_export(), {'FINISHED'})   # only the copy is selected
        b_image = copy.bii_plan.material.node_tree.nodes[import_plan.EXPORT_IMAGE].image
        self.assertNotEqual(b_image, a_image)
        self.assertNotEqual(bpy.path.abspath(b_image.filepath), bpy.path.abspath(a_image.filepath))
        self.assertTrue(import_plan.export_baked(self.plan))             # the original's bake is untouched
        self.assertTrue(import_plan.export_baked(copy))

    def test_padding_in_blocks_matches_whole_image(self):
        rng = np.random.default_rng(1)
        px = np.zeros((700, 6000, 4), dtype=np.uint8)                   # several row blocks
        px[rng.integers(0, 700, 300), rng.integers(0, 6000, 300)] = (200, 30, 10, 255)
        whole = px.copy()
        import_plan._pad_block(whole, import_plan.PAD_PIXELS)
        import_plan.pad_transparent(px)
        self.assertTrue((px == whole).all())

    def test_fbx_has_partial_opacity_and_background(self):
        pg = self.plan.bii_plan
        pg.opacity = 0.6
        pg.background = 0.5
        bpy.ops.bii_plan.bake_export()
        bsdf = self._export_and_import()
        self.assertTrue(bsdf.inputs["Alpha"].is_linked)
        image = bsdf.inputs["Alpha"].links[0].from_node.image
        w, h = image.size
        px = np.array(image.pixels[:], dtype=np.float32).reshape(h, w, 4)  # row 0 at the bottom
        paper = px[h - 20, 20]
        line = px[h - 201, w // 2]
        self.assertAlmostEqual(paper[3], 0.6 * 0.5, delta=0.02)          # half the paper, faded
        self.assertAlmostEqual(line[3], 0.6, delta=0.03)                 # the red line, faded
        self.assertGreater(line[0], 0.7)
        self.assertLess(line[1], 0.1)

    def test_older_export_shader_gets_its_own_image(self):
        mat = self.plan.bii_plan.material
        nodes = mat.node_tree.nodes
        nodes.remove(nodes[import_plan.EXPORT_IMAGE])
        tex = next(n for n in nodes if n.type == 'TEX_IMAGE')
        mat.node_tree.links.new(tex.outputs["Color"], nodes[import_plan.EXPORT_SHADER].inputs["Base Color"])
        nodes[import_plan.EXPORT_SHADER].inputs["Alpha"].default_value = 0.4  # set by an earlier build
        import_plan._add_export_shaders()
        base = nodes[import_plan.EXPORT_SHADER].inputs["Base Color"].links[0].from_node
        self.assertEqual(base.name, import_plan.EXPORT_IMAGE)
        self.assertEqual(base.image, self.plan.bii_plan.image)
        self.assertEqual(nodes[import_plan.EXPORT_SHADER].inputs["Alpha"].default_value, 1.0)
        self.assertEqual(nodes.active, tex)


class PlanColorTest(unittest.TestCase):
    """Colored ink on a scan in any color the plan's key gives."""

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self._dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        png = os.path.join(self._dir.name, "Signallageplan.png")
        image = Image.new("RGB", (600, 400), (255, 255, 255))
        ImageDraw.Draw(image).rectangle((100, 100, 130, 140), fill=(255, 128, 0))
        image.save(png, dpi=(300, 300))
        bpy.ops.import_image.bii_plan(filepath=png, massstab=1000)
        self.plan = bpy.context.view_layer.objects.active

    def tearDown(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self._dir.cleanup()

    def test_any_color(self):
        from bii_blender_import import plan_api
        self.assertEqual(plan_api.color_clusters(self.plan, "red"), [])
        for color in ((255, 128, 0), "#ff8000", "orange", ["red", (1, 0.5, 0)]):
            self.assertEqual(len(plan_api.color_clusters(self.plan, color)), 1, color)
        colors = plan_api.plan_colors(self.plan)
        self.assertEqual(colors[0][0], (1.0, 0.5, 0.0))


class SeveralPlansTest(PlanImportTest):
    """The sidebar with several plans selected edits all of them."""

    def setUp(self):
        super().setUp()
        bpy.ops.import_image.bii_plan(filepath=self.png, massstab=500)
        self.second = bpy.context.view_layer.objects.active
        self.plan.select_set(True)
        self.second.select_set(True)
        bpy.context.view_layer.objects.active = self.plan

    def test_only_one_plan_gets_the_placing_panels(self):
        self.assertEqual(import_plan.selected_plans(bpy.context), [self.plan, self.second])
        self.assertIsNone(plan_georef._plan(bpy.context))
        self.second.select_set(False)
        self.assertEqual(plan_georef._plan(bpy.context), self.plan)

    def test_change_goes_to_all_selected(self):
        multi = bpy.context.scene.bii_plan_multi
        self.assertAlmostEqual(multi.massstab, 1000)  # the active plan's value
        self.assertTrue(import_plan.values_differ([self.plan, self.second], "massstab"))
        multi.opacity = 0.4
        multi.massstab = 2000
        multi.orientation = 'UPRIGHT'
        multi.full_sheet = True
        for obj in (self.plan, self.second):
            self.assertAlmostEqual(obj.bii_plan.opacity, 0.4, places=5)
            self.assertAlmostEqual(obj.scale[0], 2000)
            self.assertEqual(obj.bii_plan.orientation, 'UPRIGHT')
            self.assertTrue(obj.bii_plan.full_sheet)
        self.assertFalse(import_plan.values_differ([self.plan, self.second], "massstab"))

    def test_reset_crop_of_all_selected(self):
        for obj in (self.plan, self.second):
            import_plan.set_sheet_rectangle(obj, 0.01, 0.01, 0.02, 0.02)
        self.assertEqual(bpy.ops.bii_plan.crop_reset(), {'FINISHED'})
        for obj in (self.plan, self.second):
            self.assertAlmostEqual(max(v.co.x for v in obj.data.vertices), obj.bii_plan.width)


# A 100 m grid at 1:1000, so 0.1 m on the sheet between crosses.
def _cross(x_steps, y_steps):
    return 0.01 + 0.1 * x_steps, 0.01 + 0.1 * y_steps, 3588000 + 100 * x_steps, \
        5520000 + 100 * y_steps


class GeoreferenceTest(unittest.TestCase):
    """The point values behind Georeference, on an object without image."""

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        bpy.ops.mesh.primitive_plane_add()
        self.pg = bpy.context.object.bii_plan
        self.pg.is_plan = True
        self.pg.width, self.pg.height = 0.6, 0.4

    def tearDown(self):
        bpy.ops.wm.read_homefile(use_empty=True)

    def add(self, x_steps, y_steps, easting='READ', northing='READ'):
        x, y, e, n = _cross(x_steps, y_steps)
        p = self.pg.points.add()
        p.x, p.y = x, y
        if easting:
            import_plan.set_point_value(p, "easting", e, easting)
        if northing:
            import_plan.set_point_value(p, "northing", n, northing)
        return p

    def test_half_entered_point_does_not_pull_the_fit(self):
        # Hochwert of P3 not typed yet: its 0 must not count as a value.
        self.add(0, 0)
        self.add(5, 3)
        p3 = self.add(2, 1, northing=None)
        fit = plan_georef.sheet_fit(self.pg)
        self.assertAlmostEqual(plan_geo.similarity_scale(fit), 1000, places=3)
        self.assertLess(p3.residual, 1e-3)

    def test_grid_spacing_defaults_to_100(self):
        self.assertEqual(self.pg.grid_spacing, 100)
        self.assertFalse(self.pg.snap)

    def test_prediction_is_a_guess_on_the_finer_grid(self):
        # Crosses read 500 m apart suggest a 500 m grid; the grid is 100 m.
        self.pg.grid_spacing = 0  # from the points
        self.add(0, 0)
        self.add(5, 5)
        self.assertEqual(plan_georef.grid_spacing(self.pg), 500)
        x, y, e, n = _cross(2, 3)
        self.assertEqual(plan_georef.predict_values(self.pg, x, y), (e, n))

    def test_predicted_points_count_as_guesses(self):
        self.add(0, 0)
        self.add(5, 3)
        p = self.add(2, 1, easting='GUESSED', northing='GUESSED')
        self.assertEqual(p.residual, -1.0)  # guesses get no residual
        self.assertEqual(plan_georef.read_values(self.pg, "easting"), [3588000, 3588500])

    def test_rechtswerte_in_a_row_leave_rotation_to_the_guesses(self):
        self.add(0, 0, northing='GUESSED')
        self.add(5, 0, northing='GUESSED')
        warnings = plan_georef.fit_summary(self.pg)[3]
        self.assertTrue(any("do not fix" in w for w in warnings), warnings)
        self.add(2, 3, northing='GUESSED')
        warnings = plan_georef.fit_summary(self.pg)[3]
        self.assertFalse(any("do not fix" in w for w in warnings), warnings)


if __name__ == "__main__":
    unittest.main()
