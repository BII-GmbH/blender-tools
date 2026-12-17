import bpy
from pathlib import Path
import ifcopenshell.geom
import ifcopenshell.api.project as project
import ifcopenshell.api.root as api
import ifcopenshell.api.unit as unit
import ifcopenshell.api.context as context
import ifcopenshell.api.geometry as geometry
import ifcopenshell.api.feature as feature
import numpy as np
import bmesh


def sample(schema, prefix, styled=False, spatial=False):
    f = project.create_file(version=schema)
    if schema == "IFC2X3":
        import ifcopenshell.api.owner as owner

        owner.add_person_and_organisation(
            f, person=owner.add_person(f), organisation=owner.add_organisation(f)
        )
        owner.add_application(f)
    api.create_entity(f, ifc_class="IfcProject")
    unit.assign_unit(
        f, units=[unit.add_si_unit(f, unit_type="LENGTHUNIT", prefix=prefix)]
    )
    model = context.add_context(f, context_type="Model")
    body = context.add_context(
        f,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=model,
    )

    def box(kind, length, depth, height, x, y, z):
        obj = api.create_entity(f, ifc_class=kind, name="Sample")
        rep = geometry.add_wall_representation(
            f, context=body, length=length, thickness=depth, height=height
        )
        geometry.assign_representation(f, product=obj, representation=rep)
        matrix = np.array(
            [[0, -1, 0, x], [1, 0, 0, y], [0, 0, 1, z], [0, 0, 0, 1]], dtype=float
        )
        geometry.edit_object_placement(f, product=obj, matrix=matrix)
        return obj

    if spatial:
        building = box("IfcBuilding", 4, 2, 3, 10, 5, 0)
        box("IfcSpace", 4, 2, 3, 10, 5, 0)
        box("IfcAnnotation", 4, 2, 3, 10, 5, 0)
        box("IfcVirtualElement", 4, 2, 3, 10, 5, 0)
        site = api.create_entity(f, ifc_class="IfcSite")
        bounds = f.createIfcBoundingBox(f.createIfcCartesianPoint((0., 0., 0.)), 4., 2., 3.)
        rep = f.createIfcShapeRepresentation(body, "Box", "BoundingBox", [bounds])
        geometry.assign_representation(f, product=site, representation=rep)
        f.write(str(path))
        return f, building

    wall = box("IfcWall", 4, 0.2, 3, 10, 5, 0)
    opening = box("IfcOpeningElement", 1, 0.4, 1, 10.1, 6, 1)
    feature.add_feature(f, feature=opening, element=wall)
    box("IfcWindow", 1, 0.1, 1, 9.95, 6, 1)
    box("IfcSpace", 4, 4, 3, 10, 5, 0)
    if styled:
        color = f.createIfcColourRgb(None, 0.5, 0.25, 1.0)
        shading = f.createIfcSurfaceStyleShading(color)
        style = f.createIfcSurfaceStyle("Paint", "BOTH", [shading])
        f.createIfcStyledItem(
            wall.Representation.Representations[0].Items[0], [style], None
        )
    f.write(str(path))


path = Path(bpy.utils.user_resource("EXTENSIONS")).parent / "sample.ifc"


def run():
    return bpy.ops.import_scene.bii_ifc(filepath=str(path), near_origin=False)


for schema, prefix, scale in [("IFC4", "MILLI", 1), ("IFC2X3", None, 0.01)]:
    sample(schema, prefix)
    units = bpy.context.scene.unit_settings
    units.system = "METRIC"
    units.scale_length = scale
    before = set(bpy.data.objects)
    assert run() == {"FINISHED"}
    new = set(bpy.data.objects) - before
    assert len(new) == 3
    parent = bpy.context.active_object
    assert parent.type == "EMPTY" and len(parent.children) == 2
    new.remove(parent)
    wall = max(new, key=lambda o: o.dimensions.z)
    assert np.allclose(np.array(wall.matrix_world.translation) * scale, [9.9, 7, 1.5])
    assert np.allclose(np.array(wall.matrix_world.to_3x3())[:, 0], [0, 1, 0], atol=1e-5)
    bm = bmesh.new()
    bm.from_mesh(wall.data)
    assert abs(bm.calc_volume() * scale**3 - 2.2) < 0.001
    bm.free()
    assert all(
        o.name.startswith("Mesh") and not o.keys() and not o.data.materials for o in new
    )
for content in ["invalid", ifcopenshell.file().to_string()]:
    path.write_text(content)

    def state():
        return tuple(
            map(len, (bpy.data.objects, bpy.data.meshes, bpy.data.collections))
        )

    before = state()
    try:
        assert run() == {"CANCELLED"}
    except RuntimeError as err:
        assert "IFC import failed" in str(err)
    assert state() == before
print("PASS", bpy.app.version)


units.scale_length = 1
sample("IFC4", "MILLI", styled=True)


def import_wall(**options):
    assert bpy.ops.import_scene.bii_ifc(filepath=str(path), **options) == {"FINISHED"}
    parent = bpy.context.active_object
    assert bpy.context.selected_objects == [parent] and len(parent.children) == 2
    return max(parent.children, key=lambda o: o.dimensions.z)


raw = import_wall(
    near_origin=False,
    center_origins=False,
    limited_dissolve=False,
    import_materials=False,
)
fixed = import_wall()
assert fixed.parent.location.length == 0 and raw.parent.location.length > 0
assert not raw.data.materials and len(fixed.data.materials) == 1
mat = fixed.data.materials[0]
assert np.allclose(mat.diffuse_color, [0.21404114, 0.05087609, 1, 1])
assert np.allclose(
    mat.diffuse_color,
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value,
)
assert np.allclose(np.array(fixed.bound_box).mean(axis=0), 0, atol=1e-5)
for obj in (raw, fixed):
    points = np.array([obj.matrix_basis @ v.co for v in obj.data.vertices])
    assert np.allclose(points.min(axis=0), [-0.1, -2, -1.5], atol=1e-5)
    assert np.allclose(points.max(axis=0), [0.1, 2, 1.5], atol=1e-5)


model, building = sample("IFC4", None, spatial=True)
assert run() == {"FINISHED"}
child, = bpy.context.active_object.children
assert np.allclose(child.dimensions, [4, 2, 3])
building.Representation = None
model.write(str(path))
try:
    run()
except RuntimeError as err:
    assert "IfcBuilding" in str(err) and "IfcSpace" in str(err)
else:
    raise AssertionError("Expected a diagnostic listing skipped classes")
