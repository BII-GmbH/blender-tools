"""File > Import > Plan: PDF, TIFF, PNG or JPEG plans as scaled reference planes.

The plan becomes a plane object. Its mesh is in paper meters (1 mm on the
sheet = 0.001), the object scale is the Maßstab, so 1:1000 is scale 1000
and the plane has its true size in the scene.

A Geometry Nodes modifier sets the UV map from the vertex positions. The
mesh outline is therefore the crop: move or cut its edges in Edit Mode and
the image stays in place. "Full Sheet" shows the whole sheet, for example to
read the Legende, without touching the crop.

Georeferencing and aligning are in plan_georef.py.
"""

import math
import os
import tempfile
import traceback

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       FloatVectorProperty, IntProperty, PointerProperty, StringProperty)
from bpy_extras.io_utils import ImportHelper

from . import plan_geo, plan_gpu

NODE_GROUP = "BII Plan Sheet"
MODIFIER = "BII Plan Sheet"
OPACITY_NODE = "Opacity"
BACKGROUND_NODE = "Background"
SHEET_TOLERANCE = 1e-5  # paper meters a vertex may lie outside the sheet
RESOLUTIONS = [
    ('16384', "16384 px (full)", "Long side 16384 pixels, the most GPUs show. About 1 GB of "
     "RAM for a full A0 sheet"),
    ('8192', "8192 px", "Long side 8192 pixels, a quarter of the memory of 16384. Enough to "
     "read most plans"),
    ('4096', "4096 px", "Long side 4096 pixels"),
    ('2048', "2048 px", "Long side 2048 pixels, for overview plans"),
    ('1024', "1024 px", "Long side 1024 pixels"),
]
CHECK_GPU_DESCRIPTION = ("Import only what fits into the GPU memory that is left. Blender "
                         "crashes when the viewport draws more plans than the GPU can hold")


def gpu_shortage(path, page_index, dpi, long_side):
    """None if the plan fits into the GPU memory left, else the reason it does not."""
    from . import plan_raster
    try:
        w, h = plan_raster.pixel_size(path, page_index, dpi, plan_raster.MAX_SIDE)
    except Exception:  # unreadable: the import itself reports it
        return None
    factor = min(1.0, long_side / max(w, h))
    need = plan_gpu.texture_megabytes(w * factor, h * factor)
    left, how = plan_gpu.budget()
    if need <= left:
        return None
    text = (f"Not enough GPU memory for {os.path.basename(path)}: it needs about {need:.0f} MB "
            f"at {long_side} px, {max(0.0, left):.0f} MB are left ({how}). ")
    fit = plan_gpu.fitting_resolution(w, h, left, [int(r[0]) for r in RESOLUTIONS])
    if fit and fit < long_side:
        text += f"At {fit} px it fits. "
    return text + plan_gpu.advice() + ". Blender would crash drawing it"


# ---------------------------------------------------------------- properties

def _redraw(self, context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _crs_changed(self, context):
    # Guesses are positions in the old system: take them again in the new one.
    from . import plan_georef
    obj = self.id_data
    if obj and context and context.scene:
        try:
            plan_georef.refresh_guesses(context.scene, obj, self)
        except ValueError:
            pass
    _points_changed(self, context)


def _points_changed(self, context):
    from . import plan_georef
    obj = self.id_data
    if obj and getattr(obj, "bii_plan", None):
        plan_georef.update_residuals(obj.bii_plan)
    _redraw(self, context)


AXES = ("easting", "northing")

# Where a Rechtswert or Hochwert comes from. Only READ values decide the fit;
# GUESSED ones (from the scene position or predicted from the other points)
# only fill in what the read values leave open; EMPTY ones take no part.
VALUE_STATES = [
    ('EMPTY', "Empty", "No value entered"),
    ('READ', "Read", "Read from the plan"),
    ('GUESSED', "Guessed", "A guess: from where the plan lies in the scene, or predicted "
     "from the other points"),
]


def set_point_value(point, axis, value, state):
    """Set the "easting" or "northing" of a PlanPoint from code, with its state.

    Typing a value in the sidebar marks it as read from the plan: the value's
    update sets its state. Code sets values through this function, which sets
    the state after the value.
    """
    setattr(point, axis, value)
    setattr(point, axis + "_state", state if value else 'EMPTY')


def _value_edited(axis):
    def update(self, context):
        # A typed value is read from the plan; 0 clears it.
        state = 'READ' if getattr(self, axis) else 'EMPTY'
        if getattr(self, axis + "_state") != state:
            setattr(self, axis + "_state", state)
        _points_changed(self, context)
    return update


def _guess_flag(axis):
    """Get and set of the "?" toggle: GUESSED <-> READ. An empty value stays empty."""
    def get(self):
        return getattr(self, axis + "_state") == 'GUESSED'

    def set(self, value):
        if getattr(self, axis + "_state") != 'EMPTY':
            setattr(self, axis + "_state", 'GUESSED' if value else 'READ')
    return get, set


_easting_guess = _guess_flag("easting")
_northing_guess = _guess_flag("northing")


class PlanPoint(bpy.types.PropertyGroup):
    """A grid cross: its position on the sheet and its plan coordinates."""
    x: FloatProperty(name="Sheet X", subtype='DISTANCE', precision=5)
    y: FloatProperty(name="Sheet Y", subtype='DISTANCE', precision=5)
    # Whole meters as integers: a 32-bit float cannot hold 5437550 exactly.
    easting: IntProperty(name="Rechtswert", description="Easting printed on the plan, "
                         "with the zone digits in front (e.g. 4590250)",
                         update=_value_edited("easting"))
    northing: IntProperty(name="Hochwert", description="Northing printed on the plan",
                          update=_value_edited("northing"))
    easting_state: EnumProperty(items=VALUE_STATES, default='EMPTY', update=_points_changed)
    northing_state: EnumProperty(items=VALUE_STATES, default='EMPTY', update=_points_changed)
    easting_guessed: BoolProperty(
        name="Rechtswert Guessed", get=_easting_guess[0], set=_easting_guess[1],
        update=_points_changed,
        description="The Rechtswert is a guess, not read from the plan. Guesses only decide "
        "what the values read from the plan leave open. Click to confirm it as read from "
        "the plan; typing a value does the same")
    northing_guessed: BoolProperty(
        name="Hochwert Guessed", get=_northing_guess[0], set=_northing_guess[1],
        update=_points_changed,
        description="The Hochwert is a guess, not read from the plan. Guesses only decide "
        "what the values read from the plan leave open. Click to confirm it as read from "
        "the plan; typing a value does the same")
    use: BoolProperty(name="Use", default=True, description="Use this point for the fit",
                      update=_points_changed)
    residual: FloatProperty(name="Residual", description="Distance between the entered and "
                            "the fitted position, in meters", default=-1.0)


class AlignPair(bpy.types.PropertyGroup):
    """A point on the sheet and the scene point it should go to."""
    x: FloatProperty(name="Sheet X", subtype='DISTANCE', precision=5)
    y: FloatProperty(name="Sheet Y", subtype='DISTANCE', precision=5)
    target: FloatVectorProperty(name="Target", subtype='TRANSLATION', size=3,
                                description="Scene position of this point", update=_redraw)
    residual: FloatProperty(name="Residual", default=-1.0)


def _get_massstab(self):
    return self.id_data.scale[0]


def _set_massstab(self, value):
    self.id_data.scale = (value, value, value)


def _set_orientation(self, context):
    obj = self.id_data
    rot = obj.rotation_euler
    obj.rotation_euler = (math.pi / 2 if self.orientation == 'UPRIGHT' else 0.0, 0.0, rot[2])


def _set_full_sheet(self, context):
    mod = self.id_data.modifiers.get(MODIFIER)
    if mod:
        _set_modifier_input(mod, "Full Sheet", self.full_sheet)
        self.id_data.update_tag()
    _redraw(self, context)


def own_material(obj):
    """The plan's material, copied first if another plan uses it too.

    Shift+D links the material by default, so without the copy the Opacity
    and Background of one plan would change its copies as well. The Geometry
    Nodes modifier sets the material, so the copy goes there.
    """
    pg = obj.bii_plan
    mat = pg.material
    if mat is None:
        return None
    if not any(o is not obj and o.bii_plan.material == mat
               for o in bpy.data.objects if o.bii_plan.is_plan):
        return mat
    copy = mat.copy()
    pg.material = copy
    mod = obj.modifiers.get(MODIFIER)
    if mod:
        _set_modifier_input(mod, "Material", copy)
    if obj.data.users == 1:  # not a linked duplicate (Alt+D): its slots are its own
        for i, slot_mat in enumerate(obj.data.materials):
            if slot_mat == mat:
                obj.data.materials[i] = copy
    obj.update_tag()
    return copy


def _set_opacity(self, context):
    mat = own_material(self.id_data)
    if mat is None:
        return
    mat.node_tree.nodes[OPACITY_NODE].outputs[0].default_value = self.opacity
    # Solid view does not run the shader; it takes the opacity from the
    # material's viewport color.
    mat.diffuse_color = (1.0, 1.0, 1.0, self.opacity)


def _set_background(self, context):
    mat = own_material(self.id_data)
    if mat is None:
        return
    mat.node_tree.nodes[BACKGROUND_NODE].outputs[0].default_value = self.background
    update_solid_paper(self)


def update_solid_paper(pg):
    """Solid view cuts the image off at its alpha instead of blending it:
    from Background 0.5 on, it shows the image without alpha, with its paper.
    Copies of a plan share its image, so in Solid view they show the paper
    alike."""
    if pg.image is not None:
        pg.image.alpha_mode = 'NONE' if pg.background >= 0.5 else 'STRAIGHT'


def stored_path(path, blend_path=None):
    """How a plan stores the path of a file: relative ("//...") if the file lies in
    the folder of the .blend file or below it, else absolute.

    The relative path keeps working when the folder moves or goes to another
    PC with the .blend file. blend_path: the .blend file the path is for,
    default the open one; unsaved, the path stays absolute.
    """
    if not path:
        return ""
    blend = bpy.data.filepath if blend_path is None else blend_path
    path = absolute_path(path)
    if blend:
        folder = os.path.dirname(os.path.abspath(blend))
        try:
            rel = os.path.relpath(path, folder)
        except ValueError:  # another drive
            return path
        if rel != os.pardir and not rel.startswith(os.pardir + os.sep):
            return "//" + rel.replace(os.sep, "/")
    return path


def absolute_path(path, blend_path=None):
    """The absolute path of a stored path ("//" is the folder of blend_path, default
    the open .blend file)."""
    if not path:
        return ""
    start = os.path.dirname(os.path.abspath(blend_path)) if blend_path else None
    return os.path.normpath(bpy.path.abspath(path, start=start))


# Blender 4.5+ warns about "//" in path properties without this option (4.2 lacks it).
RELATIVE_PATH = ({'PATH_SUPPORTS_BLEND_RELATIVE'}
                 if "is_path_supports_blend_relative" in bpy.types.Property.bl_rna.properties
                 else set())
_saving = False  # the save handlers store paths for another .blend location


def _source_changed(self, context):
    # A path typed or browsed in the panel: relative if it lies below the .blend file.
    if _saving:
        return
    stored = stored_path(self.source)
    if stored != self.source:
        self.source = stored


class PlanSettings(bpy.types.PropertyGroup):
    is_plan: BoolProperty()
    source: StringProperty(
        name="Original", subtype='FILE_PATH', update=_source_changed, options=RELATIVE_PATH,
        description="The file the plan was imported from. Relative (//) if it lies in the "
        "folder of the .blend file or below it")
    image: PointerProperty(type=bpy.types.Image)
    material: PointerProperty(type=bpy.types.Material)
    width: FloatProperty(name="Sheet Width", subtype='DISTANCE', precision=4,
                         description="Paper width of the sheet")
    height: FloatProperty(name="Sheet Height", subtype='DISTANCE', precision=4,
                          description="Paper height of the sheet")
    dpi: FloatProperty(name="Resolution", description="Pixels per inch of the sheet")
    massstab: FloatProperty(
        name="Maßstab", description="Scale of the plan, 1:x. Sets the object scale",
        get=_get_massstab, set=_set_massstab, min=1e-6, soft_min=1, soft_max=100000,
        precision=1, step=100)
    orientation: EnumProperty(
        name="Orientation",
        items=[('FLAT', "Flat", "Lageplan: lies on the ground (XY)"),
               ('UPRIGHT', "Upright", "Ansicht or Schnitt: stands upright (XZ)")],
        update=_set_orientation)
    full_sheet: BoolProperty(name="Full Sheet", description="Show the whole sheet, "
                             "for example the Legende, instead of the cropped part",
                             update=_set_full_sheet)
    opacity: FloatProperty(name="Opacity", min=0, max=1, default=1, subtype='FACTOR',
                           update=_set_opacity,
                           description="Opacity of the whole plan")
    background: FloatProperty(
        name="Background", min=0, max=1, default=0, subtype='FACTOR', update=_set_background,
        description="Opacity of the white paper. 0: the plan lies on the scene like a print "
        "on tracing paper (white vanishes, colors tint what is below). 1: the plan as "
        "printed. Solid view shows the paper from 0.5 on")
    page: IntProperty(default=1, min=1, description="PDF page of the plan")
    export_key: StringProperty(description="Image, Opacity and Background the export image was "
                               "baked with (Bake for Export)")
    rotation: IntProperty(default=0, description="Clockwise turn (0, 90, 180, 270) applied to the "
                          "original file at import")
    full_png: StringProperty(
        subtype='FILE_PATH', options=RELATIVE_PATH, description="The plan's PNG at its import resolution, kept when "
        "the resolution was lowered: the source for going back up if the original file is "
        "gone")

    crs: EnumProperty(name="Coordinates", items=plan_geo.CRS_ITEMS, default='DB_REF',
                      update=_crs_changed,
                      description="Coordinate system of the grid crosses on the plan")
    utm_zone: IntProperty(name="UTM Zone", min=1, max=60, default=32, update=_crs_changed,
                          description="UTM zone, for eastings without the zone in front")
    snap: BoolProperty(name="Snap to Crosses", default=False,
                       description="Move each clicked point to the center of the nearest "
                       "dark mark, meant for grid crosses that stand alone. Lines or text "
                       "near the cross can pull the point off")
    grid_spacing: IntProperty(name="Grid Spacing", min=0, default=100, update=_redraw,
                              description="Distance between grid crosses in meters. "
                              "0: from the entered coordinates")
    show_grid: BoolProperty(name="Show Grid", default=True, update=_redraw,
                            description="Draw the grid that follows from the points, "
                            "to check them against the crosses on the plan")
    points: CollectionProperty(type=PlanPoint)
    point_index: IntProperty()

    pairs: CollectionProperty(type=AlignPair)
    pair_index: IntProperty()
    fit_scale: BoolProperty(name="Fit Scale", default=False,
                            description="Align to Scene and Align by Kilometrierung also "
                            "measure the Maßstab from the points and scale the plan, as Place "
                            "in Scene does. Off keeps the Maßstab")


# ---------------------------------------------------------------- several plans

def is_plan(obj):
    return obj is not None and getattr(obj, "bii_plan", None) is not None and obj.bii_plan.is_plan


def selected_plans(context):
    """The selected plans, the active one first (also when it is not selected)."""
    active = context.object
    plans = [active] if is_plan(active) else []
    plans += [o for o in context.selected_objects if is_plan(o) and o != active]
    return plans


def values_differ(plans, name):
    """True if the plans have different values of a PlanSettings property."""
    values = {getattr(o.bii_plan, name) for o in plans}
    if all(isinstance(v, float) for v in values):
        values = {round(v, 4) for v in values}
    return len(values) > 1


def _all_plans(name, items=None, default=0.0):
    """get / set of a PlanMultiSettings property: reads the active plan, sets all
    selected plans. items: the enum items, whose index get and set use. default:
    the value without a selected plan."""
    def get(self):
        plans = selected_plans(bpy.context)
        value = getattr(plans[0].bii_plan, name) if plans else None
        if items is not None:
            keys = [i[0] for i in items]
            return keys.index(value) if value in keys else 0
        return value if value is not None else default

    def set(self, value):
        if items is not None:
            value = items[value][0]
        for o in selected_plans(bpy.context):
            if getattr(o.bii_plan, name) != value:
                setattr(o.bii_plan, name, value)
    return get, set


ORIENTATIONS = [('FLAT', "Flat", "Lageplan: lies on the ground (XY)"),
                ('UPRIGHT', "Upright", "Ansicht or Schnitt: stands upright (XZ)")]


class PlanMultiSettings(bpy.types.PropertyGroup):
    """The settings of all selected plans at once, for the sidebar with several plans
    selected. Shows the active plan's values; a change goes to all of them.

    On the scene, not the window manager, so a change makes an undo step."""
    massstab: FloatProperty(name="Maßstab", description="Scale of the selected plans, 1:x",
                            get=_all_plans("massstab", default=1000.0)[0],
                            set=_all_plans("massstab")[1],
                            min=1e-6, soft_min=1, soft_max=100000, precision=1, step=100)
    orientation: EnumProperty(name="Orientation", items=ORIENTATIONS,
                              get=_all_plans("orientation", ORIENTATIONS)[0],
                              set=_all_plans("orientation", ORIENTATIONS)[1])
    opacity: FloatProperty(name="Opacity", min=0, max=1, subtype='FACTOR',
                           get=_all_plans("opacity", default=1.0)[0], set=_all_plans("opacity")[1],
                           description="Opacity of the selected plans")
    background: FloatProperty(name="Background", min=0, max=1, subtype='FACTOR',
                              get=_all_plans("background")[0], set=_all_plans("background")[1],
                              description="Opacity of the white paper of the selected plans")
    full_sheet: BoolProperty(name="Full Sheet", get=_all_plans("full_sheet", default=False)[0],
                             set=_all_plans("full_sheet")[1],
                             description="Show the whole sheets instead of their cropped parts")


# ---------------------------------------------------------------- sheet setup

def _socket(interface, name, in_out, socket_type):
    return interface.new_socket(name=name, in_out=in_out, socket_type=socket_type)


def _set_modifier_input(mod, name, value):
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.name == name:
            if hasattr(mod, "properties"):  # Blender 5.2+: inputs are RNA, not ID properties
                getattr(mod.properties.inputs, item.identifier).value = value
            else:
                mod[item.identifier] = value
            return


def _value_input(node):
    sockets = [s for s in node.inputs if s.name == "Value"]
    enabled = [s for s in sockets if getattr(s, "enabled", True)]
    return (enabled or sockets)[0]


def sheet_node_group():
    """Geometry Nodes group that sets the UV map from positions.

    UV = position / sheet size, so editing the mesh crops the image instead
    of moving it. "Full Sheet" replaces the mesh with the whole sheet.
    """
    ng = bpy.data.node_groups.get(NODE_GROUP)
    if ng:
        return ng
    ng = bpy.data.node_groups.new(NODE_GROUP, 'GeometryNodeTree')
    _socket(ng.interface, "Geometry", 'INPUT', 'NodeSocketGeometry')
    _socket(ng.interface, "Width", 'INPUT', 'NodeSocketFloat')
    _socket(ng.interface, "Height", 'INPUT', 'NodeSocketFloat')
    _socket(ng.interface, "Full Sheet", 'INPUT', 'NodeSocketBool')
    _socket(ng.interface, "Material", 'INPUT', 'NodeSocketMaterial')
    _socket(ng.interface, "Geometry", 'OUTPUT', 'NodeSocketGeometry')
    nodes, links = ng.nodes, ng.links
    gin = nodes.new('NodeGroupInput')
    gout = nodes.new('NodeGroupOutput')

    grid = nodes.new('GeometryNodeMeshGrid')
    grid.inputs["Vertices X"].default_value = 2
    grid.inputs["Vertices Y"].default_value = 2
    links.new(gin.outputs["Width"], grid.inputs["Size X"])
    links.new(gin.outputs["Height"], grid.inputs["Size Y"])
    half_w = nodes.new('ShaderNodeMath')
    half_w.operation = 'MULTIPLY'
    half_w.inputs[1].default_value = 0.5
    links.new(gin.outputs["Width"], half_w.inputs[0])
    half_h = nodes.new('ShaderNodeMath')
    half_h.operation = 'MULTIPLY'
    half_h.inputs[1].default_value = 0.5
    links.new(gin.outputs["Height"], half_h.inputs[0])
    offset = nodes.new('ShaderNodeCombineXYZ')
    links.new(half_w.outputs[0], offset.inputs["X"])
    links.new(half_h.outputs[0], offset.inputs["Y"])
    move = nodes.new('GeometryNodeTransform')
    links.new(grid.outputs["Mesh"], move.inputs["Geometry"])
    links.new(offset.outputs[0], move.inputs["Translation"])

    switch = nodes.new('GeometryNodeSwitch')
    switch.input_type = 'GEOMETRY'
    links.new(gin.outputs["Full Sheet"], switch.inputs["Switch"])
    links.new(gin.outputs["Geometry"], switch.inputs["False"])
    links.new(move.outputs["Geometry"], switch.inputs["True"])

    position = nodes.new('GeometryNodeInputPosition')
    sep = nodes.new('ShaderNodeSeparateXYZ')
    links.new(position.outputs[0], sep.inputs[0])
    u = nodes.new('ShaderNodeMath')
    u.operation = 'DIVIDE'
    links.new(sep.outputs["X"], u.inputs[0])
    links.new(gin.outputs["Width"], u.inputs[1])
    v = nodes.new('ShaderNodeMath')
    v.operation = 'DIVIDE'
    links.new(sep.outputs["Y"], v.inputs[0])
    links.new(gin.outputs["Height"], v.inputs[1])
    uv = nodes.new('ShaderNodeCombineXYZ')
    links.new(u.outputs[0], uv.inputs["X"])
    links.new(v.outputs[0], uv.inputs["Y"])

    store = nodes.new('GeometryNodeStoreNamedAttribute')
    store.data_type = 'FLOAT2'
    store.domain = 'CORNER'
    store.inputs["Name"].default_value = "UVMap"
    links.new(switch.outputs[0], store.inputs["Geometry"])
    links.new(uv.outputs[0], _value_input(store))

    set_mat = nodes.new('GeometryNodeSetMaterial')
    links.new(store.outputs["Geometry"], set_mat.inputs["Geometry"])
    links.new(gin.outputs["Material"], set_mat.inputs["Material"])

    links.new(set_mat.outputs["Geometry"], gout.inputs[0])

    for i, node in enumerate((gin, grid, half_w, half_h, offset, move, switch, position,
                              sep, u, v, uv, store, set_mat, gout)):
        node.location = (i * 180 - 1200, (i % 3) * -160)
    return ng


def plan_material(name, image):
    """Unlit material that lays the plan on the scene like a print on tracing paper.

    Background 0: Transparent BSDF tinted with the plan's colors, which
    multiplies the scene behind it with the plan (white vanishes, black
    stays black, colors tint). Background 1: the plan's colors, opaque.
    Opacity fades all of it. The image's own colors are used unchanged, in
    every color space step, so nothing gets washed out. Its alpha is only for
    Solid view.
    """
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.use_backface_culling = False
    mat.surface_render_method = 'BLENDED'  # colored transparency needs Blended
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    tex = nodes.new('ShaderNodeTexImage')
    tex.image = image
    tex.extension = 'CLIP'
    tex.location = (-700, 0)
    background = nodes.new('ShaderNodeValue')
    background.name = background.label = BACKGROUND_NODE
    background.outputs[0].default_value = 0.0
    background.location = (-450, 250)
    opacity = nodes.new('ShaderNodeValue')
    opacity.name = opacity.label = OPACITY_NODE
    opacity.outputs[0].default_value = 1.0
    opacity.location = (-200, 350)

    # The alpha (paper, for Solid view) blacks out the color the texture
    # gives: lay the image over white again, which is the paper it was on.
    on_white = nodes.new('ShaderNodeMix')
    on_white.data_type = 'RGBA'
    on_white.location = (-450, 200)
    sockets = {sock.identifier: sock for sock in on_white.inputs}
    links.new(tex.outputs["Alpha"], sockets["Factor_Float"])
    sockets["A_Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(tex.outputs["Color"], sockets["B_Color"])
    color = next(sock for sock in on_white.outputs if sock.identifier == "Result_Color")

    tint = nodes.new('ShaderNodeBsdfTransparent')
    tint.location = (-450, 50)
    links.new(color, tint.inputs["Color"])
    emission = nodes.new('ShaderNodeEmission')
    emission.location = (-450, -100)
    links.new(color, emission.inputs["Color"])
    paper = nodes.new('ShaderNodeMixShader')
    paper.location = (-200, 100)
    links.new(background.outputs[0], paper.inputs[0])
    links.new(tint.outputs[0], paper.inputs[1])
    links.new(emission.outputs[0], paper.inputs[2])

    clear = nodes.new('ShaderNodeBsdfTransparent')
    clear.location = (-200, -100)
    fade = nodes.new('ShaderNodeMixShader')
    fade.location = (50, 100)
    links.new(opacity.outputs[0], fade.inputs[0])
    links.new(clear.outputs[0], fade.inputs[1])
    links.new(paper.outputs[0], fade.inputs[2])
    out = nodes.new('ShaderNodeOutputMaterial')
    out.location = (250, 100)
    links.new(fade.outputs[0], out.inputs["Surface"])
    add_export_shader(mat)
    return mat


EXPORT_SHADER = "Export Shader"
EXPORT_OUTPUT = "Export Output"
EXPORT_IMAGE = "Export Image"


def add_export_shader(mat):
    """Add a Principled BSDF with the plan image as Base Color, for FBX export.

    The FBX exporter reads a material only as a Principled BSDF linked to a
    Material Output; the plan's own shader (a tinted Transparent BSDF and an
    Emission) means nothing to it, so the texture got lost. The Principled
    BSDF goes to a second Material Output that is not the active one, so
    Blender still draws and renders the plan's own shader. The export
    shader has its own image node: the plan's image until Bake for Export
    (bake_export) gives it an image with Opacity and Background baked in.
    Returns True if something was added.
    """
    if mat is None or mat.node_tree is None:
        return False
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    tex = next((n for n in nodes if n.type == 'TEX_IMAGE' and n.name != EXPORT_IMAGE), None)
    if tex is None:
        return False
    bsdf = nodes.get(EXPORT_SHADER)
    if bsdf is not None:
        if nodes.get(EXPORT_IMAGE) is not None:
            return False
        # an older plan: its export shader took the plan's own image node
        export_tex = _export_image_node(nodes, tex)
        links.new(export_tex.outputs["Color"], bsdf.inputs["Base Color"])
        nodes.active = tex
        return True
    outputs = [n for n in nodes if n.type == 'OUTPUT_MATERIAL']
    active = next((n for n in outputs if n.is_active_output), outputs[0] if outputs else None)
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.name = bsdf.label = EXPORT_SHADER
    bsdf.location = (-200, -350)
    bsdf.inputs["Roughness"].default_value = 1.0
    export_tex = _export_image_node(nodes, tex)
    links.new(export_tex.outputs["Color"], bsdf.inputs["Base Color"])
    out = nodes.new('ShaderNodeOutputMaterial')
    out.name = out.label = EXPORT_OUTPUT
    out.location = (250, -350)
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    out.is_active_output = False
    if active is not None:
        active.is_active_output = True
    nodes.active = tex  # the image Solid view shows with Color: Texture
    return True


def _export_image_node(nodes, tex):
    node = nodes.new('ShaderNodeTexImage')
    node.name = node.label = EXPORT_IMAGE
    node.image = tex.image
    node.extension = 'CLIP'
    node.location = (-450, -350)
    return node


def export_key(pg):
    """What a baked export image depends on: the plan's image and its Opacity
    and Background."""
    if pg.image is None:
        return ""
    return f"{pg.image.name}|{pg.image.size[0]}x{pg.image.size[1]}|{pg.opacity:.3f}|{pg.background:.3f}"


def _own_bake(mat, image):
    """True if image is a bake that only mat's export image node uses. A copy
    of a plan (Shift+D, then its own material) starts with the bake of the
    plan it was copied from: that one is not its own."""
    if image is None:
        return False
    for other in bpy.data.materials:
        if other is mat or other.node_tree is None:
            continue
        node = other.node_tree.nodes.get(EXPORT_IMAGE)
        if node is not None and node.image == image:
            return False
    return True


def export_baked(obj):
    """True if the plan's export image is baked with its current settings."""
    pg = obj.bii_plan
    node = pg.material.node_tree.nodes.get(EXPORT_IMAGE) if pg.material else None
    return bool(pg.export_key) and pg.export_key == export_key(pg) and node is not None \
        and node.image is not None and node.image != pg.image and _own_bake(pg.material, node.image)


def bake_pixels(rgb, opacity, background):
    """RGBA (or LA) uint8 pixels of a plan as Blender draws it, for export.

    rgb: uint8 array (h, w, 3) or (h, w) of the plan on its white paper.
    The shader multiplies the scene with the plan (Background 0) or covers
    it (Background 1). An image can only be laid over the scene, so the
    multiply becomes the color (c - m) / (1 - m) with alpha 1 - m, m the
    darkest channel of c. For black, white and grays that is the multiply
    exactly: black stays black and opaque, white vanishes. Colored lines
    keep their hue but cover the scene instead of tinting it. Background b
    mixes that with the opaque plan:
    alpha = 1 - (1 - b) m, color = (c - (1 - b) m) / alpha. Opacity scales
    the alpha. Done in row blocks to keep the memory low.

    Fully transparent pixels (the paper at Background 0) have no color of
    their own. Programs filter the texture, which mixes a line's pixels with
    their neighbors: a white neighbor would give the lines a light outline.
    So they take the color of the lines next to them (pad_transparent).
    """
    import numpy as np
    gray = rgb.ndim == 2
    h = rgb.shape[0]
    out = np.empty(rgb.shape[:2] + ((2,) if gray else (4,)), dtype=np.uint8)
    rows = max(1, 4_000_000 // max(1, rgb.shape[1]))
    for y in range(0, h, rows):
        c = rgb[y:y + rows].astype(np.float32) / 255.0
        m = c if gray else c.min(axis=2)
        t = (1.0 - background) * m
        alpha = 1.0 - t
        safe = np.maximum(alpha, 1e-6)
        color = (c - t) / safe if gray else (c - t[..., None]) / safe[..., None]
        color = np.where((alpha > 1e-6) if gray else (alpha > 1e-6)[..., None], color, 0.0)
        out[y:y + rows, ..., :-1] = np.clip(color * 255.0 + 0.5, 0, 255).astype(np.uint8).reshape(
            out[y:y + rows, ..., :-1].shape)
        out[y:y + rows, ..., -1] = np.clip(alpha * opacity * 255.0 + 0.5, 0, 255).astype(np.uint8)
    pad_transparent(out)
    return out


PAD_PIXELS = 4


def pad_transparent(out, passes=PAD_PIXELS):
    """Give the fully transparent pixels of RGBA/LA uint8 pixels (in place)
    the mean color of their neighbors that have one, growing passes pixels
    out from the lines; black beyond. Texture filtering then mixes a line
    only with its own color, not with the paper's. In row blocks with a
    margin of passes rows, to keep the memory low on large plans."""
    h = out.shape[0]
    rows = max(1, 2_000_000 // max(1, out.shape[1]))
    for y in range(0, h, rows):
        y0, y1 = max(0, y - passes), min(h, y + rows + passes)
        block = out[y0:y1].copy()
        _pad_block(block, passes)
        out[y:y + rows] = block[y - y0:y - y0 + min(rows, h - y)]


def _pad_block(out, passes):
    import numpy as np
    empty = out[..., -1] == 0
    if not empty.any():
        return
    h, w = empty.shape
    color = out[..., :-1]
    color[empty] = 0
    have = ~empty
    for _ in range(passes):
        acc = np.zeros(color.shape, dtype=np.uint16)
        n = np.zeros((h, w), dtype=np.uint8)
        for dst, src in (((slice(1, None), slice(None)), (slice(None, -1), slice(None))),
                         ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
                         ((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                         ((slice(None), slice(None, -1)), (slice(None), slice(1, None)))):
            ok = have[src]
            acc[dst] += color[src] * ok[..., None]
            n[dst] += ok
        new = ~have & (n > 0)
        if not new.any():
            break
        color[new] = (acc[new] + n[new][:, None] // 2) // n[new][:, None]
        have |= new


def bake_export(obj):
    """Bake the plan's Opacity and Background into its export image: a PNG
    "<material>_export.png" next to the plan's image (packed, like the plan's
    image, if that is packed), used only by the export shader. Blender keeps
    drawing the plan's own image and shader. Raises OSError if the plan's
    image cannot be read."""
    import io
    import numpy as np
    from PIL import Image
    from . import plan_raster
    pg = obj.bii_plan
    mat = own_material(obj)
    image = pg.image
    if mat is None or image is None:
        raise OSError(f"{obj.name} has no plan image")
    add_export_shader(mat)
    node = mat.node_tree.nodes.get(EXPORT_IMAGE)
    if node is None:
        raise OSError(f"the material of {obj.name} has no plan image node")
    path = _image_file(image)
    if path is None and image.packed_file is None:
        raise OSError(f"the image of {obj.name} is missing: Relink it first")
    with plan_raster._large_images():
        source = Image.open(path if path else io.BytesIO(bytes(image.packed_file.data)))
        source.load()
    gray = source.mode in ("1", "L", "LA", "P")
    if source.mode == "P":
        source = source.convert("RGBA")  # the paper's transparent palette entry is white
    rgb = np.asarray(source.convert("L" if gray else "RGB"))
    del source
    pixels = bake_pixels(rgb, pg.opacity, pg.background)
    del rgb
    name = mat.name[:50] + " export"
    stem = bpy.path.clean_name(mat.name) + "_export.png"  # material names are unique
    if path:
        out = os.path.join(os.path.dirname(path), stem)
    else:
        folder = os.path.join(tempfile.gettempdir(), "bii_plans")
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, stem)
    Image.fromarray(pixels, "LA" if gray else "RGBA").save(out)
    del pixels
    old = node.image
    baked = old if old is not None and old != image and _own_bake(mat, old) else None
    if baked is None:
        baked = bpy.data.images.load(out, check_existing=False)
        baked.name = name  # Blender adds .001 if the name is taken
    else:
        if baked.packed_file is not None:
            baked.unpack(method='REMOVE')
        baked.filepath = out
        baked.reload()
    if path and bpy.data.filepath:
        try:
            baked.filepath = bpy.path.relpath(out)
        except ValueError:  # another drive than the .blend file
            pass
    elif not path:
        baked.pack()
    baked.alpha_mode = 'STRAIGHT'
    node.image = baked
    if old is not None and old not in (baked, image) and old.users == 0:
        bpy.data.images.remove(old)
    pg.export_key = export_key(pg)
    return baked


def _undo_auto_export(pg):
    """A build before Bake for Export set the export shader's Alpha to the
    Opacity and could put an "opaque" copy into it: the bake has both now."""
    nodes = pg.material.node_tree.nodes
    bsdf, node = nodes.get(EXPORT_SHADER), nodes.get(EXPORT_IMAGE)
    if bsdf is not None and bsdf.inputs["Alpha"].default_value != 1.0:
        bsdf.inputs["Alpha"].default_value = 1.0
    if node is not None and node.image is not None and node.image.name.endswith(" opaque"):
        node.image = pg.image


@bpy.app.handlers.persistent
def _add_export_shaders(*_args):
    """Give plans imported with an older version the shader for FBX export,
    with the plan's Opacity as its Alpha."""
    for obj in bpy.data.objects:
        pg = getattr(obj, "bii_plan", None)
        if pg is not None and pg.is_plan and pg.material is not None and obj.library is None:
            add_export_shader(pg.material)
            _undo_auto_export(pg)


_PATH_PROPS = ("source", "full_png")
_paths_before_save = {}


@bpy.app.handlers.persistent
def _paths_for_save(filepath, *_args):
    """Store the plans' file paths for where the .blend file is saved to.

    Blender remaps the relative paths of images on Save As, but not those of
    add-on properties. A first save, or a save into another folder, makes the
    paths relative or absolute anew. bpy.data.filepath is still the old
    location here; filepath is the new one.
    """
    global _saving
    _paths_before_save.clear()
    _saving = True
    try:
        for obj in bpy.data.objects:
            pg = getattr(obj, "bii_plan", None)
            if pg is None or not pg.is_plan or obj.library is not None:
                continue
            for name in _PATH_PROPS:
                value = getattr(pg, name)
                if not value:
                    continue
                path = absolute_path(value)
                _paths_before_save[(obj.name, name)] = path
                new = stored_path(path, filepath)
                if new != value:
                    setattr(pg, name, new)
    finally:
        _saving = False


@bpy.app.handlers.persistent
def _paths_after_save(*_args):
    """After Save Copy the open file stays where it was: its paths go back to it."""
    for (obj_name, name), path in _paths_before_save.items():
        obj = bpy.data.objects.get(obj_name)
        if obj is not None:
            value = stored_path(path)
            if getattr(obj.bii_plan, name) != value:
                setattr(obj.bii_plan, name, value)
    _paths_before_save.clear()


def load_plan_image(png_path):
    image = bpy.data.images.load(png_path)
    # The alpha marks paper for Solid view; the shader lays the image on white.
    image.alpha_mode = 'STRAIGHT'
    if bpy.data.filepath:
        try:
            image.filepath = bpy.path.relpath(png_path)
        except ValueError:  # another drive than the .blend file
            pass
    else:
        image.pack()
    return image


def set_sheet_rectangle(obj, x0, y0, x1, y1):
    """Replace the plane's mesh with a rectangle in sheet (paper) meters."""
    mesh = obj.data
    pg = obj.bii_plan
    x0, x1 = sorted((max(0.0, min(pg.width, x0)), max(0.0, min(pg.width, x1))))
    y0, y1 = sorted((max(0.0, min(pg.height, y0)), max(0.0, min(pg.height, y1))))
    if x1 - x0 < 1e-6 or y1 - y0 < 1e-6:
        raise ValueError("The crop rectangle is empty")
    mesh.clear_geometry()
    mesh.from_pydata([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.get("UVMap") or mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        co = mesh.vertices[loop.vertex_index].co
        uv.data[loop.index].uv = (co.x / pg.width, co.y / pg.height)
    mesh.update()


def outline_off_sheet(obj):
    """True if vertices of the mesh lie outside the sheet.

    The UV map and the points are in the mesh's own coordinates, which are
    sheet coordinates. Set Origin and Apply Rotation or Scale move the
    vertices, and then image and points no longer match the sheet.
    """
    mesh, pg = obj.data, obj.bii_plan
    if obj.mode == 'EDIT' or not mesh.vertices:
        return False
    import numpy as np
    co = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    t = SHEET_TOLERANCE
    return bool((co[:, 0] < -t).any() or (co[:, 0] > pg.width + t).any()
                or (co[:, 1] < -t).any() or (co[:, 1] > pg.height + t).any()
                or (np.abs(co[:, 2]) > t).any())


def image_megabytes(image):
    """RAM Blender needs for the image: 4 bytes per pixel (RGBA, 8 bit)."""
    if image is None:
        return 0.0
    w, h = image.size
    return w * h * 4 / 1e6


def _image_file(image):
    """Absolute path of an image's file on disk, or None (packed or missing)."""
    if image is None or image.packed_file is not None:
        return None
    path = bpy.path.abspath(image.filepath)
    return path if os.path.isfile(path) else None


def texture_missing(image):
    """True if the plan's image is neither packed nor on disk where it is expected."""
    return (image is not None and image.packed_file is None
            and not os.path.isfile(absolute_path(image.filepath)))


def find_file(folder, name):
    """Path of the file named name in folder, else in its subfolders, else None."""
    path = os.path.join(folder, name)
    if os.path.isfile(path):
        return path
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        match = next((f for f in files if f.lower() == name.lower()), None)
        if match:
            return os.path.join(root, match)
    return None


def rebuild_texture(obj):
    """Write the plan's missing image file again from the original, at the plan's
    resolution, where the image expects it. Raises OSError or ValueError."""
    from . import plan_raster
    pg = obj.bii_plan
    source = absolute_path(pg.source)
    if not os.path.isfile(source):
        raise OSError(f"the original {source or '(none)'} is missing")
    long_side = max(1, round(max(pg.width, pg.height) / 0.0254 * pg.dpi))
    is_pdf = os.path.splitext(source)[1].lower() in plan_raster.PDF_EXTENSIONS
    sheet = plan_raster.rotate(plan_raster.load(source, pg.page - 1, pg.dpi if is_pdf else 0.0),
                               pg.rotation)
    sheet = plan_raster.with_sheet_size(sheet, pg.width, pg.height)
    sheet = plan_raster.downscale(sheet, long_side)
    path = absolute_path(pg.image.filepath)
    if not path:
        raise OSError("the image has no file path")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    plan_raster.write_png(sheet, path)
    pg.image.reload()
    update_solid_paper(pg)
    from . import plan_georef
    plan_georef.clear_pixel_cache()


def change_resolution(obj, long_side):
    """Write the plan's image again with long_side pixels on its long side.

    Reads the best source there is: the original file (pg.source), the PNG
    kept at the import resolution (pg.full_png), or the current image. The
    sheet keeps its size in meters, so crop, points and placement stay.
    Copies of the plan that share its image get the new one too. Returns
    (old MB, new MB, source used). Raises OSError or ValueError.
    """
    from . import plan_georef, plan_raster
    pg = obj.bii_plan
    old = pg.image
    candidates = []
    source = bpy.path.abspath(pg.source) if pg.source else ""
    if source and os.path.isfile(source):
        candidates.append(("original file", source, True))
    full = bpy.path.abspath(pg.full_png) if pg.full_png else ""
    if full and os.path.isfile(full):
        candidates.append(("kept full-size PNG", full, False))
    current = _image_file(old)
    if current:
        candidates.append(("current image", current, False))
    elif old is not None and old.packed_file is not None:
        candidates.append(("current image", bytes(old.packed_file.data), False))
    if not candidates:
        raise OSError("neither the original file nor the plan's image can be read")
    label, path, is_source = candidates[0]
    if is_source:
        is_pdf = os.path.splitext(path)[1].lower() in plan_raster.PDF_EXTENSIONS
        dpi = long_side / (max(pg.width, pg.height) / 0.0254) if is_pdf else 0.0
        sheet = plan_raster.rotate(plan_raster.load(path, pg.page - 1, dpi), pg.rotation)
    else:
        import io
        from PIL import Image
        with plan_raster._large_images():
            image = Image.open(io.BytesIO(path) if isinstance(path, bytes) else path)
            image.load()
        sheet = plan_raster.Sheet(image, 1.0, 1.0)
    sheet = plan_raster.with_sheet_size(sheet, pg.width, pg.height)
    if max(sheet.image.size) < long_side and label == "current image":
        long_side = max(sheet.image.size)  # cannot go up from the image itself
    sheet = plan_raster.downscale(sheet, long_side)

    stem = os.path.splitext(os.path.basename(pg.source or obj.name))[0]
    if pg.page > 1:
        stem += f"_p{pg.page}"
    png = plan_output_path(f"{stem}_{max(sheet.image.size)}px.png", 0, 1)
    plan_raster.write_png(sheet, png)
    new = load_plan_image(png)
    keep_full = current if (current and old is not None and max(old.size) > long_side
                            and not pg.full_png) else ""
    for o in bpy.data.objects:
        opg = getattr(o, "bii_plan", None)
        if opg is None or not opg.is_plan or opg.image != old:
            continue
        opg.image = new
        opg.dpi = sheet.image.width / (opg.width / 0.0254)
        if keep_full:
            opg.full_png = stored_path(keep_full)
        if opg.material is not None:
            for node in opg.material.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image == old:
                    node.image = new
        update_solid_paper(opg)
        o.update_tag()
    old_mb = image_megabytes(old)
    if old is not None and old.users == 0:
        bpy.data.images.remove(old)  # frees its memory; its file on disk stays
    plan_georef.clear_pixel_cache()
    return old_mb, image_megabytes(new), label


def plan_output_path(source, page_index, page_count):
    """Where the PNG goes: "plans" next to the .blend file, else a temp folder.

    In the temp folder case the image is packed into the .blend file.
    """
    stem = os.path.splitext(os.path.basename(source))[0]
    if page_count > 1:
        stem += f"_p{page_index + 1}"
    if bpy.data.filepath:
        folder = os.path.join(os.path.dirname(bpy.data.filepath), "plans")
    else:
        folder = os.path.join(tempfile.gettempdir(), "bii_plans")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, stem + ".png")
    n = 1
    while os.path.exists(path):
        path = os.path.join(folder, f"{stem}_{n}.png")
        n += 1
    return path


def create_plan_object(context, sheet, png_path, source, massstab, orientation, page_index=0,
                       page_count=1, background=0.0, rotation=0):
    name = os.path.splitext(os.path.basename(source))[0]
    if page_count > 1:
        name += f" p{page_index + 1}"
    image = load_plan_image(png_path)

    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    context.collection.objects.link(obj)
    pg = obj.bii_plan
    pg.is_plan = True
    pg.source = stored_path(source)
    pg.image = image
    pg.width = sheet.width_m
    pg.height = sheet.height_m
    pg.dpi = (sheet.dpi_x + sheet.dpi_y) / 2
    pg.page = page_index + 1
    pg.rotation = int(rotation)
    set_sheet_rectangle(obj, 0, 0, sheet.width_m, sheet.height_m)

    mat = plan_material(name, image)
    mesh.materials.append(mat)
    pg.material = mat
    pg.background = background

    mod = obj.modifiers.new(MODIFIER, 'NODES')
    mod.node_group = sheet_node_group()
    _set_modifier_input(mod, "Width", sheet.width_m)
    _set_modifier_input(mod, "Height", sheet.height_m)
    _set_modifier_input(mod, "Material", mat)
    mod.show_in_editmode = True

    pg.massstab = massstab
    pg.orientation = orientation
    _set_orientation(pg, context)
    # Center the sheet on the 3D cursor; the origin stays at its lower left corner.
    center = obj.rotation_euler.to_matrix() @ (obj.data.vertices[2].co * (massstab / 2))
    obj.location = context.scene.cursor.location - center
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


# ---------------------------------------------------------------- operators

class ImportPlanOperator(bpy.types.Operator, ImportHelper):
    """Import a plan (PDF, TIFF, PNG, JPEG) as a plane at its true size"""
    bl_idname = "import_image.bii_plan"
    bl_label = "Import Plan"
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    filter_glob: StringProperty(default="*.pdf;*.tif;*.tiff;*.png;*.jpg;*.jpeg;*.bmp",
                                options={'HIDDEN'})
    massstab: FloatProperty(name="Maßstab 1:", default=1000, min=1e-6, soft_min=1,
                            description="Scale printed on the plan. Can be changed later")
    orientation: EnumProperty(
        name="Orientation",
        items=[('FLAT', "Flat", "Lageplan: lies on the ground (XY)"),
               ('UPRIGHT', "Upright", "Ansicht or Schnitt: stands upright (XZ)")])
    # SKIP_SAVE: unset, it comes from the add-on preferences.
    background: FloatProperty(
        name="Background", min=0, max=1, default=1, subtype='FACTOR', options={'SKIP_SAVE'},
        description="Opacity of the white paper, can be changed later. 0: the plan lies on "
        "the scene like a print on tracing paper, the lines over maps and models. 1: the "
        "plan as printed. The default is in the add-on preferences")
    resolution: EnumProperty(name="Resolution", items=RESOLUTIONS, default='8192',
                             description="Long side of the plan image. Can be changed later")
    # SKIP_SAVE: page and resolution belong to one file, not to the next import.
    page: IntProperty(name="PDF Page", default=1, min=1, options={'SKIP_SAVE'})
    dpi: FloatProperty(name="PDF Resolution", default=0, min=0, soft_max=1200,
                       options={'SKIP_SAVE'},
                       description="Pixels per inch for PDF pages. 0: the resolution "
                       "of the scan in the PDF, 300 for vector drawings")
    check_gpu: BoolProperty(name="Check GPU Memory", default=True, options={'SKIP_SAVE'},
                            description=CHECK_GPU_DESCRIPTION)
    rotation: EnumProperty(
        name="Turn", options={'SKIP_SAVE'},
        items=[('0', "0°", "As in the file"), ('90', "90° Clockwise", "Turn the plan clockwise"),
               ('180', "180°", "Turn the plan upside down"),
               ('270', "90° Counterclockwise", "Turn the plan counterclockwise")],
        description="Turn a scan that lies on its side or upside down, so the text reads upright. "
        "Coordinates in the original file (SOURCE) stay valid")
    find_grid: BoolProperty(
        name="Find Grid", default=False, options={'SKIP_SAVE'},
        description="Look for grid crosses (Gitterkreuze) after the import and add them as "
        "georeference points: then enter the values of 2 or 3 crosses and Fill from Grid. "
        "Takes a few seconds per plan")

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "massstab")
        layout.prop(self, "orientation")
        layout.prop(self, "background")
        layout.prop(self, "resolution")
        layout.prop(self, "rotation")
        col = layout.column(heading="PDF")
        col.prop(self, "page")
        col.prop(self, "dpi")
        layout.prop(self, "check_gpu")
        layout.prop(self, "find_grid")

    def invoke(self, context, event):
        # A dropped file has its path set: show the options, not the file browser.
        if not self.properties.is_property_set("background"):
            self.background = default_background(context)
        return self.invoke_popup(context)

    def execute(self, context):
        from . import plan_raster
        if not self.properties.is_property_set("background"):
            self.background = default_background(context)
        path = self.filepath
        try:
            page_index, page_count = 0, 1
            if os.path.splitext(path)[1].lower() in plan_raster.PDF_EXTENSIONS:
                page_index, page_count = self.page - 1, plan_raster.pdf_page_count(path)
            if self.check_gpu:
                shortage = gpu_shortage(path, page_index, self.dpi, int(self.resolution))
                if shortage:
                    self.report({'ERROR'}, shortage)
                    return {'CANCELLED'}
            if context.window:
                context.window.cursor_set('WAIT')
            sheet = plan_raster.downscale(
                plan_raster.rotate(plan_raster.load(path, page_index, self.dpi), int(self.rotation)),
                int(self.resolution))
            png = plan_output_path(path, page_index, page_count)
            kind = plan_raster.write_png(sheet, png)
        except ImportError as e:
            traceback.print_exc()
            self.report({'ERROR'}, f"Pillow or pypdfium2 cannot be loaded: {e}")
            return {'CANCELLED'}
        except Exception as e:  # unreadable file, missing page, ...
            traceback.print_exc()
            self.report({'ERROR'}, f"Cannot read {os.path.basename(path)}: {e}")
            return {'CANCELLED'}
        finally:
            if context.window:
                context.window.cursor_set('DEFAULT')
        obj = create_plan_object(context, sheet, png, path, self.massstab, self.orientation,
                                 page_index, page_count, self.background, int(self.rotation))
        w, h = sheet.image.size
        text = (f"{obj.name}: {w} x {h} px, {sheet.width_m * 1000:.0f} x "
                f"{sheet.height_m * 1000:.0f} mm, {kind}")
        if sheet.note:
            text += f"; {sheet.note}"
        if max(w, h) > 16384:
            text += "; larger than most GPUs can show, the viewport shows it scaled down"
        if self.find_grid:
            from . import plan_api
            try:
                found = plan_api.find_grid(obj)
            except (ValueError, OSError) as e:
                found, text = None, text + f"; Find Grid: {e}"
            text += f"; {found['crosses']} grid crosses found" if found else "; no grid crosses found"
        self.report({'WARNING'} if sheet.warning else {'INFO'}, text)
        return {'FINISHED'}


class PlanCropResetOperator(bpy.types.Operator):
    """Show the whole sheet again, removing the crop. Works on all selected plans"""
    bl_idname = "bii_plan.crop_reset"
    bl_label = "Reset Crop"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(selected_plans(context))

    def execute(self, context):
        for obj in selected_plans(context):
            pg = obj.bii_plan
            set_sheet_rectangle(obj, 0, 0, pg.width, pg.height)
        return {'FINISHED'}


class PlanResolutionOperator(bpy.types.Operator):
    """Write the selected plans' images again at another resolution, from the original
    file. Lower resolution needs less memory; crop, points and placement stay"""
    bl_idname = "bii_plan.set_resolution"
    bl_label = "Change Resolution"
    bl_options = {'REGISTER', 'UNDO'}

    resolution: EnumProperty(name="Long Side", items=RESOLUTIONS, default='8192')
    check_gpu: BoolProperty(name="Check GPU Memory", default=True, options={'SKIP_SAVE'},
                            description=CHECK_GPU_DESCRIPTION)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(cls._plans(context))

    @staticmethod
    def _plans(context):
        plans = [o for o in context.selected_objects if o.bii_plan.is_plan]
        if context.object is not None and context.object.bii_plan.is_plan \
                and context.object not in plans:
            plans.append(context.object)
        seen, unique = set(), []
        for o in plans:  # copies share their image: one rebuild covers them
            key = o.bii_plan.image.name if o.bii_plan.image else o.name
            if key not in seen:
                seen.add(key)
                unique.append(o)
        return unique

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=380)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "resolution")
        plans = self._plans(context)
        col = layout.column(align=True)
        total = sum(image_megabytes(o.bii_plan.image) for o in plans)
        col.label(text=f"{len(plans)} plan image(s), now {total:.0f} MB in RAM")
        for o in plans[:8]:
            img = o.bii_plan.image
            size = f"{img.size[0]} x {img.size[1]} px" if img else "no image"
            col.label(text=f"{o.name}: {size}", icon='IMAGE_DATA')
        layout.prop(self, "check_gpu")

    @staticmethod
    def gpu_increase(plans, long_side):
        """GPU memory the plans take more at long_side (at most: an image only from
        its own PNG cannot go up)."""
        extra = 0.0
        for o in plans:
            img = o.bii_plan.image
            if img is None or not o.visible_get():
                continue
            if not max(img.size):  # image file missing: on the GPU it takes nothing yet
                pg = o.bii_plan
                factor = long_side / max(pg.width, pg.height)
                extra += plan_gpu.texture_megabytes(pg.width * factor, pg.height * factor)
                continue
            if max(img.size) >= long_side:
                continue
            factor = long_side / max(img.size)
            extra += (plan_gpu.texture_megabytes(img.size[0] * factor, img.size[1] * factor)
                      - plan_gpu.texture_megabytes(*img.size))
        return extra

    def execute(self, context):
        long_side = int(self.resolution)
        plans = self._plans(context)
        if self.check_gpu:
            extra = self.gpu_increase(plans, long_side)
            if extra > 0:
                left, how = plan_gpu.budget()
                if extra > left:
                    self.report({'ERROR'}, f"Not enough GPU memory: {long_side} px needs about "
                                f"{extra:.0f} MB more, {max(0.0, left):.0f} MB are left ({how}). "
                                "Choose a lower resolution or fewer plans. Blender would crash "
                                "drawing them")
                    return {'CANCELLED'}
        before = after = 0.0
        problems, sources = [], set()
        if context.window:
            context.window.cursor_set('WAIT')
        try:
            for obj in plans:
                try:
                    old_mb, new_mb, label = change_resolution(obj, long_side)
                    before += old_mb
                    after += new_mb
                    sources.add(label)
                except (OSError, ValueError, ImportError) as e:
                    traceback.print_exc()
                    problems.append(f"{obj.name}: {e}")
        finally:
            if context.window:
                context.window.cursor_set('DEFAULT')
        text = (f"{len(plans) - len(problems)} of {len(plans)} plans at {long_side} px: "
                f"{before:.0f} MB -> {after:.0f} MB RAM, from the {', '.join(sorted(sources))}")
        if problems:
            text += ". " + "; ".join(problems)
        self.report({'WARNING'} if problems else {'INFO'}, text)
        return {'FINISHED'} if len(problems) < len(plans) else {'CANCELLED'}


class PlanBakeExportOperator(bpy.types.Operator):
    """Bake Opacity and Background of the selected plans into the images that FBX export
uses. Needed again after changing them. Blender keeps drawing the plans as before"""
    bl_idname = "bii_plan.bake_export"
    bl_label = "Bake for Export"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(o.library is None for o in selected_plans(context))

    def execute(self, context):
        done, failed = 0, []
        for obj in selected_plans(context):
            if obj.library is not None:
                failed.append(f"{obj.name}: linked from another file")
                continue
            try:
                bake_export(obj)
                done += 1
            except Exception as e:  # report per plan, bake the others
                failed.append(f"{obj.name}: {e}")
        if failed:
            self.report({'WARNING'}, f"Baked {done}; " + "; ".join(failed))
        else:
            self.report({'INFO'}, f"Baked {done} plan(s) for export")
        return {'FINISHED'} if done else {'CANCELLED'}


class PlanRelinkOperator(bpy.types.Operator):
    """Look for the selected plans' original files in a folder and its subfolders, by
    file name, and link the plans to them. Missing plan images are written again
    from the originals"""
    bl_idname = "bii_plan.relink"
    bl_label = "Relink Originals"
    bl_options = {'REGISTER', 'UNDO'}

    directory: StringProperty(subtype='DIR_PATH', options={'SKIP_SAVE'})
    filter_folder: BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(selected_plans(context))

    def invoke(self, context, event):
        if not self.directory and bpy.data.filepath:
            self.directory = os.path.dirname(bpy.data.filepath) + os.sep
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        folder = bpy.path.abspath(self.directory) if self.directory else ""
        if not os.path.isdir(folder):
            self.report({'ERROR'}, f"No folder {folder or '(none)'}")
            return {'CANCELLED'}
        plans = selected_plans(context)
        linked, rebuilt, problems = 0, 0, []
        if context.window:
            context.window.cursor_set('WAIT')
        try:
            for obj in plans:
                pg = obj.bii_plan
                name = os.path.basename(absolute_path(pg.source))
                found = find_file(folder, name) if name else None
                if found:
                    pg.source = stored_path(found)
                    linked += 1
                elif not os.path.isfile(absolute_path(pg.source)):
                    problems.append(f"{obj.name}: no {name or 'original'} in the folder")
                    continue
                if texture_missing(pg.image):
                    try:
                        rebuild_texture(obj)
                        rebuilt += 1
                    except (OSError, ValueError, ImportError) as e:
                        traceback.print_exc()
                        problems.append(f"{obj.name}: {e}")
        finally:
            if context.window:
                context.window.cursor_set('DEFAULT')
        text = f"{linked} of {len(plans)} plans relinked, {rebuilt} images written again"
        if problems:
            text += ". " + "; ".join(problems)
        self.report({'WARNING'} if problems else {'INFO'}, text)
        return {'FINISHED'} if linked or rebuilt else {'CANCELLED'}


def default_background(context=None):
    """Background of new plans, from the add-on preferences (1 without them)."""
    addon = (context or bpy.context).preferences.addons.get(__package__)
    prefs = getattr(addon, "preferences", None)
    return prefs.plan_background if prefs is not None else 1.0


class BIIImportPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    plan_background: FloatProperty(
        name="Plan Background", min=0, max=1, default=1, subtype='FACTOR',
        description="Background of newly imported plans: opacity of the white paper. 0: "
        "the plan lies on the scene like a print on tracing paper. 1: the plan as printed")

    def draw(self, context):
        self.layout.prop(self, "plan_background")


class IO_FH_bii_plan(bpy.types.FileHandler):
    """Drop PDF plans into the 3D viewport"""
    bl_idname = "IO_FH_bii_plan"
    bl_label = "Plan"
    bl_import_operator = ImportPlanOperator.bl_idname
    bl_file_extensions = ".pdf"

    @classmethod
    def poll_drop(cls, context):
        return context.area and context.area.type == 'VIEW_3D'


def menu_func_import(self, context):
    self.layout.operator(ImportPlanOperator.bl_idname, text="Plan (.pdf, .tif, .png, .jpg)")


classes = (PlanPoint, AlignPair, PlanSettings, PlanMultiSettings, ImportPlanOperator,
           PlanCropResetOperator, PlanResolutionOperator, PlanBakeExportOperator, PlanRelinkOperator,
           BIIImportPreferences, IO_FH_bii_plan)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Object.bii_plan = PointerProperty(type=PlanSettings)
    bpy.types.Scene.bii_plan_multi = PointerProperty(type=PlanMultiSettings)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.app.handlers.load_post.append(_add_export_shaders)
    bpy.app.handlers.save_pre.append(_paths_for_save)
    bpy.app.handlers.save_post.append(_paths_after_save)
    # The file open when the extension is enabled; bpy.data is not ready during register.
    bpy.app.timers.register(_add_export_shaders, first_interval=0.1)


def unregister():
    if bpy.app.timers.is_registered(_add_export_shaders):
        bpy.app.timers.unregister(_add_export_shaders)
    for handlers, func in ((bpy.app.handlers.load_post, _add_export_shaders),
                           (bpy.app.handlers.save_pre, _paths_for_save),
                           (bpy.app.handlers.save_post, _paths_after_save)):
        if func in handlers:
            handlers.remove(func)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    del bpy.types.Scene.bii_plan_multi
    del bpy.types.Object.bii_plan
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
