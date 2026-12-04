"""Rigs built from Geometry Nodes (rig_nodes, rig_api.build_from_nodes)."""

import math
import os
import tempfile
import unittest

try:
    import bpy
except ImportError:
    raise unittest.SkipTest("needs Blender")

from mathutils import Vector

import bii_blender_tools
from bii_blender_tools.equipment import rig_api as rig
from bii_blender_tools.equipment import rig_nodes
from bii_blender_tools.equipment.rig_props import RigError


def setUpModule():
    bii_blender_tools.register()


def tearDownModule():
    bii_blender_tools.unregister()


def part(ng, name, pivot, geometry=None, children=(), **inputs):
    """A BII Part node in ng; inputs by socket name (menus as their item names)."""
    n = ng.nodes.new("GeometryNodeGroup")
    n.node_tree = bpy.data.node_groups[rig.part_node_group()]
    n.inputs["Name"].default_value = name
    if isinstance(pivot, bpy.types.NodeSocket):
        ng.links.new(pivot, n.inputs["Pivot"])
    else:
        n.inputs["Pivot"].default_value = pivot
    if geometry is not None:
        ng.links.new(geometry, n.inputs["Geometry"])
    for c in children:
        ng.links.new(c, n.inputs["Children"])
    for k, v in inputs.items():
        n.inputs[k].default_value = v
    return n.outputs[0]


def cube(ng, center, size=1.0):
    c = ng.nodes.new("GeometryNodeMeshCube")
    c.inputs["Size"].default_value = (size, size, size)
    t = ng.nodes.new("GeometryNodeTransform")
    t.inputs["Translation"].default_value = center
    ng.links.new(c.outputs[0], t.inputs["Geometry"])
    return t.outputs[0]


def generator(arm_length=2.0, with_tip=True):
    """Gen: Base (fixed cube) > Arm (revolute X, pivot z=1) > Tip (empty at the arm's end, IK).
    The modifier input "Arm Length" places the tip; "With Tip" leaves it out."""
    gen = bpy.data.objects.new("Gen", bpy.data.meshes.new("Gen"))
    bpy.context.scene.collection.objects.link(gen)
    ng = bpy.data.node_groups.new("Gen Tree", "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Arm Length", in_out="INPUT", socket_type="NodeSocketFloat").default_value = 2.0
    ng.interface.new_socket("With Tip", in_out="INPUT", socket_type="NodeSocketBool").default_value = True
    gin = ng.nodes.new("NodeGroupInput")
    tip_z = ng.nodes.new("ShaderNodeMath")
    tip_z.inputs[1].default_value = 1.0
    ng.links.new(gin.outputs["Arm Length"], tip_z.inputs[0])
    tip_pos = ng.nodes.new("ShaderNodeCombineXYZ")
    ng.links.new(tip_z.outputs[0], tip_pos.inputs["Z"])
    tip = part(ng, "Tip", tip_pos.outputs[0], **{"IK Target": True})
    switch = ng.nodes.new("GeometryNodeSwitch")
    switch.input_type = "GEOMETRY"
    ng.links.new(gin.outputs["With Tip"], switch.inputs["Switch"])
    ng.links.new(tip, switch.inputs["True"])
    arm = part(ng, "Arm", (0, 0, 1), cube(ng, (0, 0, 2)), [switch.outputs[0]], Joint="Revolute", Axis="X",
               **{"Angle Min": math.radians(-45), "Angle Max": math.radians(60), "Speed": 5.0})
    base = part(ng, "Base", (0, 0, 0), cube(ng, (0, 0, 0.5)), [arm])
    out = ng.nodes.new("NodeGroupOutput")
    ng.links.new(base, out.inputs[0])
    mod = gen.modifiers.new("Generator", "NODES")
    mod.node_group = ng
    set_input(gen, "Arm Length", arm_length)
    set_input(gen, "With Tip", with_tip)
    return gen


def set_input(gen, name, value):
    rig.set_generator_inputs(gen, {name: value})


class NodesTest(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)

    def assertVec(self, a, b, places=5):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places=places, msg=(tuple(a), tuple(b)))

    def test_inputs_follow_joint(self):
        ng = bpy.data.node_groups.new("Panels", "GeometryNodeTree")
        ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        out = ng.nodes.new("NodeGroupOutput")
        ng.links.new(part(ng, "P", (0, 0, 0)), out.inputs[0])
        node = out.inputs[0].links[0].from_node
        iface = node.node_tree.interface
        panels = {i.name: i for i in iface.items_tree if i.item_type == "PANEL"}
        self.assertEqual(set(panels), {"Angle Limits", "Length Limits", "IK Target", "dProB", "Simbox"})
        for name in ("Angle Limits", "IK Target"):
            toggle = next(i for i in iface.items_tree if i.item_type == "SOCKET" and i.parent == panels[name])
            self.assertTrue(toggle.is_panel_toggle, name)
        used = {"Fixed": set(), "Revolute": {"Angle Min", "Speed"},
                "Prismatic": {"Length Min", "Speed", "Outrigger"}}
        for joint, active in used.items():
            node.inputs["Joint"].default_value = joint
            ng.interface_update(bpy.context)
            for name in ("Angle Min", "Length Min", "Speed", "Outrigger"):
                self.assertEqual(node.inputs[name].is_inactive, name not in active, (joint, name))

    def test_build(self):
        gen = generator()
        d = rig.build_from_nodes(gen)
        self.assertEqual(d["root"], "Base")
        self.assertEqual(d["parts"], 3)
        base, arm, tip = (bpy.data.objects[n] for n in ("Base", "Arm", "Tip"))
        self.assertEqual((base.type, arm.type, tip.type), ("MESH", "MESH", "EMPTY"))
        self.assertIs(arm.parent, base)
        self.assertIs(tip.parent, arm)
        self.assertTrue(base.bii_rig.is_root)
        self.assertEqual(rig.generator_of("Arm"), "Gen")
        j = rig.describe_joint("Arm")
        self.assertEqual((j["joint"], j["axis"]), ("REVOLUTE", "X"))
        self.assertVec(j["limits_deg"], (-45, 60))
        self.assertVec(j["pivot_world"], (0, 0, 1))
        self.assertEqual(j["simbox"]["max_speed"], 5.0)
        # the arm's mesh is in its own frame: the cube's center at z 2 is 1 above the pivot
        center = sum((v.co for v in arm.data.vertices), Vector()) / len(arm.data.vertices)
        self.assertVec(center, (0, 0, 1))
        self.assertVec(tip.matrix_world.translation, (0, 0, 3))
        self.assertTrue(tip.bii_rig.ik_target)
        self.assertTrue(tip.bii_rig.attachment_point)       # a fixed IK target becomes one
        self.assertEqual(gen.display_type, "WIRE")
        self.assertFalse(gen.bii_rig.is_root)

    def test_rebuild_keeps_objects(self):
        gen = generator()
        rig.build_from_nodes(gen)
        arm = bpy.data.objects["Arm"]
        element_id = arm.bii_rig.element_id
        rig.set_ik_target("Tip", name="Reach")          # a setting the node tree does not own
        rig.set_preview("Arm", 30)
        set_input(gen, "Arm Length", 4.0)
        rig.build_from_nodes(gen)
        self.assertIs(bpy.data.objects["Arm"], arm)
        self.assertEqual(arm.bii_rig.element_id, element_id)
        self.assertEqual(bpy.data.objects["Tip"].bii_rig.ik_name, "Reach")
        self.assertAlmostEqual(math.degrees(arm.bii_rig["_preview_angle"]), 30, places=4)  # the pose stays
        self.assertAlmostEqual((bpy.data.objects["Tip"].matrix_world.translation - Vector((0, 0, 1))).length, 4)
        rig.reset_preview("Base")
        self.assertEqual(len([m for m in bpy.data.meshes if m.users == 0]), 0)

    def test_removed_part_is_deleted(self):
        gen = generator()
        rig.build_from_nodes(gen)
        set_input(gen, "With Tip", False)
        d = rig.build_from_nodes(gen)
        self.assertEqual(d["parts"], 2)
        self.assertIsNone(bpy.data.objects.get("Tip"))

    def test_owned_settings_are_locked(self):
        gen = generator()
        rig.build_from_nodes(gen)
        with self.assertRaises(RigError):
            rig.set_joint("Arm", "PRISMATIC", limits=(0, 1))
        with self.assertRaises(RigError):
            rig.set_pivot("Arm", (0, 0, 0))
        with self.assertRaises(RigError):
            rig.set_ik_target("Arm")
        rig.set_hold("Arm")                              # Drive is not the node tree's

    def test_name_taken(self):
        bpy.data.objects.new("Arm", None)
        with self.assertRaises(RigError):
            rig.build_from_nodes(generator())

    def test_rotated_frame(self):
        gen = generator()
        ng = gen.modifiers["Generator"].node_group
        arm = next(n for n in ng.nodes if n.bl_idname == "GeometryNodeGroup" and n.inputs["Name"].default_value == "Arm")
        arm.inputs["Rotation"].default_value = (0, 0, math.radians(90))
        rig.build_from_nodes(gen)
        self.assertVec(rig.describe_joint("Arm")["axis_world"], (0, 1, 0))
        self.assertVec(bpy.data.objects["Tip"].matrix_world.translation, (0, 0, 3))

    def test_export(self):
        gen = generator()
        rig.build_from_nodes(gen)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "gen.dequip")
            rig.export("Base", path)
            self.assertLess(rig.verify("Base", path)["max_error"], 1e-4)
            res = rig.export_simbox("Base", tmp)
            self.assertTrue(os.path.isdir(res["path"]))

    def test_one_root(self):
        gen = generator()
        ng = gen.modifiers["Generator"].node_group
        out = next(n for n in ng.nodes if n.bl_idname == "NodeGroupOutput")
        join = ng.nodes.new("GeometryNodeJoinGeometry")
        ng.links.new(out.inputs[0].links[0].from_socket, join.inputs[0])
        ng.links.new(part(ng, "Other", (5, 0, 0)), join.inputs[0])
        ng.links.new(join.outputs[0], out.inputs[0])
        with self.assertRaises(RigError):
            rig.build_from_nodes(gen)


class SyncTest(unittest.TestCase):
    """The rig follows its generator without build_from_nodes."""

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)

    def test_built_on_first_use(self):
        gen = generator()
        d = rig.describe(gen)                               # the generator stands for its rig
        self.assertEqual((d["root"], d["parts"]), ("Base", 3))

    def test_follows_inputs(self):
        gen = generator()
        rig.describe(gen)
        set_input(gen, "Arm Length", 4.0)
        self.assertAlmostEqual(rig.describe_joint("Tip")["pivot_world"][2], 5.0, places=5)
        set_input(gen, "With Tip", False)
        with self.assertRaises(RigError):
            rig.describe_joint("Tip")
        self.assertEqual(rig.describe("Base")["parts"], 2)

    def test_unchanged_is_not_rebuilt(self):
        gen = generator()
        rig.describe(gen)
        mesh = bpy.data.objects["Arm"].data
        gen.update_tag()
        rig.describe("Arm")
        self.assertIs(bpy.data.objects["Arm"].data, mesh)
        gen.location.x = 2.0                                # moving the generator moves the rig
        self.assertAlmostEqual(rig.describe_joint("Arm")["pivot_world"][0], 2.0, places=5)

    def test_timer(self):
        gen = generator()
        rig_nodes._sync_all()                               # what the UI's timer runs
        self.assertIsNotNone(rig_nodes.root_of(gen))
        set_input(gen, "Arm Length", 4.0)
        bpy.context.view_layer.update()
        rig_nodes._sync_all()
        self.assertAlmostEqual(bpy.data.objects["Tip"].matrix_world.translation.z, 5.0, places=5)

    def test_error(self):
        gen = generator()
        rig.describe(gen)
        ng = gen.modifiers["Generator"].node_group
        out = next(n for n in ng.nodes if n.bl_idname == "NodeGroupOutput")
        base = out.inputs[0].links[0].from_socket
        join = ng.nodes.new("GeometryNodeJoinGeometry")
        ng.links.new(base, join.inputs[0])
        ng.links.new(part(ng, "Other", (5, 0, 0)), join.inputs[0])
        ng.links.new(join.outputs[0], out.inputs[0])
        bpy.context.view_layer.update()
        rig_nodes._sync_all()                               # no exception from the timer
        self.assertIn("exactly one BII Part", rig_nodes.sync_error(gen))
        with self.assertRaises(RigError):
            rig.describe("Base")
        ng.links.new(base, out.inputs[0])
        self.assertEqual(rig.describe("Base")["parts"], 3)
        self.assertIsNone(rig_nodes.sync_error(gen))

    def test_new_root(self):
        gen = generator()
        rig.describe(gen)
        ng = gen.modifiers["Generator"].node_group
        out = next(n for n in ng.nodes if n.bl_idname == "NodeGroupOutput")
        ng.links.new(part(ng, "Other", (5, 0, 0)), out.inputs[0])
        self.assertEqual(rig.describe(gen)["root"], "Other")
        self.assertIsNone(bpy.data.objects.get("Base"))


PORTAL_CRANE = os.path.join(os.path.dirname(__file__), "..", "..", "equipment", "portal_crane")


@unittest.skipUnless(os.path.isfile(os.path.join(PORTAL_CRANE, "portal_cran_v.1.2.blend")), "no portal crane")
class PortalCraneTest(unittest.TestCase):
    """The portal crane generator in equipment/portal_crane builds a crane rig."""

    def test_portal_crane(self):
        bpy.ops.wm.open_mainfile(filepath=os.path.join(PORTAL_CRANE, "portal_cran_v.1.2.blend"))
        gen = "Portal Crane Generator"
        rig.set_generator_inputs(gen, {"Length": 45.0, "Top Construction Length": 10.0, "Height": 15.0,
                                       "Middle Beam Height": -3.0, "Base Beam Thickness": 0.2})
        d = rig.build_from_nodes(gen)
        self.assertEqual(d["root"], "Portal_Crane")
        self.assertEqual(d["joints"], ["Trolley", "Anchor"])
        self.assertEqual(d["crane_hook"], "Hook")
        self.assertFalse([p for p in d["problems"] if p.startswith("ERROR")], d["problems"])
        j = {n: rig.describe_joint(n) for n in d["joints"]}
        self.assertEqual([j[n]["axis"] for n in d["joints"]], ["X", "-Z"])
        self.assertAlmostEqual(j["Trolley"]["pivot_world"][2], 11.8 - 0.4895, places=3)   # below the middle beam
        res = rig.solve_ik("Hook", position_world=(-12, 0, 3))
        self.assertLess(res["position_error_m"], 1e-3)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "crane.dequip")
            rig.export("Portal_Crane", path)
            self.assertLess(rig.verify("Portal_Crane", path)["max_error"], 1e-4)
            for r in rig.verify_ik("Hook", [(-12, 0, 3), (25, 0, 1)], path):
                self.assertLess(r["position_error_m"], 1e-3, r)
            self.assertEqual(rig.export_simbox("Portal_Crane", tmp)["kind"], "crane")

    def test_fbx_script_needs_no_plugin(self):
        """p_crane_config_fbx.py makes the FBX objects from the node output on its own."""
        import runpy
        bpy.ops.wm.open_mainfile(filepath=os.path.join(PORTAL_CRANE, "portal_cran_v.1.2.blend"))
        script = runpy.run_path(os.path.join(PORTAL_CRANE, "p_crane_config_fbx.py"), run_name="test")
        gen = bpy.data.objects["Portal Crane Generator"]
        keep = [bpy.types.GeometrySet.from_evaluated_object(gen.evaluated_get(bpy.context.evaluated_depsgraph_get()))]
        parts = script["create_parts"](keep[0], None, keep)
        self.assertEqual([(o.name, o.parent.name if o.parent else None) for o in parts],
                         [("Portal_Crane", None), ("Trolley", "Portal_Crane"), ("Anchor", "Trolley"), ("Hook", "Anchor")])
        self.assertFalse(hasattr(parts[0], "bii_rig") and parts[0].bii_rig.generator)


class PanelTest(unittest.TestCase):
    """The sidebar panels draw for a generator and its parts (with a stand-in layout)."""

    def test_draw(self):
        from types import SimpleNamespace
        from unittest import mock
        from bii_blender_tools.equipment import rig_ui
        bpy.ops.wm.read_homefile(use_empty=True)
        gen = generator()
        panels = (rig_ui.VIEW3D_PT_bii_rig, rig_ui.VIEW3D_PT_bii_rig_joint, rig_ui.VIEW3D_PT_bii_rig_ik,
                  rig_ui.VIEW3D_PT_bii_rig_export)
        def draw(obj):
            context = SimpleNamespace(object=obj, mode="OBJECT", scene=bpy.context.scene)
            for cls in panels:
                if hasattr(cls, "poll") and not cls.poll(context):
                    continue
                panel = SimpleNamespace(layout=mock.MagicMock())
                cls.draw(panel, context)
                if hasattr(cls, "draw_header"):
                    cls.draw_header(panel, context)

        draw(gen)
        rig.describe(gen)
        for name in ("Gen", "Base", "Arm", "Tip"):
            draw(bpy.data.objects[name])
        self.assertIs(rig_ui._root(SimpleNamespace(object=gen)), bpy.data.objects["Base"])
        self.assertFalse(rig_ui.VIEW3D_PT_bii_rig_joint.poll(SimpleNamespace(object=gen)))
