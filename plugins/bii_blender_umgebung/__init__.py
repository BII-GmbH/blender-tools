"""Umgebung zu Bahnstrecken aus OpenStreetMap / OpenRailwayMap und Höhendaten.

Baut Kilometrierung, Gleisachsen, Gelände mit Kartentextur und Gebäude auf.
"""

import importlib
import sys

from . import (buildings, builder, corridor, dgm, geoproxy, maptexture, operators, overpass,
               projection, props, railgeom, selector, simbox, tracknetwork, uitext, ui)

_modules = (projection, simbox, geoproxy, overpass, railgeom, tracknetwork, dgm, corridor, maptexture,
            selector, buildings, builder, uitext, props, operators, ui)


def _reload():
    """Erlaubt „Reload Scripts“ während der Entwicklung."""
    for module in _modules:
        if module.__name__ in sys.modules:
            importlib.reload(module)


if "bpy" in locals():                                             # pragma: no cover
    _reload()

import bpy  # noqa: E402, F401  (für den Reload-Test oben)


def register():
    props.register()
    operators.register()
    ui.register()


def unregister():
    geoproxy.stop()
    ui.unregister()
    operators.unregister()
    props.unregister()


if __name__ == "__main__":                                        # pragma: no cover
    register()
