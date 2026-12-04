import bpy
import json
from pathlib import Path

from typing import Any
from mathutils import Matrix


GENERATOR = "Portal Crane Generator"


def json_parser() -> dict[str, Any]:
    blend_dir = Path(bpy.data.filepath).parent
    with (blend_dir/"config.json").open(encoding="utf-8") as f:
        parameters = json.load(f)
    return parameters


def set_geo_node_val(geo_node: Any, parameters: dict[str, Any]) -> None:
    for key, val in parameters.items():
        print(f"Setting value: {key} with value: {val}.")
        # Find geo socket
        socket = next(
            item for item in geo_node.node_group.interface.items_tree
            if item.item_type == 'SOCKET'
            and item.in_out == 'INPUT'
            and item.name == key
        )

        if hasattr(geo_node, "properties"):
            # 5.x.
            getattr(geo_node.properties.inputs, socket.identifier).value = val
        else:
            # 4.x.
            geo_node[socket.identifier] = val


def export_fbx(name: str, objects: list) -> None:
    path = bpy.path.abspath(f"//{name}.fbx")
    bpy.context.view_layer.update()
    for o in bpy.context.view_layer.objects:
        o.select_set(o in objects)
    bpy.ops.export_scene.fbx(
        filepath=path,
        use_selection=True,  # Only the parts, not the generator
        object_types={'MESH'},
        bake_anim=False,  # Export static geometry
    )


def create_parts(geometry: Any, parent: Any, keep: list) -> list:
    """One mesh object per part of the Geometry Nodes output (the "BII Part" nodes): named by
    the part, origin at the part's pivot, parented like the parts are nested."""
    instances = geometry.instances_pointcloud()
    if instances is None:
        return []
    references = geometry.instance_references()
    keep.append(references)  # their meshes are freed with them
    transforms = instances.attributes["instance_transform"].data
    indices = instances.attributes[".reference_index"].data
    objects = []
    for i in range(len(instances.points)):
        part = references[indices[i].value]
        mesh = part.mesh.copy() if part.mesh is not None and len(part.mesh.vertices) else None
        obj = bpy.data.objects.new(part.name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        local = Matrix([list(row) for row in transforms[i].value])
        obj.parent = parent
        obj.matrix_parent_inverse = Matrix()
        obj.matrix_basis = local
        objects += [obj] + create_parts(part, obj, keep)
    return objects


def main() -> None:
    generator = bpy.data.objects[GENERATOR]
    mod = generator.modifiers["Generator"]
    pars = json_parser()
    print(f"Active object {generator.name} with geo node {mod.node_group.name}")

    # Respect panels inside json
    for panel_name, panel_values in pars.items():
        set_geo_node_val(mod, panel_values)

    # recalc geo
    generator.update_tag(refresh={'DATA'})
    bpy.context.view_layer.update()

    print("Create the parts...")
    depsgraph = bpy.context.evaluated_depsgraph_get()
    keep = [bpy.types.GeometrySet.from_evaluated_object(generator.evaluated_get(depsgraph))]
    parts = create_parts(keep[0], None, keep)
    parts[0].matrix_basis = generator.matrix_world @ parts[0].matrix_basis

    export_fbx("portal_crane", parts)


if __name__ == '__main__':
    main()
