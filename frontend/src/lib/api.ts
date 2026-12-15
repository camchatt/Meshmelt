const BASE = "/api";

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, init);
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`${res.status}: ${text}`);
  }
  return res.json() as Promise<T>;
}

export type Health = {
  ok: boolean;
  ocp_available: boolean;
  ollama_reachable: boolean;
  messages: string[];
};

export type FaceAnalysis = {
  id: string;
  surface_type: string;
  area_mm2: number;
  centroid_mm: number[];
  normal?: number[] | null;
  adjacent_face_ids: string[];
  boundary_edge_ids: string[];
  radius_mm?: number | null;
  provenance?: string;
  analytic_parameters?: Record<string, unknown>;
};

export type GeometryAnalysis = {
  artifact_id: string;
  geometry_version_id?: string;
  face_count: number;
  edge_count: number;
  summary: Record<string, unknown>;
  faces: Record<string, FaceAnalysis>;
  edges: Record<string, unknown>;
  solids: Record<
    string,
    { volume_mm3: number; surface_area_mm2: number; bbox_mm: { min: number[]; max: number[] } }
  >;
  identity_policy?: string;
};

export type DisplayMesh = {
  artifact_id: string;
  geometry_version_id?: string;
  role?: string;
  authoritative_representation?: string;
  tessellation_deflection_mm?: number;
  positions: number[];
  normals: number[];
  indices: number[];
  triangle_face_ids: string[];
  face_id_to_triangle_range?: Record<string, number[]>;
  identity_note?: string;
  iso_positions?: number[];
  iso_source?: "brep_surface_isocurves";
  iso_curve_count?: number;
  iso_positions_limitation?: string;
  iso_report?: { status: "complete" | "partial" | "unavailable"; faces_total: number; faces_drawn: number; faces_skipped: number; curve_count: number; segment_count: number; limitations: string[] };
  edge_positions?: number[];
  edge_source?: "brep_curves";
  edge_display_deflection_mm?: number;
  preview_stride?: number;
};

export type Experiment = {
  experiment_id: string;
  name: string;
  source_artifact_id: string;
  active_artifact_id: string;
};

export type ImportResult = {
  artifact: { artifact_id: string };
  experiment: Experiment;
};

export type AIResponse = {
  available: boolean;
  provider?: string;
  model?: string;
  text?: string;
  plan?: {
    analysis: string;
    goal: string;
    operations: Array<Record<string, unknown>>;
    affected_faces: string[];
  };
  error?: string;
};

export type CompareResult = {
  volume_a_mm3: number;
  volume_b_mm3: number;
  volume_delta_mm3: number;
  area_a_mm2: number;
  area_b_mm2: number;
  area_delta_mm2: number;
  notes: string[];
};

export type FaceResolveResult = {
  geometry_version_id: string;
  face_id: string;
  face: FaceAnalysis;
  brep_resolved: boolean;
  identity_scope: string;
  note: string;
};

export const api = {
  health: () => json<Health>("/health"),
  importStep: async (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return json<ImportResult>("/artifacts/import", { method: "POST", body: fd });
  },
  analysis: (id: string) => json<GeometryAnalysis>(`/artifacts/${id}/analysis`),
  display: (id: string) => json<DisplayMesh>(`/artifacts/${id}/display`),
  face: (artifactId: string, faceId: string) =>
    json<FaceResolveResult>(`/artifacts/${artifactId}/faces/${faceId}`),
  experiments: () => json<Experiment[]>("/experiments"),
  experiment: (id: string) => json<Experiment>(`/experiments/${id}`),
  executeOps: (expId: string, artifactId: string, operations: unknown[]) =>
    json<{
      ok: boolean;
      candidate_artifact_id?: string;
      validation_errors: string[];
      execution_errors: string[];
    }>(`/experiments/${expId}/operations/execute`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ artifact_id: artifactId, operations }),
    }),
  compare: (expId: string, a: string, b: string) =>
    json<CompareResult>(`/experiments/${expId}/compare?a=${a}&b=${b}`),
  aiAnalyze: (artifactId: string, prompt: string, selectedIds: string[]) =>
    json<AIResponse>("/ai/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        artifact_id: artifactId,
        user_prompt: prompt,
        selected_ids: selectedIds,
      }),
    }),
};
