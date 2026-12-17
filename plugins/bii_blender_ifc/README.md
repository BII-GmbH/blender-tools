# BII IFC Importer

Maintainer: Tobias Brandner-Thews

## Installation

Use Blender 5.2 or 5.3. Download the ZIP for your system from [All plugins](https://github.com/BII-GmbH/blender-tools/releases/latest).

| System | Filename ending |
| --- | --- |
| Windows x64 | `windows_x64.zip` |
| Linux x64 (glibc 2.31 or newer) | `linux_x64.zip` |
| macOS on Apple Silicon | `macos_arm64.zip` |

If you used Simple IFC Importer, uninstall it and restart Blender first to avoid duplicate menu entries.
Choose **Edit → Preferences → Get Extensions → Install from Disk** and select the ZIP without extracting it.
All dependencies are bundled for offline use.

## Usage

In Object Mode choose File → Import → Industry Foundation Classes (.ifc). Each import adds one Empty named after the file and separate editable meshes in the active editable collection. The selected Empty controls the entire model. No BIM properties or external links are stored.

## Import options

- **Place at World Origin** is on by default to avoid viewport jitter and gaps. Disable it to preserve survey placement. It moves the combined bounds center to zero and prints the offset in scene units to the system console. Centering files independently can break alignment between models. With original placement, clearing the parent location also brings its children near zero.
- **Center Mesh Origins** centers pivots on local bounds. Disable to retain IFC pivots.
- **Merge by Distance** joins matching open edges within a connected mesh. **Merge Distance** defaults to zero for exact matches. Increase it to close small gaps in scene units. Ambiguous matches and separate shells are skipped.
- **Limited Dissolve** defaults to 0.1°. Disable to retain triangles. Cleanup uses temporary copies and rejects changes that fail validation.
- **Import Materials** copies opaque surface colors to the viewport and Principled shader. In Solid shading choose Color → Material, or use Material Preview. Lighting and color management affect rendered appearance. Transparency and textures are omitted.

Only plain IFC files are supported. The importer reads Body geometry even when an exporter assigns it directly to a building or another spatial container. It skips spaces, annotations, virtual elements, subtraction features and products with only bounding boxes or reference geometry. If no meshes are imported, the error lists skipped IFC classes and counts. Large imports can block the interface. Check the system console for repair details.

The add-on code is GPL-3.0-or-later. Bundled third-party wheels retain their own licenses and notices. IfcOpenShell 0.9.0.post1 is LGPL licensed (https://github.com/IfcOpenShell/IfcOpenShell). NumPy comes from Blender. No network connection is needed at import time.

## Building and testing

Keep local test models in this plugin's `examples/` folder. Git and the ZIP builder ignore the entire folder.

From the repository root with Python 3.11+ including pip and Blender on PATH, run

```sh
python scripts/build_extension.py plugins/bii_blender_ifc
blender -b --factory-startup --python-exit-code 1 --python tests/bii_blender_ifc/run_in_blender.py
```

The builder downloads pinned wheels and writes three ZIPs to `dist/`. The test installs the host ZIP
in a temporary Blender profile and imports synthetic IFC2X3 and IFC4 files via `bpy.ops.import_scene.bii_ifc`.
The Release BII IFC Importer workflow tests each ZIP on both Blender versions before publishing.
