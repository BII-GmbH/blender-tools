# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
import numpy as np
from mathutils import Matrix
from .cleanup import clean


def linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def assign(mesh, colors, cache):
    if not any(c is not None for c in colors):
        return
    if len(colors) != len(mesh.polygons):
        raise ValueError("Mismatched face colors")
    slots = {}
    for face, color in zip(mesh.polygons, colors):
        if color not in cache:
            label = (
                "Unstyled"
                if color is None
                else "#" + "".join(f"{round(c * 255):02X}" for c in color)
            )
            rgba = (0.8, 0.8, 0.8, 1) if color is None else (*map(linear, color), 1)
            mat = bpy.data.materials.new(label)
            cache[color] = mat
            mat.diffuse_color = rgba
            if not mat.use_nodes:
                mat.use_nodes = True
            mat.node_tree.nodes.get("Principled BSDF").inputs[
                "Base Color"
            ].default_value = rgba
        if color not in slots:
            slots[color] = len(slots)
            mesh.materials.append(cache[color])
        face.material_index = slots[color]


def add_mesh(data, scale, options, cache):
    vertices, faces, matrix, colors = data
    vertices /= scale
    matrix[:3, 3] /= scale
    # Keep survey offsets in double precision until the parent offset is removed.
    if options.center_origins:
        pivot = (vertices.min(axis=0) + vertices.max(axis=0)) * 0.5
        vertices -= pivot
        matrix[:3, 3] += matrix[:3, :3] @ pivot
    mesh = bpy.data.meshes.new("Mesh")
    try:
        mesh.from_pydata(vertices.tolist(), [], faces.tolist())
        assign(mesh, colors, cache)
        mesh.validate()
        if not mesh.polygons:
            raise ValueError("No valid triangles")
        messages = clean(mesh, options)
        points = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
        mesh.vertices.foreach_get("co", points)
        points = points.reshape(-1, 3)
        if options.center_origins:
            center = (points.min(axis=0) + points.max(axis=0)) * 0.5
            mesh.transform(Matrix.Translation((-center).tolist()))
            points -= center
            matrix[:3, 3] += matrix[:3, :3] @ center
        mesh.update()
        points = points @ matrix[:3, :3].T + matrix[:3, 3]
        world = points.min(axis=0), points.max(axis=0)
        return bpy.data.objects.new("Mesh", mesh), matrix, world, messages
    except Exception:
        bpy.data.meshes.remove(mesh)
        raise
