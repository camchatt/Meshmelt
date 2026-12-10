"""Unit validation shared by the app and the geometry worker."""

UNIT_SCALE = {
    "micron": 0.001,
    "millimeter": 1.0,
    "centimeter": 10.0,
    "inch": 25.4,
    "foot": 304.8,
    "meter": 1000.0,
}


def validate_source_unit(extension, source_unit):
    if source_unit is None:
        return
    if extension == ".3mf":
        raise ValueError("3MF imports use the units specified by the file format")
    if source_unit not in UNIT_SCALE:
        raise ValueError("Choose a supported source unit for STL or OBJ")
