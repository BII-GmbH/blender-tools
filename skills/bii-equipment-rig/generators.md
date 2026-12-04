# Rigs from Geometry Nodes (generators)

A generator is an object with a Geometry Nodes modifier that builds a whole equipment from a few
inputs (length, height, travel ranges) and also describes its rig. The plugin turns the node
tree's output into one object per part, with its pivot and joint, ready to preview and export.
Change an input and the rig follows. The example in this repo is
`equipment/portal_crane` (`portal_cran_v.1.2.blend` and the scripts `p_crane_config_dequip.py`
and `p_crane_config_simbox.py`).

Use a generator when the user wants equipment that is configured by numbers (a family of cranes
of different sizes, a config file, a build pipeline). For a single model that exists as a mesh,
rig it by hand as described in SKILL.md.

## How it works

- The tree's output is exactly one **BII Part** instance: the rig root. Every part is a BII Part
  node. Its **Children** input takes the BII Parts that move with it (join several with Join
  Geometry). So the nesting of the nodes is the hierarchy of the rig.
- A BII Part takes its **Geometry** where it is in the generator (realized meshes only; convert
  curves to meshes), a **Name** (the object's name, unique in the file), a **Pivot** (the joint's
  origin, in the generator) and a **Rotation** (the part's axes; the joint axis is given in them,
  default: the generator's axes). The group moves the geometry into the part's frame; you never
  transform it yourself.
- The joint inputs are dropdowns: **Joint** (Fixed, Revolute, Prismatic, Ball) and **Axis** (X, Y,
  Z, -X, -Y, -Z). The rest sit in panels, by socket name:
  - **Angle Limits** (Bool, the panel's checkbox; revolute only), **Angle Min/Max** (radians in
    the socket, degrees in the UI).
  - **Length Min/Max** (prismatic, meters), in the panel Length Limits.
  - **IK Target** (Bool, the panel's checkbox), **IK Iterations**, **Crane Hook** (at most one
    part).
  - Panel dProB: **Visible**, **Attachment Point**. Panel Simbox: **Speed**, **Outrigger**
    (prismatic only).
  All of them can be linked, so ranges can follow the inputs. Inputs that do nothing for the
  joint type are greyed out on the node; the values are ignored.
- A part without geometry becomes an empty (load points, joint-only frames).
- The plugin makes or updates the objects by itself. In Blender's UI it does so shortly after the
  generator changes (inputs, node tree, source objects), after undo and when a file is opened. In
  scripts every `rig_api` function updates a generated rig before it uses it, and takes the
  generator in place of the rig root: `rig.describe(generator)`, `rig.export(generator, path)`.
  `build_from_nodes(generator)` builds right away and raises if the output is no valid rig. Objects
  of an earlier build are matched by name and reused, so element ids, IK capability ids and the settings the tree does not
  set stay: IK name, description, root joint, passes, orientation weight, seed margin, global
  destination, max distance, Drive (Follow, Hold), Forward, the description, the export paths and the preview
  pose. Parts that left
  the output are deleted. The generator itself is not part of the rig; it is shown as wire and
  left out of renders.
- What the tree sets is locked on the built parts: the sidebar shows it greyed out ("Set by the
  nodes of ..."), and `set_joint`, `set_pivot`, `set_ik_target(enabled)`, `set_crane_hook`,
  `set_simbox(max_speed/outrigger)`, `rotate_parts`, `align_to_equipment` and `insert_joint` raise
  `RigError` for them. Change the tree instead.

## Build a generator

1. Ask the user for the inputs (what changes between variants) and for every motion with its
   range, as for any rig (SKILL.md, step 1). Decide which ranges follow from the geometry (a
   trolley's travel from the beam's length) and which are inputs of their own (a slewing range).
2. `rig.part_node_group()` adds the BII Part group to the file. In Python, add a group node with
   `n = tree.nodes.new("GeometryNodeGroup"); n.node_tree = bpy.data.node_groups["BII Part"]`.
   Menus take their item names: `n.inputs["Joint"].default_value = "Prismatic"`,
   `n.inputs["Axis"].default_value = "-Z"`.
3. Keep every moving part's geometry in a stream of its own up to its BII Part. A part that is
   joined into its parent's mesh cannot move.
4. Work from the hook or tool upwards: the innermost part first, its output into the Children of
   the part above, up to the root. The root is usually a fixed part at the equipment's origin (on
   the ground; for a crane under the slewing center).
5. Compute pivots and limits in the tree from the inputs. Bounding Box gives sizes of source
   meshes (half a trolley's length, a hook block's height). Make the ranges stay inside what the
   model shows at every input value.
6. IK Iterations on IK targets: dProB's IK moves the joints by at most 0.1 (meters or radians)
   per iteration. Link about `10 x the longest move in meters + 100` (the portal crane adds its
   full trolley range and its hoist range). With the default 100, a target more than
   about 10 m away stops short.
7. Geometry that comes from other objects (a hook block modeled by hand) goes in with Object Info.
   Put those source objects into a collection excluded from the view layer and name them so they
   do not clash with part names ("Trolley Source" for the part "Trolley"): a build stops when an
   object outside the build has a part's name.
8. Give the generator's modifier inputs clear names and panels. A wrapper script or config file
   addresses them by name: `rig.set_generator_inputs(generator, {"Length": 45.0})`;
   `rig.generator_inputs(generator)` lists them.
9. `rig.build_from_nodes(generator)` to see errors right away, then check it as any rig: `describe`, `preview`,
   `sweep_pose`, `solve_ik` for targets all around, `export` and `verify`, `verify_ik`. Try the
   extremes of the inputs too (smallest and largest variant).

```python
rig.part_node_group()
d = rig.build_from_nodes("Portal Crane Generator")
d["joints"], d["crane_hook"], d["problems"]
rig.set_generator_inputs("Portal Crane Generator", {"Length": 30.0, "Height": 12.0})
rig.describe("Portal Crane Generator")               # same objects, new geometry and ranges
```

## A wrapper script around a generator

The wrapper only feeds the inputs and calls the plugin; all equipment logic stays in the tree.
`equipment/portal_crane/p_crane_config_dequip.py`:

```python
config = json.loads((here / "config.json").read_text(encoding="utf-8"))
for panel in config.values():          # the json's sections are the modifier's panels
    rig.set_generator_inputs("Portal Crane Generator", panel)
rig.export("Portal Crane Generator", str(here / "portal_crane.dequip"))   # builds the parts first
```

Run it with `blender -b <file>.blend -P <wrapper>.py`. It needs BII Tools installed in that
Blender (`bl_ext.user_default.bii_blender_tools.equipment.rig_api`). For checks, run it on a copy
of the .blend outside the repository, since it writes next to the .blend.

## Notes

- The plugin does not update a BII Part group made by an older BII Tools. Rebuild such a
  generator with the current group.
- Rigs from Geometry Nodes need Blender 4.3 or newer (the plugin reads the instances with
  `bpy.types.GeometrySet`).
- Follow and Hold are not inputs of BII Part. Set them by hand after the first build
  (`set_follow`, `set_hold`); they stay over rebuilds.
- Parts are matched by name. Renaming a part in the tree makes a new object (new element id) and
  deletes the old one, which breaks capabilities scripted in dProB on the old id.
