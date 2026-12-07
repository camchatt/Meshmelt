/**
 * Coordinate conventions — must match backend/converter_app/coords.py
 *
 * OCC storage: native. Display mesh already remapped to Three Y-up by backend:
 *   (x, y, z)_occ → (x, z, y)_three
 *
 * Frontend must NOT apply a second remap to positions from /display.
 * Face-label diagnostics may remap authoritative OCC centroids once here for overlay.
 */
export const DISPLAY_FRAME = "three_y_up" as const;
export const OCC_TO_THREE_DOC =
  "xyz_occ -> xzy_three (applied once in backend tessellator)";

/** Remap an OCC point to Three Y-up (for diagnostic labels from analysis centroids). */
export function occPointToThree(x: number, y: number, z: number): [number, number, number] {
  return [x, z, y];
}
