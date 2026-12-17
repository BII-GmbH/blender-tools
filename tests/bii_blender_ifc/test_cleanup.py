import bpy
import bmesh
from math import radians
from types import SimpleNamespace
from bl_ext.user_default.bii_blender_ifc.cleanup import clean
from bl_ext.user_default.bii_blender_ifc.mesh import assign

opt = SimpleNamespace(
    weld_seams=True, merge_distance=0.0, limited_dissolve=True, angle=radians(0.1)
)


def fixture(verts, faces):
    mesh = bpy.data.meshes.new("Fixture")
    mesh.from_pydata(verts, [], faces)
    messages = clean(mesh, opt)
    return mesh, messages


tri = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
sheet, msg = fixture(tri, [(0, 1, 2)])
assert len(sheet.polygons) == 1
props = bpy.ops.import_scene.bii_ifc.get_rna_type().properties
assert (
    props["near_origin"].default
    and props["near_origin"].name == "Place at World Origin"
)
assert props["weld_seams"].name == "Merge by Distance"
assert "recalculate" not in props and props["merge_distance"].default == 0
split = tri + [(0, 0, 1), (0.0001, 0, 0)]
faces = [(4, 1, 2), (0, 3, 1), (0, 2, 3), (1, 3, 2)]
for opt.merge_distance, expected in [(0, 5), (0.00005, 5), (0.0002, 4)]:
    result, msg = fixture(split, faces)
    assert len(result.vertices) == expected and len(result.polygons) == 4
    assert ("repaired" in msg) == (expected == 4)
for gap in [0, 0.00001]:
    separate, msg = fixture(
        tri + [(1, gap, 0), (0, 1 + gap, 0), (1, 1, 0)], [(0, 1, 2), (4, 3, 5)]
    )
    assert len(separate.vertices) == 6 and "unresolved" in msg
branch, msg = fixture(tri + [(0, -1, 0), (0, 0, 1)], [(0, 1, 2), (1, 0, 3), (0, 1, 4)])
assert "unresolved" in msg and len(branch.polygons) == 3
tetra = tri + [(0, 0, 1)]
inward = [(0, 1, 2), (0, 3, 1), (0, 2, 3), (1, 3, 2)]
solid, msg = fixture(tetra, inward)
bm = bmesh.new()
bm.from_mesh(solid)
assert bm.calc_volume(signed=True) < 0
bm.free()
nested, msg = fixture(
    tetra + [(x * 0.1 + 0.1, y * 0.1 + 0.1, z * 0.1 + 0.1) for x, y, z in tetra],
    inward + [tuple(i + 4 for i in reversed(face)) for face in inward],
)
assert len(nested.polygons) == 8
assign(separate, [None, (0.5, 0, 1)], {})
assert len(separate.materials) == 2 and separate.polygons[1].material_index == 1
print("FIXTURES PASS", bpy.app.version)


quad, messages = fixture(tri + [(1, 1, 0)], [(0, 1, 2), (2, 1, 3)])
assert len(quad.polygons) == 1 and len(quad.polygons[0].vertices) == 4
