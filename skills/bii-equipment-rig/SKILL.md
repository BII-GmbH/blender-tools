---
name: bii-equipment-rig
description: Rig a model in Blender as dProB or Simbox equipment with the BII Tools plugin (equipment rigs) - set joints (revolute, prismatic, ball), axes, limits and pivots, couple joints, add inverse kinematics capabilities, make it a dProB Crane (anything that carries cargo with IK - mobile or tower crane, excavator, loader arm), preview the movements, and export a .dequip file for dProB or an entity bundle for the Simbox library. Also builds equipment generators: Geometry Nodes that build a parametric model and its rig from inputs (BII Part nodes, build_from_nodes). Use when the user asks to rig, set up joints for, make movable, or export a crane, excavator, vehicle, door or other machine as dProB equipment (.dequip) or as a Simbox bundle, or to check or update such a file, or to build, change or run a Geometry Nodes generator for equipment (portal crane, parametric crane, config-driven equipment).
---

# Rig a dProB equipment (BII Tools)

Work in Blender through a Blender MCP server that runs Python code in Blender (for example
Blender Lab's blender_mcp: tool `execute_blender_code`, return data by assigning a dict to
`result`). If you have several Blender servers (for example one in the background and one with a
window), do the work in the background one and use the window for viewport screenshots. With
one Blender, use it; without a window, render into a file to look. If the MCP's Blender is the
user's own open Blender, ask before you change its scene. Open the user's file with
`bpy.ops.wm.open_mainfile(filepath=...)`, and save under a new name (`save_as_mainfile`) unless
the user wants the file changed.

```python
from bl_ext.user_default.bii_blender_tools.equipment import rig_api as rig
```

`user_default` is Blender's default extension repository. If the import fails, find where BII
Tools is installed (`[m for m in sys.modules if m.endswith("bii_blender_tools")]`) and use that
module path.

Keep each MCP call short (well under a minute): a call that runs into the MCP's timeout loses its
result, and the Blender stays busy until it is done. Split long loops (IK tests over many
targets) into several calls. Before changing anything, check `bpy.data.filepath` is the file you
work on.

`equipment/README.md` of the BII Tools extension has the details. Angles are degrees, lengths
meters, objects can be names. Errors raise `RigError`/`ValueError`: show the message to the user.

Equipment built by Geometry Nodes (a generator: an object whose node tree outputs BII Part
nodes) is not rigged by hand. Read [generators.md](generators.md) to build, change or run one.
Its parts are locked against `set_joint` and the other setters of what the tree sets; change the node tree
instead. The rig follows the tree by itself.

[rigging-patterns.md](rigging-patterns.md) shows how to build common mechanisms from joints
(hinges, telescopes, parts that stay level, hoist and hook, trolleys, cylinders, booms with
several sections, tracked and wheeled bases). Read it before you set up anything that carries a
load.

## How a rig works (read once)

- Every object below the rig root is a part. A part's joint moves it **with all its children**
  relative to its parent: turn about (revolute), slide along (prismatic) or turn freely about
  (ball) an axis through the part's **origin**, in the part's own axes.
- Joint value 0 is the pose as modeled. Limits are relative to it.
- One object, one joint. A mechanism that needs two motions at one place (raise a hook and spin
  it) needs two objects in a chain. Empties are fine for that: `rig.insert_joint` adds one
  between a part and its children without moving anything.
- Joints do not know about each other in dProB. Where one joint must depend on another (a hook
  that stays level while the boom luffs), use Drive: Follow (value = offset + sum of factor x
  leader) or Hold. Only the generated IK capabilities apply these.
- An IK capability moves one target part to a pose by moving all joints from the target up to the
  root joint. The target is a joint part or a fixed part that is an attachment point (the exact
  point where a load hangs or a tool works).
- dProB's axes: +Y up, +Z forward. The export maps Blender +Z to up and the model's front (Forward
  setting, default Blender +Y) to forward. The root's origin is the equipment's origin.

## 1. Look at the model first

Walk the hierarchy (parents, children, types, names, origins, rotations, scales) and look at it
(a viewport screenshot, or a Workbench render into a file). For big models start with
`rig.outline(top_object, depth=3)` (a full dump overflows the MCP result). A window that is a
Blender of its own does not see your changes: save in the Blender you work in and open that file
in the window before screenshots. Change nothing yet. Find out, and ask the user where names and shape do not tell:

- The top of the equipment and the equipment's origin: on the ground, where dProB places it (for
  a crane under the slewing center). If the top object's origin is elsewhere, add a new empty as
  root at the right point and parent the old top object to it (keep its world transform).
- Where the front points (cab side, driving direction). Not Blender +Y: `make_rig(root,
  forward="-X")` (or `set_forward`). Do not rotate the root for this; its rotation is part of the
  model.
- Every motion the machine has, and its range (data sheet or user). Do not guess joints of
  real machines; ask "Does the boom only luff, or also telescope?"
- Whether each moving part is its own object, parented to what it moves with. If parts are joined
  in one mesh or parented wrongly, tell the user and ask before separating or reparenting.
- Parts modeled in a transport or stowed pose (a hook block tilted and lashed to the bumper,
  folded outriggers): ask whether to re-pose them into the working pose. Re-pose the geometry
  (rotate the parts) rather than holding them with a constant Follow: dProB starts every joint
  at 0, so it shows the pose as modeled until a capability moves the joint.
- Where the load or tool point is (hook bottom, bucket teeth, fork tip), and whether something
  must stay level or keep its direction while other parts move.
- Scale: moving parts with children need uniform scale (warned at export). Ask before applying.
- Re-posing: `rig.rotate_parts(parts, pivot, axis, degrees)` turns parts with their children
  about a world axis. Find the angle from the geometry (for example the long axis of a plate's
  vertices), not by eye.
- Proportions: where the model does not match the real machine (short cylinders, short outrigger
  beams), real ranges make parts drift apart. Prefer ranges the model shows correctly, and tell
  the user which real values differ.

Old setups may carry hints: custom properties from other tools (for example `devision.joint.*`),
or empties named after their axis (`Drehwerk | Z-Achse`, `Teleskopschuss 01 | X`) that already
sit at the pivots. Use them as hints for joints, axes and limits, then confirm.

## 2. Joints, pivots, couplings

```python
rig.make_rig("Machine", forward="+Y")
rig.set_joint("Slew", "REVOLUTE", axis="Z", limits=None)         # unlimited
rig.set_joint("Boom", "REVOLUTE", axis="X", limits=(-5, 75))
rig.set_joint("Section1", "PRISMATIC", axis="Y", limits=(0, 10))
rig.set_joint("Cylinder", "REVOLUTE", axis_world=(1, 0, 0), limits=None)   # rotated part
rig.set_pivot("Boom", (0, 1.5, 3.2))                              # hinge pin, world point
name = rig.insert_joint("Hook Level", "Section1", ["Hook Block"], (0, -12, 4), axes_from="Machine")
rig.set_joint(name, "REVOLUTE", axis="-X", limits=(-5, 75))
rig.set_follow(name, [("Boom", 1)])                               # keeps the hook block level
point = rig.add_point("Load Point", "Hook", (0, -12, 0.9))         # equipment's axes
```

- Check every joint: `describe_joint(obj)` gives `axis_world` and `pivot_world`. The pivot must lie
  on the real axis (pin, slewing ring center): find it from the mesh (center of the bolt's
  vertices), not by eye. `set_pivot` keeps geometry and children in place.
- Check the direction of every revolute joint in the preview: a positive value must do what the
  limits assume (boom up for 0..75). If not, flip the axis (`-X`) rather than the limits.
- `visible=False` for helper parts dProB should not show (lashings, helper empties).
- Followers: preview the leader at a few values and check that the follower does what it should
  (for example the hook block's world rotation stays the same). Wrong sign: factor -1 or flip the
  follower's axis. Several leaders sum up (a level hook below two luffing sections). Give a
  follower limits that cover everything its leaders produce: the IK capabilities do not clamp
  followers, the preview does (`problems` warns).
- `rig.set_hold(obj)`: IK capabilities leave the joint as it is (slewing that a capability should
  not use). `rig.set_follow(obj, [], offset=v)`: a constant.

## 3. IK capabilities and the Crane

```python
rig.set_ik_target("Load Point", name="Move Hook", orientation_weight=0.001)
rig.solve_ik("Load Point", position_world=(4, -9, 2))     # position only; shows the result
rig.set_crane_hook("Machine", "Load Point")                # anything that carries cargo
```

- Target: the exact working point. For a hook it is an attachment point at the hook's saddle
  (`add_point`), not the hook's origin.
- `root_joint`: the lowest joint the IK may move (outriggers, tracks and the vehicle are usually
  below it or held).
- Orientation weight: 0.001 to 0.02 when only the position matters (hooks, most tools); higher
  only when the target must also turn (a gripper), and then the target needs joints to turn it.
  dProB measures the orientation error in degrees, so above about 0.03 it overshoots. Do not use
  0 with a Follow joint in the chain: the passes then converge slowly.
- `global_destination=True`: the capability takes the Destination in the world, like the Crane's
  Move Arm, and makes it relative to the equipment's current pose. Default: relative to the
  equipment. Ask the user which one scripts in dProB will pass.
- The capability first turns the top-most unlimited joint (slewing) so that the target part points
  at the destination, and starts limited joints away from their limits. Its input Position Only
  ignores the destination's rotation.
- `max_distance` (meters, default None): the default of the capability's optional Max Distance
  input. When the part would end up farther than that from the destination, the capability
  aborts and moves nothing, instead of moving to the closest pose the IK found. Without it, a
  caller can still pass a limit. Set one when scripts must not move the machine for targets out
  of reach, for example 0.1 to 0.5 m. The Crane's Move Arm always passes one: the hook's, else
  0.5 m.
- Every IK capability also gets a feedback graph: in dProB's planner the equipment shows as a
  transparent copy at the computed pose while the user edits the inputs, red with the abort
  message when an attachment point target would miss by more than Max Distance.
  While the user drags, it solves with a quarter of the iterations, and exactly once the
  inputs rest; then it also shows `path_previews` copies along the way (`set_ik_target`, default
  2, 0: none). `ik_capability.simulate_feedback` runs it like `simulate` (`inputs_settled=False`:
  a drag) and returns the previews and errors.
- A load point's frame should have the equipment's axes (`add_point` does that,
  `align_to_equipment` fixes an existing one): then a destination rotation with dProB's up as up
  is one a hanging hook can take. `problems` warns otherwise.
- Test targets all around: near and far, high and low, left, right, behind, and in front of the
  machine. `position_error_m` must be small for reachable targets. Off for a reachable target:
  raise `seed_margin` (start away from limits), the iterations or the passes; check the joints'
  limits and directions. Look at the results. `rig.reset_preview(root)` afterwards.
- `set_crane_hook` makes the equipment a dProB Crane: Move Arm (on the hook's IK capability),
  Lift and Deliver (attach and detach cargo at the hook's attachment point; the cargo keeps the
  rotation the user gives it if the hook can turn: give it a swivel). It aligns a fixed hook
  point with the equipment's axes. Cargo out of reach makes Lift and Deliver abort with an
  error (Max Distance, see above), so Lift never attaches cargo the hook did not reach.
  In the planner, Move Arm, Lift and Deliver show the crane at the computed pose, and Move Arm
  and Deliver also the carried cargo at the destination.
  dProB treats anything as a crane that moves cargo with IK: mobile and tower cranes, excavators,
  loader arms, gantries. Ask the user whether they want it.

## 4. Preview and look

```python
rig.preview("Machine", {"Slew": 90, "Boom": 60, "Section1": 5})
```

Look at it (a viewport screenshot, or a render): parts must turn about the right
point, in the right direction, and not fly apart. Check the extremes with `rig.sweep_pose(root,
0)` (all minimum) and `rig.sweep_pose(root, 180)` (all maximum). Then `rig.reset_preview(root)`.
`rig.describe(root)["problems"]` lists errors and warnings; fix errors, report warnings.

## 5. Export and verify

```python
rig.set_description("Machine", "Mobiler Teleskopkran\nFähigkeiten:\n- Geskripteter Kran (Max. Reichweite: 50 m)\n"
                               "- Bodenfahrzeug\n- Ausfahrbare Stützen")
res = rig.export("Machine", r"C:\path\machine.dequip")   # ask the user where, if unknown
check = rig.verify("Machine")
```

- Description (dProB's asset library): in German, the kind of machine in the first line, then
  "Fähigkeiten:" and one line per thing it can do (scripted crane with its reach from the data
  sheet or the model, vehicle, outriggers, other IK capabilities). Show it to the user.

- `check["max_error"]` must be below 1e-4 (meters). Otherwise report it with `check["worst"]`.
- The export replaces an existing file completely, including capabilities scripted in dProB.
  Warn the user before you overwrite a file they edited in dProB.
- `res["ik_capabilities"]`, `res["crane"]` list what was generated.
- Tell the user: the file, number of parts and joints, the capabilities, warnings, what the rig
  cannot show (ropes that do not stretch, cylinders that do not extend), and that dProB should
  replace the earlier asset when they import it again.

- `rig.verify_ik(target, [points])` runs the exported IK capability (the graph in the file)
  and compares it with the preview; run it for a few of your IK test targets. With a Max
  Distance, add a target far out of reach: its `aborted` must hold the error message, and
  `aborted` must be None for the reachable ones.
- Check the direction: `rig.to_dprob(root, point_in_front_of_the_machine)` must have a positive
  Z (forward) and the right height in Y (up).

`rig.read_dequip(path)` shows what a .dequip contains (parts, joints, capabilities).

## 6. Simbox

Ask the user which application the equipment is for: dProB, Simbox or both. The joints, pivots,
limits and the preview are the same for both; the rest differs. The Simbox section of the
extension's `equipment/README.md` has the details.

```python
rig.set_simbox("Slew", max_speed=12)                  # rated speed: deg/s or m/s, from the data sheet
rig.set_simbox("Outrigger FL Beam", outrigger=True)   # moved only by Toggle Outriggers
res = rig.export_simbox("Machine", r"C:\path\simbox")  # writes C:\path\simbox\<root name>\
```

- A rig with a crane hook becomes a Simbox crane: Simbox solves the IK and runs Pick Up, Swing to
  Position and Drop itself. Do not build anything for Simbox from the dProB crane concepts
  (Lift, Deliver, hook alignment, IK settings); the dProB IK preview says nothing about Simbox.
- Reach in Simbox: the high-rise kit computes the crane's reach from the joint limits (root to
  hook) and refuses a move that misses by more than 0.5 m (out of reach, too close, off the work
  line). The bundle has no reach field, and dProB's Max Distance does not travel. Give every
  horizontal prismatic joint (trolley, telescope) limits: Simbox reads a missing limit as 0.
- The hoist (a prismatic joint above the hook that points down) hangs the hook upright in
  Simbox: a level joint is not needed there. Rig it anyway if the equipment is for dProB too.
- Hydraulic cylinders: `fit_follow_aim` (pattern Hydraulic cylinders) also tells Simbox the
  target, which then points the cylinder at it exactly.
- Joint speeds: ask for them or take them from the data sheet (slewing deg/s, luffing deg/s,
  telescope m/s, hoist m/s); without them Simbox does not pace those joints.
- Tell the user `res["notes"]` (what Simbox does differently with this rig), the triangle count
  against `res["triangle_budget"]`, and the folder. Tell them how to use it (you cannot upload
  it): upload the folder to the Simbox library as a bundled entity and import it into the
  project from there (never into the project's explorer: that re-origins every .glb and the
  parts leave their pivots), then reopen the session or compile the scripts so Simbox finds the
  bundle, then drag the bundle (not `model.glb`) onto the viewport; a crane needs the high-rise
  collection in the project. Outrigger: only for prismatic joints (Toggle Outriggers slides).
- Without write access to a library (only administrators write the main library): a crane can
  go in as one FBX, `rig.export_simbox_fbx("Machine", folder)`. The explorer converts an
  uploaded `.fbx` to a static model, so: the user renames it to `.fbxraw`, uploads it into a
  `cranes` folder, renames it back to `.fbx` there (or you do with the Simbox MCP's `move_file`),
  then drops it on the viewport; Simbox builds the crane. It carries no joint speeds, outriggers
  or description. With the Simbox MCP you can check it afterwards:
  `get_available_bundles` lists it once found (`compile_scripts` makes Simbox look again).
