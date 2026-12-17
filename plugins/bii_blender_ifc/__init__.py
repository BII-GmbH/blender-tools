# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from .import_ifc import ImportIFC


def menu(self, context):
    self.layout.operator(ImportIFC.bl_idname, text="Industry Foundation Classes (.ifc)")


def register():
    bpy.utils.register_class(ImportIFC)
    bpy.types.TOPBAR_MT_file_import.append(menu)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu)
    bpy.utils.unregister_class(ImportIFC)
