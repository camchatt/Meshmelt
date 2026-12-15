import { useCallback, useEffect, useRef, useState } from "react";
import { Viewport } from "./Viewport";
import { SamplePicker, readSampleMesh, type SampleMesh } from "./SamplePicker";
import { meshApi, type MeshJob, type ReconstructionIntent, type RecoveryStrategy, type RecoveryPolicy } from "../lib/meshApi";
import type { DisplayMesh, GeometryAnalysis } from "../lib/api";
import type { FaceSelection } from "../lib/faceSelection";

const conversionModes = {
  analytic: { label: "Smooth (recommended)", description: "Fits smooth CAD surfaces where possible. Auto can fall back to flat faces." },
  mesh: { label: "Strict mesh fidelity", description: "Targets a 0.01 mm match to the mesh, keeping flat patches where needed." },
  faceted: { label: "Faceted STEP", description: "Builds flat CAD faces from the mesh triangles." },
} satisfies Record<RecoveryPolicy, { label: string; description: string }>;
const conversionOrder: RecoveryPolicy[] = ["analytic", "mesh", "faceted"];

const conversionStages: Record<string, string> = {
  inspect_intersections: "Check source geometry", inspect: "Read prepared mesh", fit: "Fit CAD surfaces",
  segment_init: "Identify surface regions", segment_axes: "Identify surface regions", segment_pass1: "Fit CAD surfaces", segment_pass2: "Refine CAD surfaces", segment_cleanup: "Check surface regions",
  reconstruct_shell_fit: "Fit CAD surfaces", reconstruct_shell_sew: "Build connected CAD surfaces", reconstruct_joint: "Build CAD features",
  build: "Build BRep", build_boundaries: "Build CAD boundaries", build_edges: "Build CAD edges", build_faces: "Build CAD faces", build_sew: "Join CAD faces", write_step: "Write STEP", faceted_build: "Build faceted CAD",
  validate: "Measure CAD against the mesh", validate_reference: "Measure CAD against the mesh", validate_upload: "Check upload and working mesh", topology: "Check CAD topology", preview: "Prepare CAD preview",
};
const duration = (seconds: number) => `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`;
const number = (value?: number, digits = 4) => value == null ? "—" : value.toLocaleString(undefined, { maximumFractionDigits: digits });

export function MeshWorkbench() {
  const standalone = Boolean((window as Window & { meshToCadStandalone?: boolean }).meshToCadStandalone);
  const [now, setNow] = useState(Date.now() / 1000);
  const [quitting, setQuitting] = useState(false);
  const [job, setJob] = useState<MeshJob | null>(null);
  const [cadTriangleLimit, setCadTriangleLimit] = useState(500000);
  const [facetedTriangleLimit, setFacetedTriangleLimit] = useState(50000);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [source, setSource] = useState<DisplayMesh | null>(null);
  const [working, setWorking] = useState<DisplayMesh | null>(null);
  const [showCleaned, setShowCleaned] = useState(true);
  const [candidate, setCandidate] = useState<DisplayMesh | null>(null);
  const [analysis, setAnalysis] = useState<GeometryAnalysis | null>(null);
  const [policy, setPolicy] = useState<RecoveryPolicy>("analytic");
  const [strategy, setStrategy] = useState<RecoveryStrategy>("auto");
  const [boreDiameter, setBoreDiameter] = useState("");
  const [ringGap, setRingGap] = useState("");
  const [domeHeight, setDomeHeight] = useState("");
  const [maxDeviation, setMaxDeviation] = useState("0.1");
  const [threadPitch, setThreadPitch] = useState("");
  const [headDiameter, setHeadDiameter] = useState("");
  const [overallLength, setOverallLength] = useState("");
  const [comparison, setComparison] = useState<"compare" | "source" | "candidate">("compare");
  const [preset, setPreset] = useState("iso");
  const [wireframe, setWireframe] = useState(false);
  const [showEdges, setShowEdges] = useState(true);
  const [showIsocurves, setShowIsocurves] = useState(true);
  const [selection, setSelection] = useState<{ role: string; face: FaceSelection } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [samplePickerOpen, setSamplePickerOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const previewKeys = useRef(new Set<string>());
  const mutation = useRef(0);
  const uploading = useRef(false);
  const activeJob = useRef<string | null>(null);
  const preparing = job?.status === "preparing";
  const converting = job?.status === "running";
  const running = preparing || converting;
  useEffect(() => {
    setNow(Date.now() / 1000);
    if (!running) return;
    const timer = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => window.clearInterval(timer);
  }, [running, job?.id]);
  const elapsed = job ? Math.max(0, Math.floor((job.finished_at ?? now) - (job.started_at ?? job.created_at))) : 0;
  const elapsedText = `${Math.floor(elapsed / 3600) ? Math.floor(elapsed / 3600) + ":" : ""}${String(Math.floor(elapsed / 60) % 60).padStart(2, "0")}:${String(elapsed % 60).padStart(2, "0")}`;
  const originalTriangles = job?.repair?.before?.triangles ?? job?.source_info?.original_health?.triangles ?? job?.import_report?.triangles ?? job?.source_info?.health.triangles;
  const cleanedTriangles = job?.repair?.after?.triangles ?? job?.source_info?.health.triangles;
  const busy = running || sending;
  const usesThreadDimensions = policy === "analytic" && [threadPitch, headDiameter, overallLength].some((value) => value.trim() !== "");
  const selectedTriangleLimit = policy === "faceted" ? facetedTriangleLimit : cadTriangleLimit;
  const tooDense = (cleanedTriangles ?? originalTriangles ?? 0) > selectedTriangleLimit;
  const adopt = useCallback((next: MeshJob) => {
    if (activeJob.current !== next.id) {
      setPolicy(next.policy || "analytic");
      if (!next.intent) setStrategy(next.strategy || "auto");
      setMaxDeviation(String(next.strategy_options?.max_deviation_mm ?? .1));
      setBoreDiameter(next.strategy_options?.bore_diameter_mm == null ? "" : String(next.strategy_options.bore_diameter_mm));
      setRingGap(next.strategy_options?.torus_major_radius_mm == null ? "" : String(next.strategy_options.torus_major_radius_mm));
      setDomeHeight(next.strategy_options?.dome_height_mm == null ? "" : String(next.strategy_options.dome_height_mm));
      setThreadPitch(next.intent ? String(next.intent.thread_pitch_mm) : "");
      setHeadDiameter(next.intent ? String(next.intent.head_diameter_mm) : "");
      setOverallLength(next.intent ? String(next.intent.overall_length_mm) : "");
    }
    activeJob.current = next.id; setJob(next);
  }, []);
  const clearWorkspace = useCallback(() => {
    activeJob.current = null; previewKeys.current.clear();
    setJob(null); setSource(null); setWorking(null); setCandidate(null); setAnalysis(null);
    setSelection(null); setDomeHeight(""); setBoreDiameter(""); setRingGap(""); setThreadPitch(""); setHeadDiameter(""); setOverallLength(""); setError(null); setShowCleaned(true);
  }, []);
  useEffect(() => {
    localStorage.removeItem("mesh-to-cad-mesh-job");
    meshApi.status().then((status) => { setAvailable(status.available); setCadTriangleLimit(status.cad_triangle_limit || 500000); setFacetedTriangleLimit(status.faceted_triangle_limit || 50000); }).catch(() => { setAvailable(false); setError("Local backend is not reachable. Run Meshmelt.exe to reopen the local workbench."); });
    let alive = true, loading = false;
    const load = async () => {
      if (loading || uploading.current) return;
      loading = true; const generation = mutation.current;
      try {
        const project = await meshApi.project();
        if (!alive || uploading.current || generation !== mutation.current) return;
        if (!project.job_id) { if (activeJob.current) clearWorkspace(); return; }
        const next = await meshApi.get(project.job_id);
        if (!alive || uploading.current || generation !== mutation.current) return;
        if (activeJob.current !== next.id) clearWorkspace();
        adopt(next);
      } catch (e) { if (alive && generation === mutation.current) setError(String(e)); }
      finally { loading = false; }
    };
    void load(); const interval = window.setInterval(load, 800);
    return () => { alive = false; window.clearInterval(interval); };
  }, [adopt, clearWorkspace]);
  useEffect(() => {
    if (!job) return;
    if (job.source_preview_ready && !previewKeys.current.has(job.id + "source")) {
      previewKeys.current.add(job.id + "source"); meshApi.display(job.id, "source").then((display) => { if (activeJob.current === job.id) setSource(display); }).catch((e) => { previewKeys.current.delete(job.id + "source"); console.warn("Preview will retry", e); });
    }
    if (job.working_preview_ready && !previewKeys.current.has(job.id + "working")) {
      previewKeys.current.add(job.id + "working"); meshApi.display(job.id, "working").then((display) => { if (activeJob.current === job.id) setWorking(display); }).catch((e) => { previewKeys.current.delete(job.id + "working"); console.warn("Preview will retry", e); });
    }
    if (job.candidate_preview_ready && !previewKeys.current.has(job.id + "candidate")) {
      previewKeys.current.add(job.id + "candidate"); meshApi.display(job.id, "candidate").then((display) => { if (activeJob.current === job.id) setCandidate(display); }).catch((e) => { previewKeys.current.delete(job.id + "candidate"); console.warn("Preview will retry", e); });
    }
    if (job.candidate_analysis_ready && !previewKeys.current.has(job.id + "analysis")) {
      previewKeys.current.add(job.id + "analysis"); meshApi.analysis(job.id).then((facts) => { if (activeJob.current === job.id) setAnalysis(facts); }).catch((e) => { previewKeys.current.delete(job.id + "analysis"); console.warn("CAD analysis will retry", e); });
    }
  }, [job]);
  const open = async (selection: File | SampleMesh) => {
    if (uploading.current) return;
    const file = selection instanceof File ? selection : null;
    if (file && !/\.(stl|obj|3mf)$/i.test(file.name)) { setError("Choose an STL, OBJ or 3MF file."); return; }
    uploading.current = true; mutation.current++; setError(null); setSending(true); setSamplePickerOpen(false);
    try {
      const next = selection instanceof File ? await meshApi.upload(selection)
        : selection.kind === "bolt" ? await meshApi.sample() : await meshApi.upload(await readSampleMesh(selection));
      clearWorkspace(); adopt(next);
    }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { uploading.current = false; setSending(false); }
  };
  const cancel = async () => {
    if (!job || !running || sending) return;
    setSending(true); setError(null);
    try { adopt(await meshApi.cancel(job.id)); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setSending(false); }
  };
  const convert = async () => {
    if (!job || busy) return;
    uploading.current = true; mutation.current++; setSending(true); setError(null);
    try {
      let intent: ReconstructionIntent | undefined;
      if (policy === "analytic" && [threadPitch, headDiameter, overallLength].some((value) => value.trim() !== "")) {
        const values = [threadPitch, headDiameter, overallLength].map(Number);
        if (!values.every((value) => Number.isFinite(value) && value > 0)) throw new Error("Enter all three known dimensions as positive values in Millimeters, or leave all three blank.");
        intent = { thread_pitch_mm: values[0], head_diameter_mm: values[1], overall_length_mm: values[2] };
      }
      const selectedStrategy = policy !== "analytic" || intent ? "generic" : strategy;
      const target = Number(maxDeviation);
      if (selectedStrategy !== "generic" && (!Number.isFinite(target) || target <= 0 || target > 1)) throw new Error("Enter a surface deviation target between 0 and 1 mm.");
      const height = domeHeight.trim() === "" ? undefined : Number(domeHeight);
      if (selectedStrategy === "smooth_dome" && height !== undefined && (!Number.isFinite(height) || height <= 0 || height > 1000)) throw new Error("Enter a positive dome height up to 1000 mm, or leave blank to recover the source.");
      const bore = boreDiameter.trim() === "" ? undefined : Number(boreDiameter);
      const gap = ringGap.trim() === "" ? undefined : Number(ringGap);
      if (selectedStrategy === "smooth_primitives" && [bore, gap].some((v) => v !== undefined && (!Number.isFinite(v) || v <= 0 || v > 1000))) throw new Error("Enter positive feature dimensions, or leave blank for source recovery.");
      const next = await meshApi.convert(job.id, policy, intent, selectedStrategy, selectedStrategy === "generic" ? undefined : { max_deviation_mm: target, ...(selectedStrategy === "smooth_primitives" ? { bore_diameter_mm: bore, torus_major_radius_mm: gap } : {}), ...(selectedStrategy === "smooth_dome" && height !== undefined ? { dome_height_mm: height } : {}) }); setCandidate(null); setAnalysis(null); setSelection(null); adopt(next);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { uploading.current = false; setSending(false); }
  };
  const quality = job?.quality;
  const solid = quality?.acceptance.valid_complete_solid;
  const fidelity = quality?.acceptance.sampled_fidelity_within_target && quality?.acceptance.original_upload_fit_within_target !== false;
  const surfaceChecks = quality?.surface_quality?.checks;
  const accepted = job?.status === "complete" && quality?.acceptance.accepted === true;
  const downloadReady = Boolean(job?.step_download_ready);
  const downloadPolicy = job?.step_download ?? quality?.download;
  const downloadWarning = downloadReady && downloadPolicy?.warning_required === true;
  const failedChecks = downloadPolicy?.check_results ?? [];
  const aboveTolerance = downloadReady && downloadPolicy?.above_tolerance === true;
  const planarMode = quality?.criteria_policy === "planar_source_fidelity";
  const facetedMode = quality?.criteria_policy === "faceted_source_fidelity";
  const conformingMode = quality?.representation.classification === "mixed_analytic_and_source_conforming_patches";
  const intentMode = quality?.criteria_policy === "smooth_user_intent";
  const strategyMode = quality?.criteria_policy === "smooth_reconstruction" || quality?.criteria_policy === "smooth_primitives" || quality?.criteria_policy === "general_smooth";
  const targetTolerance = strategyMode ? quality?.reconstruction?.max_deviation_mm ?? job?.strategy_options?.max_deviation_mm ?? .1 : job?.tolerance_mm;
  const rejected = !running && Boolean(quality) && !downloadReady;
  const hasMeasurements = Boolean(quality?.step_quality && quality?.fidelity);
  const outputFaces = quality?.step_quality?.topology?.faces ?? analysis?.face_count ?? (quality?.step_quality?.surface_type_counts ? Object.values(quality.step_quality.surface_type_counts).reduce((a, b) => a + b, 0) : undefined);
  const face = selection?.role === "candidate" && analysis ? analysis.faces[selection.face.faceId] : null;
  const phaseTitle = preparing ? "Preparing mesh for conversion" : converting ? downloadReady ? "STEP ready · preparing CAD preview" : "Converting mesh to CAD" : job?.repair?.status === "ready" && job?.source_intersections?.passed !== false ? "Ready to convert" : "Mesh preparation needs review";
  const preparationStage = job?.progress?.stage === "repair_crossings" ? (/repairing/i.test(job.progress.message) ? "Repair crossings and rebuild a working mesh" : "Check mesh surface crossings") : job?.progress?.stage === "inspect_intersections" ? "Verify the prepared mesh" : "Inspect and prepare a working copy";
  const phaseStage = preparing ? preparationStage : conversionStages[job?.progress?.stage || ""] || "Process CAD geometry";
  const stageAge = job?.progress?.updated_at == null ? null : Math.max(0, now - job.progress.updated_at);
  const checkAge = job?.monitor?.checked_at == null ? null : Math.max(0, now - job.monitor.checked_at);
  const workerState = job?.monitor?.state === "running" ? "Local worker running" : job?.monitor?.state === "stopping" ? "Stopping local worker" : job?.monitor?.state === "starting" ? "Starting local worker" : "Monitoring local processing";
  const preparationFinished = job?.status === "ready";
  const preparationReady = preparationFinished && job?.repair?.status === "ready" && job?.source_intersections?.passed !== false;
  const cancelledPreparation = job?.status === "cancelled" && job?.operation === "prepare";
  const displaySource = showCleaned && job?.working_preview_ready ? working : source;
  const pane = (role: "source" | "candidate") => <div className="recovery-view" key={role}>
    <div className="view-heading"><strong>{role === "source" ? (showCleaned ? "Processed mesh" : "Original mesh") : "BRep candidate"}</strong><span>{role === "source" ? (showCleaned && working ? "Repaired working copy" : "Original geometry") : candidate ? (planarMode ? "Planar CAD · reconstructed planes" : facetedMode ? "Faceted STEP · planar source faces" : conformingMode ? "Mixed CAD · analytic surfaces and retained patches" : job?.policy === "analytic" ? "Smooth analytic · BRep curves" : "Strict fidelity · BRep curves") : "Waiting for conversion"}</span></div>
    <div className="preview-face-count">{role === "source" ? (cleanedTriangles != null ? `${number(showCleaned ? cleanedTriangles : originalTriangles, 0)} ${showCleaned ? "processed" : "original"} mesh faces (triangles) · Original: ${number(originalTriangles, 0)} · Cleaned: ${number(cleanedTriangles, 0)}` : "Mesh face count pending") : outputFaces != null ? `${number(outputFaces, 0)} CAD faces` : "CAD face count pending"}</div>
    <Viewport key={`${role}:${source?.artifact_id ?? "empty"}:${candidate?.artifact_id ?? "pending"}`} mesh={role === "source" ? displaySource : candidate} analysis={role === "candidate" ? analysis : null} selectedFaceId={selection?.role === role ? selection.face.faceId : null} onSelectFace={(picked) => setSelection(picked ? { role, face: picked } : null)} viewMode="perspective" cameraPreset={preset} showFaceIdDiagnostics={false} wireframe={false} showHelpers={false} showEdges={role === "candidate" ? showEdges : wireframe} showIsocurves={role === "candidate" && showIsocurves} />
    {!(role === "source" ? displaySource : candidate) && <div className="view-empty"><div className="empty-symbol">◇</div><strong>{role === "source" ? preparing ? "Preparing the mesh preview" : "Start with an engineered mesh" : preparing ? "CAD conversion has not started" : "Recover editable CAD surfaces"}</strong><p>{role === "source" ? preparing ? "Inspection and any required repair run on a working copy. The original is preserved." : "Open STL, OBJ or 3MF, or browse samples." : preparing ? "Review the prepared mesh when this step finishes, then choose Convert to STEP." : "Select a mode, then convert. The original stays intact."}</p></div>}
  </div>;
  if (quitting) return <div className="desktop-stopped"><img className="meshmelt-logo stopped-logo" src="/assets/brand/meshmelt-logo-reversed.svg" alt="Meshmelt" /><h1>Meshmelt stopped</h1><p>Your models and jobs remain saved locally. You can close this tab.</p><p>Run Meshmelt.exe to open the workbench again.</p></div>;
  return <div className="mesh-workbench">
    <header className="recovery-header"><div><img className="meshmelt-logo" src="/assets/brand/meshmelt-logo-reversed.svg" alt="Meshmelt" /><span className="header-divider" /><span>Mesh to CAD</span></div><div className="header-actions"><span className="local-badge"><i /> Local processing</span>{standalone ? <button className="quit-app" disabled={quitting} onClick={async () => { if (busy && !window.confirm("A job is running. Quit and interrupt it? Your source stays saved.")) return; try { await fetch("/api/desktop/quit", { method: "POST", headers: { "X-Mesh-To-Cad-Session": (window as Window & { meshToCadSession?: string }).meshToCadSession || "" } }); setQuitting(true); } catch { setError("Could not stop the app. Close Meshmelt.exe from Task Manager if needed."); } }}>Quit app</button> : null}</div></header>
    <div className="recovery-body"><aside className="recovery-sidebar" aria-label="Conversion controls"><div className="sidebar-content">
      <div className={`mesh-drop ${dragging ? "dragging" : ""}`} onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={(e) => { e.preventDefault(); setDragging(false); const file = e.dataTransfer.files[0]; if (file) void open(file); }}>
        <input ref={input} type="file" accept=".stl,.obj,.3mf" aria-label="Choose STL, OBJ or 3MF mesh" hidden onChange={(e) => { const file = e.target.files?.[0]; if (file) void open(file); e.target.value = ""; }} />
        <div className="mesh-open-actions">
          <button type="button" className="open-mesh-button" disabled={sending || available === false} onClick={() => input.current?.click()}>Open mesh</button>
          <button type="button" className="sample-button" disabled={busy || available === false} onClick={() => setSamplePickerOpen(true)}>Browse samples</button>
        </div>
        {!job && <small>STL, OBJ or 3MF · up to 50 MB</small>}
      </div>
      {samplePickerOpen && <SamplePicker onPick={(sample) => void open(sample)} onClose={() => setSamplePickerOpen(false)} />}
      {job && <div className={`source-file ${running ? "processing" : ""}`}><span aria-label={running ? "Processing" : undefined}>◧</span><div><strong title={job.name}>{job.name}</strong>{(cleanedTriangles ?? originalTriangles) != null && <small>{number(cleanedTriangles ?? originalTriangles, 0)} triangles{job.repair?.changed ? " · cleaned" : ""}</small>}{!running && !preparationFinished && <small>Elapsed: {elapsedText}</small>}</div></div>}
      <fieldset className="mode-section" disabled={busy}>
        <legend>Conversion mode</legend>
        {conversionOrder.map((value) => <label className={`mode-card ${policy === value ? "chosen" : ""}`} key={value}>
          <input type="radio" name="conversion-mode" value={value} checked={policy === value} onChange={() => setPolicy(value)} />
          <span>{conversionModes[value].label}</span>
        </label>)}
        <p className="mode-description" role="status">{conversionModes[policy].description}</p>
      </fieldset>

      {policy === "analytic" && <details className="sidebar-disclosure advanced-settings">
        <summary>Advanced settings{(usesThreadDimensions || strategy !== "auto" || maxDeviation !== "0.1") && <small>{usesThreadDimensions ? "Thread dimensions" : "Custom"}</small>}</summary>
        {usesThreadDimensions && <p className="sidebar-note">Thread reconstruction uses your confirmed dimensions.</p>}
        {policy === "analytic" && !usesThreadDimensions && <div className="recovery-method"><label htmlFor="recovery-method">Recovery method</label><select id="recovery-method" disabled={busy} value={strategy} onChange={(event) => { setStrategy(event.target.value as RecoveryStrategy); if (event.target.value === "smooth_dome") setMaxDeviation("0.4"); }}><option value="auto">Auto — check supported methods</option><option value="general_smooth">General smooth surfaces</option><option value="smooth_primitives">Smooth mechanical primitives</option><option value="smooth_dome">Smooth dome reconstruction</option><option value="radial_shell">Smooth shell reconstruction</option><option value="mechanical_joint">Threaded socket joint reconstruction</option><option value="generic">Legacy analytic fitting</option></select>{strategy === "smooth_primitives" && <div className="known-dimensions"><label>Bore diameter (mm)<input aria-label="Bore diameter (mm)" type="number" min="0.001" disabled={busy} value={boreDiameter} onChange={(event) => setBoreDiameter(event.target.value)} placeholder="Recover source dimensions" /></label><label>Torus major radius (mm)<input aria-label="Torus major radius (mm)" type="number" min="0.001" disabled={busy} value={ringGap} onChange={(event) => setRingGap(event.target.value)} placeholder="Recover source radius" /></label><small>Bounded Z-axis shafts, full tori, rectangular drilled plates and round boss mounts. Leave dimensions blank to recover the source. Feature changes are measured against the original mesh and may exceed its fit target.</small></div>}{strategy === "smooth_dome" && <div className="known-dimensions"><label>Dome height (mm)<input aria-label="Dome height (mm)" type="number" min="0.001" max="1000" step="0.5" disabled={busy} value={domeHeight} onChange={(event) => setDomeHeight(event.target.value)} placeholder="Recover source height" /></label><small>Closed annular-grid domes only. Leave blank to fit the source. Set height to regenerate the smooth cap while keeping its footprint and skirt; cap rise must stay within 0.5-2 times the source. Changed designs are checked against the height-adjusted source.</small></div>}{strategy !== "generic" && <div className="known-dimensions"><label>Surface deviation target (mm)<input aria-label="Surface deviation target (mm)" type="number" min="0.001" max="1" step="0.01" disabled={busy} value={maxDeviation} onChange={(event) => setMaxDeviation(event.target.value)} /></label><small>Declared target for the supported reconstruction methods. Measured deviations remain in the result. Legacy analytic fitting and Strict fidelity keep their separate 0.01 mm target.</small></div>}</div>}
        <details className="known-dimensions">
          <summary>Thread dimensions (optional)</summary>
          <p>Use this for a threaded bolt when you want Meshmelt to rebuild the thread from confirmed dimensions.</p>
          <fieldset disabled={busy}>
            <label>Thread pitch (mm)<input type="number" min="0" step="any" value={threadPitch} onChange={(event) => setThreadPitch(event.target.value)} /></label>
            <label>Head diameter (mm)<input type="number" min="0" step="any" value={headDiameter} onChange={(event) => setHeadDiameter(event.target.value)} /></label>
            <label>Overall length (mm)<input type="number" min="0" step="any" value={overallLength} onChange={(event) => setOverallLength(event.target.value)} /></label>
          </fieldset>
          <small>Enter all three for thread reconstruction. Leave all three blank for regular Smooth conversion.</small>
        </details>
      </details>}

      {(running || preparationFinished) && <section className={`processing-status ${running ? "active" : "ready"}`} aria-label="Processing status" aria-busy={running}>
        <div role="status" className="phase-heading">{running && <span className="progress-spinner" aria-hidden="true" />}<strong>{phaseTitle}</strong></div>
        {preparing && <p>Meshmelt inspects the upload, repairs recoverable defects and rebuilds a working mesh where needed. The original is preserved. CAD conversion has not started.</p>}
        {converting && <p>{downloadReady ? "Export checks passed. Download STEP now while the optional preview finishes." : "CAD surfaces are being built and checked against the prepared mesh. The original is preserved."}</p>}
        {preparationReady && <p>{job?.repair?.changed ? "A repaired working mesh is ready for review." : "The mesh passed preprocessing."} The original is preserved. CAD conversion starts when you choose Convert to STEP.</p>}
        {preparationFinished && !preparationReady && <p>Mesh preparation found defects that could not be verified as repaired. CAD conversion has not started. Review the repair and crossing reports, or reopen a repaired copy.</p>}
        <div className="phase-timing"><span>Elapsed: <time>{elapsedText}</time></span>{running && <span>{workerState}{checkAge != null && ` · checked ${duration(checkAge)} ago`}</span>}</div>
        {running && <div className="phase-activity"><strong>{phaseStage}</strong><p>{job?.progress?.message || (preparing ? "Starting mesh inspection…" : "Starting CAD conversion…")}</p>{stageAge != null && <small>Last stage update {duration(stageAge)} ago. {job?.monitor?.state === "running" && "The local worker is still running."}</small>}<a href={meshApi.download(job!.id, "log")}>Live conversion log</a></div>}
      </section>}
      <button className="convert-button" disabled={!job || tooDense || busy || available === false || job.source_intersections?.passed === false || !job.source_preview_ready || (job.repair != null && job.repair.status !== "ready")} onClick={() => void convert()}>{preparing ? "Preparing mesh…" : converting ? "Converting…" : "Convert to STEP"}</button>
      {running && <button className="cancel-button" disabled={sending} onClick={() => void cancel()}>{sending ? "Cancelling…" : preparing ? "Cancel preparation" : "Cancel conversion"}</button>}
      {job && downloadReady && job.step_ready && <div className="download-actions primary-download" role="status"><a className="download-step" href={meshApi.download(job.id, "step")}>{downloadWarning ? "Download STEP anyway" : facetedMode ? "Download faceted STEP" : "Download STEP"}</a></div>}
      {job?.status === "cancelled" && <div role="status" className="notice"><strong>{cancelledPreparation ? "Mesh preparation cancelled" : "Conversion cancelled"}</strong><p>{cancelledPreparation ? "The original is preserved. Reopen the mesh to finish preparation before converting." : "The source is preserved. Choose a mode and convert again when ready."}</p></div>}
      {job?.preview_error && <div role="status" className="notice amber"><strong>CAD preview unavailable</strong><p>{downloadReady ? "The STEP passed its export checks and can be downloaded. Open it in your CAD editor to inspect the result." : "Review the conversion result and log for details."}</p></div>}
      {available === false && <p className="notice bad">The converter runtime is unavailable. Re-extract the complete Meshmelt package and reopen Meshmelt.exe.</p>}
      {error && <div role="alert" className="notice error-notice">{error}</div>}
      {tooDense && <div className="notice amber"><strong>Mesh imported</strong><p>This mesh has {number(cleanedTriangles ?? originalTriangles, 0)} triangles. This recovery mode supports up to {number(selectedTriangleLimit, 0)} triangles. You can inspect and download this mesh; reduce a copy before converting to STEP.</p></div>}
      {job?.repair && job.repair.status !== "ready" && <div className={`notice ${job.repair.status === "ready" ? "" : "amber"}`}><strong>{job.repair.status === "ready" ? (job.repair.changed ? "Mesh cleaned" : "Mesh checks passed") : "Repair needs review"}</strong><p>{job.repair.message || (job.repair.changed ? "A repaired working copy is used for conversion. The original is preserved." : "Some defects could not be repaired reliably.")}</p>{job.cleaned_mesh_ready && <a href={meshApi.download(job.id, "cleaned")}>Download cleaned STL</a>} <a href={meshApi.download(job.id, "repair")}>Repair report</a></div>}
      {job?.source_intersections?.passed === false && <div role="status" className="notice amber"><strong>Surface crossings need repair</strong><p>{job.source_intersections.message}</p><a href={meshApi.download(job.id, "source_check")}>Crossing report</a></div>}


      {downloadWarning && <div role="status" className="notice amber"><strong>STEP generated with warnings</strong><p>The model did not pass every required check:</p><ul>{failedChecks.map(check => <li key={check.check}><strong>{check.label}</strong> — {check.status === "failed" ? "Failed" : "Not verified"} <code>({check.check})</code></li>)}</ul><p>This candidate has not passed full validation. You can download it anyway; inspect it in your CAD application before use.</p></div>}
      {aboveTolerance && failedChecks.every(check => ["sampled_fidelity_within_target", "original_upload_fit_within_target", "reference_boundary_distance_within_target", "baseline_source_fit_within_target"].includes(check.check)) && <div role="status" className="notice amber"><strong>Valid CAD, above tolerance</strong><p>Standard solid validity, topology and geometry integrity checks passed. The fit exceeds the requested {number(targetTolerance, 3)} mm target. Measured deviations: {number(quality?.fidelity.mesh_to_step_proxy.max_mm, 3)} mm mesh to CAD; {number(quality?.fidelity.step_surface_to_mesh.max_mm, 3)} mm CAD to mesh. Download is available with this warning; check the dimensions before use.</p></div>}
      {rejected && <div role="status" className="notice error-notice"><strong>{quality?.reconstruction?.status === "unsupported" ? "Reconstruction not supported" : "Conversion not accepted"}</strong><p>{quality?.download?.reason || job?.error || quality?.reconstruction?.message || "The requested reconstruction is unsupported. Try another recovery mode or repair a copy of the mesh."} No STEP export is offered.</p></div>}
      {job?.status === "failed" && <div role="alert" className="notice error-notice"><strong>{job?.operation === "prepare" ? "Mesh preparation stopped" : "Conversion stopped"}</strong><p>{job.error || "The geometry worker stopped before completing its checks. The source is preserved; try another recovery mode or reopen the mesh."}</p><a href={meshApi.download(job.id, "log")}>Download conversion log</a></div>}
      {job && !running && <details className="sidebar-disclosure">
        <summary>Mesh details{job.repair?.changed && <small>Includes repair</small>}</summary>
        <dl>
          {originalTriangles != null && <><dt>Original triangles</dt><dd>{number(originalTriangles, 0)}</dd></>}
          {job.repair?.changed && <><dt>Cleaned triangles</dt><dd>{number(cleanedTriangles, 0)}</dd></>}
          <dt>Elapsed time</dt><dd>{elapsedText}</dd>
        </dl>
      {job?.repair && <div className={`notice ${job.repair.status === "ready" ? "" : "amber"}`}><strong>{job.repair.status === "ready" ? (job.repair.changed ? "Mesh cleaned" : "Mesh checks passed") : "Repair needs review"}</strong><p>{job.repair.message || (job.repair.changed ? "A repaired working copy is used for conversion. The original is preserved." : "Some defects could not be repaired reliably.")}</p>{job.cleaned_mesh_ready && <a href={meshApi.download(job.id, "cleaned")}>Download cleaned STL</a>} <a href={meshApi.download(job.id, "repair")}>Repair report</a></div>}      {job?.source_preview_ready && <div className="download-actions"><a href={meshApi.download(job.id, "original")}>Download original</a></div>}
      </details>}
      {job && !running && (quality || job.status === "failed") && <details className="sidebar-disclosure">
        <summary>Conversion details{hasMeasurements && <small>{number(outputFaces, 0)} faces</small>}</summary>
      {quality && planarMode && <div className="notice"><strong>Planar CAD solid</strong><p>Coplanar mesh patches were reconstructed as CAD planes and passed the declared geometry checks. Original sketches and feature history are not recovered.</p></div>}
      {quality && facetedMode && <div className="notice"><strong>Faceted CAD solid</strong><p>Source triangles are represented by planar CAD faces. Smooth curves and original feature history have not been recovered.{quality.automatic_fallback ? " Smooth recovery did not pass; this is the separately validated fallback." : ""}</p>{quality.automatic_fallback && job && <a href={meshApi.download(job.id, "smooth_report")}>Review smooth recovery measurements</a>}</div>}
      {quality && conformingMode && <div className="notice amber"><strong>CAD recovery · preview</strong><p>Recovered analytic surfaces connect to transition patches and retained mesh facets. This is a mixed BRep; original sketches and feature history are not recovered.</p><dl><dt>Analytic source area</dt><dd>{number(quality.representation.source_recovered_area_pct ?? 0, 2)}%</dd><dt>Curved analytic source area</dt><dd>{number(quality.representation.source_recovered_curved_area_pct ?? 0, 2)}%</dd><dt>Transition source area</dt><dd>{number(quality.representation.source_transition_area_pct ?? 0, 2)}%</dd><dt>Retained facet source area</dt><dd>{number(quality.representation.source_unchanged_facet_area_pct ?? 0, 2)}%</dd></dl><small>Curved analytic area is included in total analytic area. Area percentages describe the input mesh; editability must be checked separately.</small></div>}
      {quality && intentMode && <div className="notice"><strong>Smooth reconstruction using confirmed dimensions</strong><p>Pitch {number(job?.intent?.thread_pitch_mm, 4)} mm · head diameter {number(job?.intent?.head_diameter_mm, 4)} mm · length {number(job?.intent?.overall_length_mm, 4)} mm. Remaining profile details are inferred. Mesh-distance measurements below are reported separately from these design constraints.</p></div>}
      {quality && strategyMode && <div className="notice"><strong>{quality.reconstruction?.strategy === "general_smooth" ? "General smooth reconstruction" : quality.reconstruction?.strategy === "smooth_dome" ? "Smooth dome reconstruction" : quality.reconstruction?.strategy === "radial_shell" ? "Smooth shell reconstruction" : "Mechanical feature reconstruction"}</strong><p>{quality.reconstruction?.message}</p>{quality.reconstruction?.smooth_faces != null && <small>{number(quality.reconstruction.smooth_faces, 0)} {quality.reconstruction.strategy === "radial_shell" ? "main smooth shell faces" : "smooth curved CAD faces"}{quality.reconstruction.source_triangles_replaced != null ? ` replacing ${number(quality.reconstruction.source_triangles_replaced, 0)} mesh triangles` : ""}.</small>}{quality.reconstruction?.transition_faces != null && <small>{number(quality.reconstruction.transition_faces, 0)} connecting CAD surfaces join the recovered shell to the retained details.</small>}<small>Measured surface deviation target: {number(targetTolerance, 3)} mm.</small></div>}
      {quality?.warnings?.filter((warning) => job?.policy === "mesh" || !/curve.on.surface|parameter correspondence/i.test(warning)).map((warning, index) => <p key={index} className="notice amber">{warning}</p>)}
      {quality && hasMeasurements && <div className="notice"><strong>{number(outputFaces, 0)} CAD faces</strong>{job?.step_size_bytes != null && <span> · {number(job.step_size_bytes / 1_000_000, 2)} MB STEP</span>}<p>Check surface fairness, intentional features and deviations before using the result. A closed solid alone does not establish manufacturing surface quality.</p></div>}
      {accepted && (outputFaces ?? 0) > 2000 && <details className="known-dimensions"><summary>Opening this model in Rhino</summary><p>If Rhino shows separate surfaces, enable “Join surfaces” in its STEP import options and set its face-joining limit above {number(outputFaces, 0)}. A reader's face limit can split a CAD solid during import.</p></details>}
      {quality && hasMeasurements && <section className="quality-summary">
        <h2>Measured result</h2>
        <div className="result-badges"><span className={solid ? "pass-badge" : "fail-badge"}>{solid ? "Solid validity passed" : "Closure not accepted"}</span><span className={fidelity ? "pass-badge" : "warn-badge"}>{fidelity ? `Within ${number(targetTolerance, 3)} mm of mesh` : "Above mesh-distance target"}</span></div>
        <dl>
          <dt>Faces</dt><dd>{outputFaces}</dd>
          <dt>Mesh → CAD max</dt><dd>{number(quality.fidelity.mesh_to_step_proxy.max_mm, 5)} mm</dd>
          <dt>CAD → mesh max</dt><dd>{number(quality.fidelity.step_surface_to_mesh.max_mm, 5)} mm</dd>
          {quality.representation.preserved_source_patch_union_area_pct != null && <><dt>Source patches retained</dt><dd>{number(quality.representation.preserved_source_patch_union_area_pct, 2)}%</dd></>}
          {quality.original_upload_fidelity && <><dt>Original upload → CAD max</dt><dd>{number(quality.original_upload_fidelity.mesh_to_step_proxy.max_mm, 5)} mm</dd><dt>CAD → original upload max</dt><dd>{number(quality.original_upload_fidelity.step_surface_to_mesh.max_mm, 5)} mm</dd></>}
          <dt>Free edges</dt><dd>{quality.step_quality.free_edges}</dd>
          <dt>CAD edge-to-surface consistency</dt><dd>{quality.acceptance.exact_curve_on_surface_valid === true ? "Passed" : quality.acceptance.exact_curve_on_surface_valid === false ? "Failed (diagnostic outside Strict Mesh Fidelity)" : "Not verified"}</dd>
          {surfaceChecks && <>
            <dt>Recovered regions retained</dt><dd>{surfaceChecks.recovered_regions_preserved === true ? "Passed" : "Not passed"}</dd>
            <dt>Feature core samples</dt><dd>{surfaceChecks.source_features_preserved === true ? "Passed" : "Not passed"}</dd>
            <dt>Positive sampled thickness</dt><dd>{surfaceChecks.positive_section_thickness === true ? "Passed" : "Not passed"}</dd>
            <dt>Sampled section crossings</dt><dd>{surfaceChecks.nonintersecting_sampled_sections === true ? "None found" : "Not passed"}</dd>
            <dt>Shared smooth boundaries</dt><dd>{surfaceChecks.shared_smooth_boundaries === true ? "Passed" : "Not passed"}</dd>
          </>}
          <dt>Manifold edge audit</dt><dd>{quality.acceptance.manifold_step_topology ? "Verified" : "Not passed"}</dd>
          <dt>Volume change</dt><dd>{number(quality.step_quality.volume_relative_error * 100, 3)}%</dd>
        </dl>
        <div className="surface-tags">{Object.entries(quality.step_quality.surface_type_counts).map(([type, count]) => <span key={type}>{count} {type}</span>)}</div>
        {!fidelity && <p className="notice amber">{intentMode ? "This exceeds the literal mesh-distance target. Smooth reconstruction is evaluated against the confirmed dimensions and supported feature evidence; the deviation remains reported." : "The measured deviation exceeds the requested mesh-distance target. Review the report for the location and cause of the differences."}</p>}
        {quality.surface_quality?.limitation && <p className="measure-note">{quality.surface_quality.limitation}</p>}
        <small className="measure-note">{job?.repair?.changed ? "Distances measured against the cleaned working mesh. " : ""}Sampled bidirectional distances, not a certified global bound. Display tessellation is separate from CAD geometry.</small>
      </section>}
      {job && !running && (job.step_ready || job.report_ready) && <div className="download-actions">{job.report_ready && <a href={meshApi.download(job.id, "report")}>Evaluation JSON</a>}<a href={meshApi.download(job.id, "construction")}>Construction record</a><a href={meshApi.download(job.id, "log")}>Conversion log</a></div>}

        {!job.report_ready && <div className="download-actions"><a href={meshApi.download(job.id, "log")}>Conversion log</a></div>}
      </details>}
      {face && <section className="selected-facts"><h2>{face.id} · {face.surface_type}</h2><dl><dt>Area</dt><dd>{number(face.area_mm2, 3)} mm²</dd>{face.radius_mm != null && <><dt>Radius</dt><dd>{number(face.radius_mm, 5)} mm</dd></>}</dl>{face.analytic_parameters && <details className="face-parameters"><summary>Analytic parameters</summary><pre>{JSON.stringify(face.analytic_parameters, null, 2)}</pre></details>}<small>Exact properties of the reconstructed BRep face. Original design intent remains a hypothesis.</small></section>}
      {selection?.role === "source" && <p className="notice">Selected {selection.face.faceId}: a mesh triangle, not an analytic CAD face.</p>}
      </div><footer className="sidebar-footer">Source geometry stays immutable.<br />No cloud upload · no AI provider required.<br />Uses <a href="https://github.com/gregfranco/mesh2cad" target="_blank" rel="noopener noreferrer" style={{ color: "inherit" }}>Mesh2CAD by gregfranco (MIT)</a>, with modifications.</footer>
    </aside><main className="recovery-stage"><div className="viewport-toolbar"><div className="segmented">{(["compare", "source", "candidate"] as const).map((mode) => <button key={mode} className={comparison === mode ? "active" : ""} onClick={() => setComparison(mode)}>{mode === "compare" ? "Compare" : mode === "source" ? "Original" : "Candidate"}</button>)}</div><div className="viewport-tools">{working && <label><input type="checkbox" checked={showCleaned} onChange={(e) => setShowCleaned(e.target.checked)} /> Cleaned mesh</label>}<button onClick={() => setPreset(`iso-${Date.now()}`)}>Fit view</button><button onClick={() => setPreset("front")}>Front</button><button onClick={() => setPreset("top")}>Top</button><label><input type="checkbox" checked={showEdges} onChange={(e) => setShowEdges(e.target.checked)} /> CAD edges</label><label><input type="checkbox" checked={wireframe} onChange={(e) => setWireframe(e.target.checked)} /> Mesh triangles</label><label title="CAD surface parameter curves, clipped to face boundaries"><input type="checkbox" checked={showIsocurves} disabled={!candidate?.iso_positions?.length} onChange={(e) => setShowIsocurves(e.target.checked)} /> CAD isocurves</label></div></div><div className={`mesh-views ${comparison === "compare" ? "split" : ""}`}>{comparison !== "candidate" && pane("source")}{comparison !== "source" && pane("candidate")}</div><div className="stage-footer"><span>Drag to orbit · scroll to zoom · click a face to inspect</span><span>Millimeters · local only</span></div></main></div>
  </div>;
}

