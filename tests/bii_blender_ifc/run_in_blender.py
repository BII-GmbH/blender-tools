"""Run from Blender against an installed ZIP in a disposable profile."""

import os
from pathlib import Path
import runpy
import sys
import tempfile
import tomllib
import subprocess

import bpy

here = Path(__file__).resolve().parent
if "--" not in sys.argv:
    # Extension installation modifies the profile even with --factory-startup.
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [
                bpy.app.binary_path,
                "-b",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python",
                str(Path(__file__).resolve()),
                "--",
                profile,
            ],
            env=dict(os.environ, BLENDER_USER_RESOURCES=profile),
            check=True,
        )
else:
    profile = Path(sys.argv[-1]).resolve()
    assert Path(bpy.utils.user_resource("EXTENSIONS")).resolve().is_relative_to(profile)
    platform = {"win32": "windows_x64", "linux": "linux_x64", "darwin": "macos_arm64"}[
        sys.platform
    ]
    root = here.parents[1]
    with (root / "plugins/bii_blender_ifc/blender_manifest.toml").open("rb") as manifest:
        version = tomllib.load(manifest)["version"]
    package = root / "dist" / f"bii_blender_ifc-{version}-{platform}.zip"
    assert package.is_file(), package
    result = bpy.ops.extensions.package_install_files(
        filepath=str(package), repo="user_default", enable_on_install=True
    )
    assert result == {"FINISHED"}
    for suite in ("test_import.py", "test_cleanup.py"):
        runpy.run_path(str(here / suite))
    print("BII IFC tests passed", bpy.app.version, platform)
