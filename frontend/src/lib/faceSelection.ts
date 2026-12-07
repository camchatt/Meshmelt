/**
 * Display triangle → Mesh to CAD Face ID resolution.
 *
 * Canonical identity is always the Mesh to CAD Face ID scoped to a geometry version.
 * Three.js object / mesh / UUID / triangle indices are rendering handles only.
 * Never guess Face ID from position, normals, material, or triangle order.
 */

import type { DisplayMesh } from "./api";

export class FaceMappingError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "FaceMappingError";
  }
}

export type FaceSelection = {
  geometryVersionId: string;
  faceId: string;
  triangleIndex: number;
};

/** Resolve raycast triangle index → Mesh to CAD Face ID for this display mesh. */
export function resolveTriangleToFaceId(
  mesh: DisplayMesh,
  triangleIndex: number
): string {
  if (triangleIndex < 0 || triangleIndex >= mesh.triangle_face_ids.length) {
    throw new FaceMappingError(
      `triangle_index ${triangleIndex} out of range (0..${mesh.triangle_face_ids.length - 1}); cannot resolve Face ID`
    );
  }
  const faceId = mesh.triangle_face_ids[triangleIndex];
  if (!faceId) {
    throw new FaceMappingError(
      `triangle ${triangleIndex} has no Mesh to CAD Face ID; refusing to guess`
    );
  }
  return faceId;
}

export function selectionFromTriangle(
  mesh: DisplayMesh,
  triangleIndex: number
): FaceSelection {
  const faceId = resolveTriangleToFaceId(mesh, triangleIndex);
  const geometryVersionId = mesh.geometry_version_id || mesh.artifact_id;
  return { geometryVersionId, faceId, triangleIndex };
}
