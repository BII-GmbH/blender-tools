# SPDX-License-Identifier: GPL-3.0-or-later
import ifcopenshell
import ifcopenshell.geom as geom
import numpy as np


def colors(geometry):
    palette = []
    for style in geometry.materials:
        diffuse = style.diffuse or style.surface
        palette.append(tuple(diffuse.components) if diffuse is not None else None)
    return [
        palette[i] if 0 <= i < len(palette) else None for i in geometry.material_ids
    ]


def read(path, counts, progress, materials=True):
    model = ifcopenshell.open(path)
    products = []
    for item in model.by_type("IfcProduct"):
        if (
            not item.Representation
            or not (item.is_a("IfcElement") or item.is_a("IfcProxy"))
            or item.is_a("IfcFeatureElementSubtraction")
            or item.is_a("IfcVirtualElement")
        ):
            counts["skipped"] += 1
            continue
        products.append(item)
    if not products:
        return
    pending = {p.id() for p in products}
    settings = geom.settings()
    settings.set("apply-default-materials", False)
    iterator = geom.iterator(settings, model, 1, include=products)
    if iterator.initialize():
        while True:
            shape = iterator.get()
            if shape.id in pending:
                pending.remove(shape.id)
                try:
                    # Read the native buffers directly. util.shape imports Shapely and GEOS.
                    geometry = shape.geometry
                    vertices = (
                        np.frombuffer(geometry.verts_buffer, "d").reshape(-1, 3).copy()
                    )
                    faces = (
                        np.frombuffer(geometry.faces_buffer, "i").reshape(-1, 3).copy()
                    )
                    matrix = (
                        np.frombuffer(shape.transformation_buffer, "d")
                        .reshape(4, 4, order="F")
                        .copy()
                    )
                except (AttributeError, RuntimeError, TypeError, ValueError) as error:
                    print(f"IFC product {shape.id}: {error}")
                    counts["failed"] += 1
                else:
                    if len(faces):
                        try:
                            rgb = colors(shape.geometry) if materials else []
                        except (AttributeError, TypeError, RuntimeError):
                            counts["style_errors"] += 1
                            rgb = []
                        yield vertices, faces, matrix, rgb
                    else:
                        counts["skipped"] += 1
            progress(iterator.progress())
            if not iterator.next():
                break
    counts["failed"] += len(pending)
