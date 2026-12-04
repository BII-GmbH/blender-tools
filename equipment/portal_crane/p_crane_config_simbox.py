"""Builds the rigged portal crane from config.json and exports it as a Simbox entity bundle.

    blender -b portal_cran_v.1.2.blend -P p_crane_config_simbox.py

Writes the bundle folder simbox/Portal_Crane/ next to the .blend. Needs the BII Tools extension
(0.3.0 or newer) installed in this Blender; p_crane_config_fbx.py works without it.
"""

import json
from pathlib import Path

import bpy

try:
    from bl_ext.user_default.bii_blender_tools.equipment import rig_api as rig
except ImportError:
    rig = None
if rig is None or not hasattr(bpy.types.Object, "bii_rig"):
    raise SystemExit("p_crane_config_simbox.py needs the BII Tools extension (0.3.0 or newer) installed and enabled")

here = Path(bpy.data.filepath).parent
config = json.loads((here / "config.json").read_text(encoding="utf-8"))
generator = "Portal Crane Generator"

for panel in config.values():          # the panels of the json are the modifier's panels
    rig.set_generator_inputs(generator, panel)

# the generator stands for its rig: the plugin builds the parts from the nodes first
for p in rig.problems(generator):
    print(p)
print(rig.export_simbox(generator, str(here / "simbox")))
