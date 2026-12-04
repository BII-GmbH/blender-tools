# Equipment - Portal Crane

Generates a portal crane model, based on a config, that can be animated in dprob/etc.
Calls Blender headless and injects the config values into a geometry node. The geometry node also places the movable parts and nests them: the trolley in the crane, the anchor in the trolley.

There is one script per output:

| Script | Output | Needs |
|---|---|---|
| `p_crane_config_fbx.py` | `portal_crane.fbx` with the objects Portal_Crane > Trolley > Anchor | Blender 4.3 or newer |
| `p_crane_config_dequip.py` | `portal_crane.dequip`: dProB equipment with joints and IK | [BII Tools](../../plugins/bii_blender_tools/README.md) 0.3.0 or newer installed |
| `p_crane_config_simbox.py` | `simbox/Portal_Crane/`: a Simbox entity bundle | BII Tools 0.3.0 or newer installed |

## How to run

The ```config.json``` file defines the aspects of the portal crane: 
```json
{
  "Dimensions": {
    "Length": 45.0,
    "Width": 8.0,
    "Height": 15.0
  },
  "Offset": {
    "Top Construction Length": 10.0,
    "Legs Width": 12.0,
    "Middle Beam Height": -3.0
  },
  "Optional": {
    "Base Beam Thickness": 0.2,
    "Top Beam Thickness": 0.15,
    "Beam Profile Resolution": 8
  }
}
```
1. Configure the json to your liking.
2. Call ```blender -b portal_cran_v.1.2.blend -P p_crane_config_fbx.py``` (or one of the other scripts).
3. The output is created next to the .blend.

## The .blend

The object "Portal Crane Generator" carries the Geometry Nodes modifier. Its output is a nest of "BII Part" nodes, one per movable part, each with its name, pivot and joint. The node group is stored in the .blend, so the generator works without any extension. The trolley and anchor meshes come from "Trolley Source" and "Anchor Source" in the excluded collection "Generator Sources".

The rig that the BII Tools scripts export:

| Part | Joint | Range |
|---|---|---|
| Portal_Crane | root, fixed: the frame stands on the ground | |
| Trolley | prismatic along X (on the middle beam) | the middle beam's length minus the trolley |
| Anchor | prismatic down (hook block) | down to the ground |
| Hook | fixed load point: IK capability, crane hook | |

dProB gets a Crane (Move Arm, Lift, Deliver); Simbox gets a crane bundle with the anchor as its rope.

With BII Tools installed this also works in Blender's UI: the plugin builds the parts from the nodes when the file is opened and again whenever an input changes. Select "Portal Crane Generator" to preview and export the rig in View3D > Sidebar > BII Equipment. See [Rigs from Geometry Nodes](../../plugins/bii_blender_tools/equipment/README.md#rigs-from-geometry-nodes).

## Example Output

```terminaloutput
blender -b portal_cran_v.1.2.blend -P p_crane_config_fbx.py
00:01.375  blend            | Read blend: ".../portal_crane/portal_cran_v.1.2.blend"
Active object Portal Crane Generator with geo node Portal-Cran-Configurator
Setting value: Length with value: 45.0.
Setting value: Width with value: 8.0.
Setting value: Height with value: 15.0.
Setting value: Top Construction Length with value: 10.0.
Setting value: Legs Width with value: 12.0.
Setting value: Middle Beam Height with value: -3.0.
Setting value: Base Beam Thickness with value: 0.2.
Setting value: Top Beam Thickness with value: 0.15.
Setting value: Beam Profile Resolution with value: 8.
Create the parts...

FBX export starting... '.../portal_crane/portal_crane.fbx'
export finished in 0.0096 sec.
Blender 5.3.0 (hash 02f0899d78e3 built 2026-11-10 01:33:43)

Blender quit
```
