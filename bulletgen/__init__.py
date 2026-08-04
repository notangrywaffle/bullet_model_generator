"""Generates dimensionally accurate ammunition models for import into Blender.

Everything upstream of `bulletgen.obj` works in millimetres, because that is the
unit cartridge dimensions are published in. The conversion to Blender units
(1 unit = 1 metre) happens once, in the OBJ writer, and nowhere else.
"""

__version__ = "0.1.0"
