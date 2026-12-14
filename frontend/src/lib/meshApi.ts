import type { DisplayMesh, GeometryAnalysis } from "./api";
export type ReconstructionIntent = { thread_pitch_mm: number; head_diameter_mm: number; overall_length_mm: number };
export type RecoveryPolicy = "analytic" | "mesh" | "faceted";
export type RecoveryStrategy = "auto" | "generic" | "radial_shell" | "mechanical_joint" | "smooth_dome" | "smooth_primitives" | "general_smooth";
export type StrategyOptions = { bore_diameter_mm?: number; torus_major_radius_mm?: number; dome_height_mm?: number; max_deviation_mm?: number; fit_selection_mm?: number; sewing_tolerance_mm?: number };
export type StepDownload = {
  allowed: boolean; above_tolerance: boolean; warning_required?: boolean; reason?: string;
  failed_checks?: string[];
  check_results?: { check: string; label: string; status: "failed" | "not_verified" }[];
};

export type Quality = {
  download?: StepDownload;
  criteria_policy?: string;
  warnings?: string[];
  fit_mesh?: { source_triangles: number; fit_triangles: number };
  fit_reference?: "normalized original mesh";
  automatic_fallback?: { reason?: string; attempted?: boolean };
  reconstruction?: { status: string; reason?: string; message?: string; strategy?: string; max_deviation_mm?: number; smooth_faces?: number; source_triangles_replaced?: number; transition_faces?: number };
  acceptance: Record<string, boolean | null>;
  source_health: { triangles: number; boundary_edges: number; nonmanifold_edges: number; volume_mm3: number };
  step_quality: { topology?: { faces: number }; surface_type_counts: Record<string, number>; solids: number; free_edges: number; volume_relative_error: number; face_reduction_fraction: number; brep_closed_orientable_genus?: number; };
  fidelity: { mesh_to_step_proxy: { max_mm: number }; step_surface_to_mesh: { max_mm: number }; limitation: string };
  representation: { classification: string; preserved_source_patch_union_area_pct?: number; not_an_all_analytic_reconstruction?: boolean; source_recovered_area_pct?: number; source_recovered_curved_area_pct?: number; source_transition_area_pct?: number; source_unchanged_facet_area_pct?: number; };
};
export type MeshJob = {
  id: string; name: string; status: "preparing" | "ready" | "running" | "complete" | "rejected" | "failed" | "cancelled";
  created_at: number; started_at?: number; finished_at?: number;
  policy?: RecoveryPolicy; intent?: ReconstructionIntent; tolerance_mm: number; error?: string;
  strategy?: RecoveryStrategy; strategy_options?: StrategyOptions;
  progress?: { stage: string; message: string; updated_at?: number }; original_filename?: string; source_preview_ready?: boolean; candidate_preview_ready?: boolean; step_ready?: boolean; step_size_bytes?: number; report_ready?: boolean;
  source_info?: { sha256: string; original_health?: { triangles: number }; health: { triangles: number; connected_components?: number; expected_material_solids?: number; vertices: number; boundary_edges: number; nonmanifold_edges: number; watertight: boolean }; incidence: { nonmanifold_vertex_links: number }; units: string };
  import_report?: { triangles: number; original_bytes?: number; connected_shells?: number; source_units?: string; working_units?: string };
  working_preview_ready?: boolean; cleaned_mesh_ready?: boolean;
  repair?: { status: string; changed: boolean; message?: string; before?: {triangles: number}; after?: {triangles: number} };
  source_intersections?: { passed: boolean; status: string; message: string; hits: {triangles: number[]}[] };
  step_download_ready?: boolean; step_download?: StepDownload;
  quality?: Quality;
};
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/mesh${path}`, init);
  if (!response.ok) { let message = response.statusText; try { const body = await response.json(); message = body.detail || message; } catch { /* retain HTTP message */ } throw new Error(message); }
  return response.json() as Promise<T>;
}
export const meshApi = {
  project: () => request<{job_id: string | null; revision: number}>("/project"),
  status: () => request<{ available: boolean; busy: boolean; sample_available: boolean; cad_triangle_limit: number; faceted_triangle_limit?: number; general_smooth_triangle_limit?: number; dense_fit_mesh?: boolean; max_upload_mb?: number; cancel_available?: boolean }>("/status"),
  sample: () => request<MeshJob>("/samples/bolt", { method: "POST" }),
  upload: (file: File) => { const body = new FormData(); body.append("file", file); return request<MeshJob>("/jobs", { method: "POST", body }); },
  cancel: (id: string) => request<{job_id: string | null}>(`/jobs/${id}/cancel`, { method: "POST" }),
  get: (id: string) => request<MeshJob>(`/jobs/${id}`),
  convert: (id: string, policy: RecoveryPolicy, intent?: ReconstructionIntent, strategy: RecoveryStrategy = "auto", strategy_options?: StrategyOptions) => request<MeshJob>(`/jobs/${id}/convert`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ policy, tolerance_mm: .01, intent, strategy, strategy_options }) }),
  display: (id: string, role: "source" | "working" | "candidate") => request<DisplayMesh>(`/jobs/${id}/display/${role}`),
  analysis: (id: string) => request<GeometryAnalysis>(`/jobs/${id}/analysis`),
  download: (id: string, type: "step" | "report" | "construction" | "source" | "original" | "cleaned" | "repair" | "import" | "log" | "smooth_report" | "source_check") => `/api/mesh/jobs/${id}/download/${type}`,
};
