"""Simbox entity bundle export (simbox_export)."""

import json
import math
import os
import struct
import tempfile
import unittest

try:
    import bpy
except ImportError:
    raise unittest.SkipTest("needs Blender")

import bii_blender_tools
from bii_blender_tools.equipment import rig_api as rig, simbox_export
from bii_blender_tools.equipment.rig_props import RigError

from test_ik import truck_crane
from test_rig import crane, cube


def setUpModule():
    bii_blender_tools.register()


def tearDownModule():
    bii_blender_tools.unregister()


def glb_bounds(path):
    """(min, max) of all POSITION accessors of a .glb, glTF frame."""
    with open(path, "rb") as f:
        data = f.read()
    n = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20 + n])
    acc = [doc["accessors"][p["attributes"]["POSITION"]] for m in doc.get("meshes", []) for p in m["primitives"]]
    nodes = [nd for nd in doc.get("nodes", []) if "mesh" in nd]
    assert all("rotation" not in nd and "scale" not in nd for nd in nodes), nodes
    offset = [nd.get("translation", [0, 0, 0]) for nd in nodes]
    lo = [min(a["min"][i] + t[i] for a, t in zip(acc, offset)) for i in range(3)]
    hi = [max(a["max"][i] + t[i] for a, t in zip(acc, offset)) for i in range(3)]
    return lo, hi


class SimboxTestCase(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def assertVec(self, a, b, places=4):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places=places, msg=(a, b))


class CraneBundleTest(SimboxTestCase):
    def test_crane(self):
        root = truck_crane()
        rig.set_crane_hook(root, "HookPoint")
        rig.set_simbox("Cab", max_speed=12, outrigger=True)      # revolute: Toggle Outriggers cannot move it
        rig.set_simbox("Tele", outrigger=True)
        res = rig.export_simbox(root, self.tmp.name)
        path = res["path"]
        self.assertEqual(res["kind"], "crane")
        tags = {n["Id"]: n["Tags"] for n in json.load(open(os.path.join(path, "high-rise.json")))["crane"]["Nodes"]}
        self.assertEqual((tags["tele"], tags["cab"]), (["outrigger"], []))
        self.assertTrue(any(n.startswith("Cab: Simbox's Toggle Outriggers") for n in res["notes"]))
        entity = json.load(open(os.path.join(path, "entity.json"), encoding="utf-8"))
        self.assertEqual(entity["id"], "bii.truck")
        self.assertEqual(entity["interfaces"], ["high-rise.Crane"])
        crane_ = json.load(open(os.path.join(path, "high-rise.json"), encoding="utf-8"))["crane"]
        nodes = {n["Id"]: n for n in crane_["Nodes"]}
        joints = {j["Id"]: j for j in crane_["Joints"]}
        # glTF frame: +X left, +Y up, +Z front (Blender +Y); the boom's pivot (0, 1, 3) under the cab (0, 0, 2)
        self.assertVec(list(nodes["boom"]["LocalPose"]["Position"].values()), [0, 1, 1])
        self.assertEqual(nodes["boom"]["ParentId"], "cab")
        self.assertEqual(joints["cab"]["Axis"], {"X": 0, "Y": 1, "Z": 0})
        self.assertNotIn("Min", joints["cab"])                 # unlimited
        self.assertEqual(joints["cab"]["MaxSpeed"], 12)
        self.assertVec(list(joints["boom"]["Axis"].values()), [1, 0, 0])   # Blender -X is glTF +X
        self.assertEqual((joints["boom"]["Min"], joints["boom"]["Max"]), (0, 80))
        self.assertVec(list(joints["tele"]["Axis"].values()), [0, 0, -1])  # Blender -Y: to the rear
        # the hook's rope hangs: Global axis down, no joint for the level joint above it
        self.assertEqual(joints["hook"]["AxisSpace"], "Global")
        self.assertVec(list(joints["hook"]["Axis"].values()), [0, -1, 0])
        self.assertNotIn("reversal", joints)
        self.assertTrue(any("Reversal" in n for n in res["notes"]))
        self.assertEqual(crane_["Lines"], [{"Id": "rope", "StartNodeId": "hook-top", "EndNodeId": "hook",
                                            "DisplayName": "Rope"}])
        self.assertEqual(crane_["DefaultIkTargetNodeId"], "hookpoint")
        self.assertIsNone(nodes["hook-top"]["ModelId"])          # the rope top carries no mesh
        self.assertEqual(nodes["boom"]["ModelId"], "bii.truck-boom")
        # each part around its pivot: the boom (1 x 6 x 1 m scaled 0.5, 3, 0.5) lies along glTF Z
        lo, hi = glb_bounds(os.path.join(path, "parts", "boom.glb"))
        self.assertVec(lo, [-0.25, -0.25, -1.5])
        self.assertVec(hi, [0.25, 0.25, 1.5])
        # the whole model around the root: the cab cube at (0, 0, 2)
        lo, hi = glb_bounds(os.path.join(path, "model.glb"))
        self.assertAlmostEqual(lo[1], 1.5, places=4)
        self.assertGreater(res["triangle_budget"], res["triangles"])

    def test_rope_ends_at_the_hook_block(self):
        """A hoist that is an empty at the boom head: the rope runs down to the hook block below it."""
        root = truck_crane()
        hoist = rig.insert_joint("Hoist", "Reversal", ["Hook"], (0, -6, 3), axes_from=root)
        rig.set_joint(hoist, "PRISMATIC", axis="-Z", limits=(0, 20))
        rig.set_joint("Hook", "REVOLUTE", axis="Z", limits=None)          # the swivel, carrying the block
        rig.set_crane_hook(root, "HookPoint")
        res = rig.export_simbox(root, self.tmp.name)
        crane_ = json.load(open(os.path.join(res["path"], "high-rise.json"), encoding="utf-8"))["crane"]
        joints = {j["Id"]: j for j in crane_["Joints"]}
        self.assertEqual(joints["hoist"]["AxisSpace"], "Global")
        self.assertEqual(crane_["Lines"][0]["StartNodeId"], "hoist-top")
        self.assertEqual(crane_["Lines"][0]["EndNodeId"], "hook")

    def test_forward_and_tracked_part(self):
        root = truck_crane()
        rig.set_crane_hook(root, "HookPoint")
        rig.set_forward(root, "-X")
        cyl = cube("Cyl", (0, 0.5, 2.5), bpy.data.objects["Cab"], size=0.2)
        eye = bpy.data.objects.new("Eye", None)
        bpy.context.scene.collection.objects.link(eye)
        eye.parent = bpy.data.objects["Boom"]
        eye.matrix_world.translation = (0, 2.5, 3)
        bpy.context.view_layer.update()
        eye.matrix_parent_inverse = bpy.data.objects["Boom"].matrix_world.inverted()
        eye.location = (0, 2.5, 3)
        bpy.context.view_layer.update()
        rig.set_joint(cyl, "REVOLUTE", axis="X", limits=None)
        rig.fit_follow_aim(cyl, "Boom", eye)
        res = rig.export_simbox(root, self.tmp.name)
        crane_ = json.load(open(os.path.join(res["path"], "high-rise.json"), encoding="utf-8"))["crane"]
        nodes = {n["Id"]: n for n in crane_["Nodes"]}
        self.assertEqual([t["NodeId"] for t in crane_["TrackedParts"]], ["cyl"])
        self.assertEqual(crane_["TrackedParts"][0]["TargetNodeId"], "eye")
        self.assertNotIn("cyl", [j["Id"] for j in crane_["Joints"]])
        # front is Blender -X, so Blender +Y is the right side (glTF -X): the boom pivot (0, 1, 3) is
        # 1 m right of the cab and 1 m above it
        self.assertVec(list(nodes["boom"]["LocalPose"]["Position"].values()), [-1, 1, 0])
        # the cylinder points at the eye: from (0, 0.5, 2.5) to (0, 2.5, 3)
        axis = list(crane_["TrackedParts"][0]["Axis"].values())
        self.assertVec(axis, [v / (4 + 0.25) ** 0.5 for v in (-2, 0.5, 0)])


class CraneFbxTest(SimboxTestCase):
    def test_crane_fbx(self):
        """One FBX for Simbox's crane FBX flow: models in the bundle's frame (meters, Y up, no rotation
        or scale), the rig in simbox.* properties, the root without the unit scale Simbox would drop."""
        from bii_blender_tools.equipment import fbx_binary
        root = truck_crane()
        rig.set_crane_hook(root, "HookPoint")
        before = len(bpy.data.objects), len(bpy.data.meshes)
        res = rig.export_simbox_fbx(root, self.tmp.name)
        self.assertEqual((len(bpy.data.objects), len(bpy.data.meshes)), before)      # temporary objects gone
        self.assertTrue(res["path"].endswith("Truck crane.fbx"))
        doc = fbx_binary.read(res["path"])
        models = {fbx_binary.model_name(m.props[1]): fbx_binary.properties70(m)
                  for m in doc.first("Objects").all("Model")}
        settings = fbx_binary.properties70(doc.first("GlobalSettings"))
        self.assertEqual(settings["UpAxis"][0], 2)          # Blender's axes as written; Simbox applies none
        boom = models["boom"]
        self.assertVec(boom["Lcl Translation"], [0, 1, 1])
        self.assertEqual(boom["simbox.joint.type"][0], "Revolute")
        self.assertEqual(boom["simbox.joint.axis"][0], "1.0,0.0,0.0")
        self.assertEqual((boom["simbox.joint.min"][0], boom["simbox.joint.max"][0]), ("0.0", "80.0"))
        self.assertNotIn("Lcl Rotation", boom)
        self.assertEqual(models["hook"]["simbox.joint.axisSpace"][0], "Global")
        self.assertEqual(models["hook-top"]["simbox.line.id"][0], "rope")
        self.assertEqual(models["hook"]["simbox.line.id"][0], "rope")
        self.assertEqual(models["hookpoint"]["simbox.ik.target"][0], "true")
        self.assertNotIn("Lcl Scaling", models["base"])
        self.assertNotIn("reversal", [m.get("simbox.joint.id", [None])[0] for m in models.values()])

    def test_needs_crane_hook(self):
        root = crane()
        with self.assertRaises(RigError):
            rig.export_simbox_fbx(root, self.tmp.name)


class MachineBundleTest(SimboxTestCase):
    def test_machine(self):
        root = crane()                  # no crane hook: Tower (unlimited), Arm (-30..60), Slider, Hook (ball)
        res = rig.export_simbox(root, self.tmp.name)
        self.assertEqual(res["kind"], "machine")
        path = res["path"]
        entity = json.load(open(os.path.join(path, "entity.json"), encoding="utf-8"))
        self.assertEqual(entity["interfaces"], ["base.Prop"])
        parts = json.load(open(os.path.join(path, "rig", "parts.json"), encoding="utf-8"))
        by = {p["name"]: p for p in parts["parts"]}
        self.assertEqual(parts["rootModelPath"], "rig/root.glb")
        self.assertTrue(os.path.isfile(os.path.join(path, "rig", "root.glb")))
        self.assertEqual((by["tower"]["kind"], by["tower"]["minDeg"], by["tower"]["maxDeg"]), ("hinge", -180, 180))
        self.assertAlmostEqual(by["arm"]["minDeg"], -30, places=3)
        self.assertEqual(by["arm"]["parent"], "tower")
        self.assertEqual(by["slider"]["kind"], "slide")
        self.assertAlmostEqual(by["slider"]["rangeMeters"], 2.0, places=5)
        self.assertNotIn("kind", by["hook"])
        for p in parts["parts"]:
            self.assertTrue(os.path.isfile(os.path.join(path, p["modelPath"])), p)
        self.assertTrue(any("ball" in n for n in res["notes"]))
        self.assertTrue(any("Slider" in n for n in res["notes"]))

    def test_headless_main(self):
        crane()
        out = os.path.join(self.tmp.name, "out")
        with self.assertRaises(SystemExit) as e:
            simbox_export.main(["--out", out])
        self.assertEqual(e.exception.code, 0)
        report = json.load(open(os.path.join(out, "report.json"), encoding="utf-8"))
        self.assertEqual([b["id"] for b in report["bundles"]], ["bii.crane"])
        self.assertTrue(report["addon_version"])
        # a second export replaces the bundle; a folder that is no bundle is left alone
        with self.assertRaises(SystemExit):
            simbox_export.main(["--out", out])
        os.makedirs(os.path.join(self.tmp.name, "taken", "Crane"))
        with self.assertRaises(SystemExit) as e:
            simbox_export.main(["--out", os.path.join(self.tmp.name, "taken")])
        self.assertEqual(e.exception.code, 1)
        bpy.ops.wm.read_homefile(use_empty=True)
        with self.assertRaises(SystemExit) as e:
            simbox_export.main(["--out", out])
        self.assertEqual(e.exception.code, 2)

    def test_bad_id(self):
        root = crane()
        with self.assertRaises(RigError):
            rig.set_simbox(root, bundle_id="Not Valid")
        self.assertEqual(root.bii_rig.simbox_id, "")            # the bad id is not kept

    def test_axes_at_rest_while_previewed(self):
        root = truck_crane()
        rig.set_crane_hook(root, "HookPoint")
        rig.set_preview("Cab", 90)
        rig.set_preview("Boom", 40)
        bpy.context.view_layer.update()
        path = rig.export_simbox(root, self.tmp.name)["path"]
        joints = {j["Id"]: j for j in json.load(open(os.path.join(path, "high-rise.json")))["crane"]["Joints"]}
        self.assertVec(list(joints["boom"]["Axis"].values()), [1, 0, 0])
        self.assertVec(list(joints["tele"]["Axis"].values()), [0, 0, -1])
        self.assertEqual(joints["hook"]["AxisSpace"], "Global")
        self.assertAlmostEqual(bpy.data.objects["Cab"].bii_rig.get("_preview_angle", 0.0), math.pi / 2, places=3)
