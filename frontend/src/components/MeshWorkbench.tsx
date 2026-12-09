import { useCallback, useEffect, useRef, useState } from "react";
import { Viewport } from "./Viewport";
import { meshApi, type MeshJob, type ReconstructionIntent, type RecoveryStrategy, type RecoveryPolicy } from "../lib/meshApi";
import type { DisplayMesh, GeometryAnalysis } from "../lib/api";
import type { FaceSelection } from "../lib/faceSelection";

const stageNames = ["Inspect mesh", "Fit surfaces", "Build BRep", "Measure fidelity", "Check topology", "Prepare preview"];
const stageIndex: Record<string, number> = { inspect_intersections: 0, inspect: 0, reconstruct_shell_fit: 1, reconstruct_shell_sew: 2, reconstruct_joint: 2, validate_reference: 3, fit: 1, segment_init: 1, segment_axes: 1, segment_pass1: 1, segment_pass2: 1, segment_cleanup: 1, build: 2, build_boundaries: 2, build_edges: 2, build_faces: 2, build_sew: 2, write_step: 2, faceted_build: 2, mesh_model: 1, validate: 3, topology: 4, preview: 5, complete: 6 };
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
  const [selection, setSelection] = useState<{ role: string; face: FaceSelection } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const previewKeys = useRef(new Set<string>());
  const mutation = useRef(0);
  const uploading = useRef(false);
  const activeJob = useRef<string | null>(null);
  const running = job?.status === "preparing" || job?.status === "running";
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
  const selectedTriangleLimit = policy === "faceted" ? facetedTriangleLimit : cadTriangleLimit;
  const tooDense = (cleanedTriangles ?? originalTriangles ?? 0) > selectedTriangleLimit;
  const adopt = useCallback((next: MeshJob) => {
    if (activeJob.current !== next.id) {
      setPolicy(next.policy || "analytic");
      setStrategy(next.strategy || "auto");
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
      previewKeys.current.add(job.id + "source"); meshApi.display(job.id, "source").then((display) => { if (activeJob.current === job.id) setSource(display); }).catch((e) => { previewKeys.current.delete(job.id + "source"); if (activeJob.current === job.id) setError(String(e)); });
    }
    if (job.working_preview_ready && !previewKeys.current.has(job.id + "working")) {
      previewKeys.current.add(job.id + "working"); meshApi.display(job.id, "working").then((display) => { if (activeJob.current === job.id) setWorking(display); }).catch((e) => { previewKeys.current.delete(job.id + "working"); if (activeJob.current === job.id) setError(String(e)); });
    }
    if (job.candidate_preview_ready && !previewKeys.current.has(job.id + "candidate")) {
      previewKeys.current.add(job.id + "candidate"); Promise.all([meshApi.display(job.id, "candidate"), meshApi.analysis(job.id)]).then(([display, facts]) => { if (activeJob.current === job.id) { setCandidate(display); setAnalysis(facts); } }).catch((e) => { previewKeys.current.delete(job.id + "candidate"); if (activeJob.current === job.id) setError(String(e)); });
    }
  }, [job]);
  const open = async (file?: File) => {
    if (uploading.current) return;
    if (file && !/\.(stl|obj|3mf)$/i.test(file.name)) { setError("Choose an STL, OBJ or 3MF file."); return; }
    uploading.current = true; mutation.current++; clearWorkspace(); setSending(true);
    try { const next = file ? await meshApi.upload(file) : await meshApi.sample(); adopt(next); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { uploading.current = false; setSending(false); }
  };
  const convert = async () => {
    if (!job || busy) return;
    uploading.current = true; mutation.current++; setSending(true); setError(null);
    try {
      let intent: ReconstructionIntent | undefined;
      if (policy === "analytic" && [threadPitch, headDiameter, overallLength].some((value) => value.trim() !== "")) {
        const values = [threadPitch, headDiameter, overallLength].map(Number);
        if (!values.every((value) => Number.isFinite(value) && value > 0)) throw new Error("Enter all three known dimensions as positive millimetre values, or leave all three blank.");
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
  const fidelity = quality?.acceptance.sampled_fidelity_within_target;
  const accepted = job?.status === "complete" && quality?.acceptance.accepted === true;
  const downloadReady = Boolean(job?.step_download_ready);
  const aboveTolerance = downloadReady && quality?.download?.above_tolerance === true;
  const planarMode = quality?.criteria_policy === "planar_source_fidelity";
  const facetedMode = quality?.criteria_policy === "faceted_source_fidelity";
  const conformingMode = quality?.representation.classification === "mixed_analytic_and_source_conforming_patches";
  const intentMode = quality?.criteria_policy === "smooth_user_intent";
  const strategyMode = quality?.criteria_policy === "smooth_reconstruction" || quality?.criteria_policy === "smooth_primitives" || quality?.criteria_policy === "general_smooth";
  const targetTolerance = strategyMode ? quality?.reconstruction?.max_deviation_mm ?? job?.strategy_options?.max_deviation_mm ?? .1 : job?.tolerance_mm;
  const rejected = !running && Boolean(quality) && !downloadReady;
  const hasMeasurements = Boolean(quality?.step_quality && quality?.fidelity);
  const outputFaces = quality?.step_quality?.surface_type_counts ? Object.values(quality.step_quality.surface_type_counts).reduce((a, b) => a + b, 0) : 0;
  const face = selection?.role === "candidate" && analysis ? analysis.faces[selection.face.faceId] : null;
  const index = job?.status === "running" ? (stageIndex[job.progress?.stage || "inspect"] ?? 0) : job?.status === "complete" || job?.status === "rejected" ? 6 : -1;
  const pane = (role: "source" | "candidate") => <div className="recovery-view" key={role}>
    <div className="view-heading"><strong>{role === "source" ? (showCleaned && working ? "Cleaned mesh" : "Original mesh") : "BRep candidate"}</strong><span>{role === "source" ? (showCleaned && working ? "Repaired working copy" : "Original geometry") : candidate ? (planarMode ? "Planar CAD · reconstructed planes" : facetedMode ? "Faceted STEP · planar source faces" : conformingMode ? "Mixed CAD · analytic surfaces and retained patches" : job?.policy === "analytic" ? "Smooth analytic · BRep curves" : "Strict fidelity · BRep curves") : "Waiting for conversion"}</span></div>
    <Viewport key={`${role}:${source?.artifact_id ?? "empty"}:${candidate?.artifact_id ?? "pending"}`} mesh={role === "source" ? (showCleaned && working ? working : source) : candidate} analysis={role === "candidate" ? analysis : null} selectedFaceId={selection?.role === role ? selection.face.faceId : null} onSelectFace={(picked) => setSelection(picked ? { role, face: picked } : null)} viewMode="perspective" cameraPreset={preset} showFaceIdDiagnostics={false} wireframe={wireframe} showHelpers={false} showEdges={showEdges} />
    {!(role === "source" ? source : candidate) && <div className="view-empty"><div className="empty-symbol">◇</div><strong>{role === "source" ? "Start with an engineered mesh" : "Recover editable CAD surfaces"}</strong><p>{role === "source" ? "Open STL, OBJ or 3MF, or try the bolt sample." : "Select a mode, then convert. The original stays intact."}</p></div>}
  </div>;
  if (quitting) return <div className="desktop-stopped"><img className="meshmelt-logo stopped-logo" src="/assets/brand/meshmelt-logo-reversed.svg" alt="Meshmelt" /><h1>Meshmelt stopped</h1><p>Your models and jobs remain saved locally. You can close this tab.</p><p>Run Meshmelt.exe to open the workbench again.</p></div>;
  return <div className="mesh-workbench">
    <header className="recovery-header"><div><img className="meshmelt-logo" src="/assets/brand/meshmelt-logo-reversed.svg" alt="Meshmelt" /><span className="header-divider" /><span>Mesh to CAD</span></div><div className="header-actions"><span className="local-badge"><i /> Local processing</span>{standalone ? <button className="quit-app" disabled={quitting} onClick={async () => { if (busy && !window.confirm("A job is running. Quit and interrupt it? Your source stays saved.")) return; try { await fetch("/api/desktop/quit", { method: "POST", headers: { "X-Mesh-To-Cad-Session": (window as Window & { meshToCadSession?: string }).meshToCadSession || "" } }); setQuitting(true); } catch { setError("Could not stop the app. Close Meshmelt.exe from Task Manager if needed."); } }}>Quit app</button> : null}</div></header>
    <div className="recovery-body"><aside className="recovery-sidebar">
      <div className="intro"><span className="eyebrow">MESH → CAD</span><h1>From triangles<br />to useful geometry.</h1><p>Recover analytic surfaces, construct a BRep, and measure what changed.</p></div>
      <div className={`mesh-drop ${dragging ? "dragging" : ""}`} onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={(e) => { e.preventDefault(); setDragging(false); const file = e.dataTransfer.files[0]; if (file) void open(file); }}>
        <input ref={input} type="file" accept=".stl,.obj,.3mf" aria-label="Choose STL, OBJ or 3MF mesh" hidden onChange={(e) => { const file = e.target.files?.[0]; if (file) void open(file); e.target.value = ""; }} />
        <button disabled={sending || available === false} onClick={() => input.current?.click()}><span>＋</span> Open mesh</button><small>STL / OBJ / 3MF - up to 50 MB</small>
      </div>
      <button className="sample-button" disabled={sending || available === false} onClick={() => void open()}>Try bolt sample</button>
      {job && <div className="source-file"><span>◧</span><div><strong title={job.name}>{job.name}</strong><small>Original: {number(originalTriangles, 0)} triangles</small>{job.repair?.status === "ready" && <small>Cleaned: {number(cleanedTriangles, 0)} triangles</small>}<small>Elapsed: {elapsedText}</small></div></div>}
      <section className="mode-section"><h2>Recovery mode</h2><button className={`mode-card ${policy === "analytic" ? "chosen" : ""}`} disabled={busy} onClick={() => setPolicy("analytic")}><span className="radio-dot" /><div><strong>Smooth analytic</strong><small>Try supported smooth surfaces and mechanical features. Auto can fall back to a validated faceted solid.</small></div></button><button className={`mode-card ${policy === "mesh" ? "chosen" : ""}`} disabled={busy} onClick={() => setPolicy("mesh")}><span className="radio-dot" /><div><strong>Strict mesh fidelity <em>0.01 mm</em></strong><small>Keep planar source patches where needed to stay close to the original mesh.</small></div></button><button className={`mode-card ${policy === "faceted" ? "chosen" : ""}`} disabled={busy} onClick={() => setPolicy("faceted")}><span className="radio-dot" /><div><strong>Faceted STEP</strong><small>Preserve the mesh as planar CAD faces. For closed meshes up to {number(facetedTriangleLimit, 0)} triangles; curved features remain faceted.</small></div></button></section>
      {policy === "analytic" && <div className="recovery-method"><label htmlFor="recovery-method">Recovery method</label><select id="recovery-method" disabled={busy} value={strategy} onChange={(event) => { setStrategy(event.target.value as RecoveryStrategy); if (event.target.value === "smooth_dome") setMaxDeviation("0.4"); }}><option value="auto">Auto — check supported methods</option><option value="general_smooth">General smooth surfaces</option><option value="smooth_primitives">Smooth mechanical primitives</option><option value="smooth_dome">Smooth dome reconstruction</option><option value="radial_shell">Smooth shell reconstruction</option><option value="mechanical_joint">Threaded socket joint reconstruction</option><option value="generic">Legacy analytic fitting</option></select><small>Auto tries supported analytic recovery, then general curved-patch fitting. General smooth surfaces handles geometry without a named part preset; trim boundaries and overhangs can still fail. General smooth inputs are currently limited to 30,000 triangles.</small>{strategy === "smooth_primitives" && <div className="known-dimensions"><label>Bore diameter (mm)<input aria-label="Bore diameter (mm)" type="number" min="0.001" disabled={busy} value={boreDiameter} onChange={(event) => setBoreDiameter(event.target.value)} placeholder="Recover source dimensions" /></label><label>Torus major radius (mm)<input aria-label="Torus major radius (mm)" type="number" min="0.001" disabled={busy} value={ringGap} onChange={(event) => setRingGap(event.target.value)} placeholder="Recover source radius" /></label><small>Bounded Z-axis shafts, full tori, rectangular drilled plates and round boss mounts. Leave dimensions blank to recover the source. Feature changes are measured against the original mesh and may exceed its fit target.</small></div>}{strategy === "smooth_dome" && <div className="known-dimensions"><label>Dome height (mm)<input aria-label="Dome height (mm)" type="number" min="0.001" max="1000" step="0.5" disabled={busy} value={domeHeight} onChange={(event) => setDomeHeight(event.target.value)} placeholder="Recover source height" /></label><small>Closed annular-grid domes only. Leave blank to fit the source. Set height to regenerate the smooth cap while keeping its footprint and skirt; cap rise must stay within 0.5-2 times the source. Changed designs are checked against the height-adjusted source.</small></div>}{strategy !== "generic" && <details className="known-dimensions"><summary>Reconstruction accuracy</summary><label>Surface deviation target (mm)<input aria-label="Surface deviation target (mm)" type="number" min="0.001" max="1" step="0.01" disabled={busy} value={maxDeviation} onChange={(event) => setMaxDeviation(event.target.value)} /></label><small>Declared target for the supported reconstruction methods. Measured deviations remain in the result. Legacy analytic fitting and Strict fidelity keep their separate 0.01 mm target.</small></details>}</div>}
      <details className="known-dimensions"><summary>Known dimensions for a threaded part</summary><p>Optional. Enter confirmed dimensions to reconstruct smooth features. Mesh deviations are reported separately; this does not promise a 0.01 mm match to flat STL facets.</p><fieldset disabled={busy || policy !== "analytic"}><label>Thread pitch (mm)<input type="number" min="0" step="any" value={threadPitch} onChange={(event) => setThreadPitch(event.target.value)} /></label><label>Head diameter (mm)<input type="number" min="0" step="any" value={headDiameter} onChange={(event) => setHeadDiameter(event.target.value)} /></label><label>Overall length (mm)<input type="number" min="0" step="any" value={overallLength} onChange={(event) => setOverallLength(event.target.value)} /></label></fieldset><small>Use Smooth analytic and provide all three values, or leave all blank. No standard thread profile is assumed.</small></details>
      <button className="convert-button" disabled={!job || tooDense || busy || available === false || job.source_intersections?.passed === false || !job.source_preview_ready || (job.repair != null && job.repair.status !== "ready")} onClick={() => void convert()}>{job?.status === "running" ? "Recovering geometry…" : "Convert to STEP"}</button>
      {available === false && <p className="notice bad">Converter unavailable. Run setup-mesh-browser.ps1 and start the local app.</p>}
      {error && <div role="alert" className="notice error-notice">{error}</div>}
      {tooDense && <div className="notice amber"><strong>Mesh imported</strong><p>This mesh has {number(cleanedTriangles ?? originalTriangles, 0)} triangles. This recovery mode supports up to {number(selectedTriangleLimit, 0)} triangles. You can inspect and download this mesh; reduce a copy before converting to STEP.</p></div>}
      {job?.repair && <div className={`notice ${job.repair.status === "ready" ? "" : "amber"}`}><strong>{job.repair.status === "ready" ? (job.repair.changed ? "Mesh cleaned" : "Mesh checks passed") : "Repair needs review"}</strong><p>{job.repair.message || (job.repair.changed ? "A repaired working copy is used for conversion. The original is preserved." : "Some defects could not be repaired reliably.")}</p>{job.cleaned_mesh_ready && <a href={meshApi.download(job.id, "cleaned")}>Download cleaned STL</a>} <a href={meshApi.download(job.id, "repair")}>Repair report</a></div>}
      {job?.source_intersections?.passed === false && <div role="status" className="notice amber"><strong>Surface crossings need repair</strong><p>{job.source_intersections.message}</p><a href={meshApi.download(job.id, "source_check")}>Crossing report</a></div>}
      {job?.source_preview_ready && <div className="download-actions"><a href={meshApi.download(job.id, "original")}>Download original</a></div>}
      {running && <div className="job-progress" aria-live="polite"><span className="progress-spinner" /><strong>{job?.progress?.message || "Preparing the local job…"}</strong>{job?.status === "running" && <ol>{stageNames.map((name, i) => <li key={name} className={i < index ? "done" : i === index ? "current" : ""}>{i < index ? "✓" : "○"} {name}</li>)}</ol>}</div>}
      {aboveTolerance && <div role="status" className="notice amber"><strong>Valid CAD, above tolerance</strong><p>Solid, exact STEP and topology checks passed. The fit exceeds the requested {number(targetTolerance, 3)} mm target. Measured deviations: {number(quality?.fidelity.mesh_to_step_proxy.max_mm, 3)} mm mesh to CAD; {number(quality?.fidelity.step_surface_to_mesh.max_mm, 3)} mm CAD to mesh. Download is available with this warning; check the dimensions before use.</p></div>}
      {rejected && <div role="status" className="notice error-notice"><strong>{quality?.reconstruction?.status === "unsupported" ? "Reconstruction not supported" : "Conversion not accepted"}</strong><p>{quality?.reconstruction?.message || (intentMode ? "The reconstruction did not satisfy all confirmed-dimension and geometry checks." : fidelity === false ? `The reconstruction exceeds the ${number(targetTolerance, 3)} mm mesh-distance target.` : "The reconstruction did not pass every required check.")} No STEP export is offered.</p></div>}
      {quality && planarMode && <div className="notice"><strong>Planar CAD solid</strong><p>Coplanar mesh patches were reconstructed as CAD planes and passed the declared geometry checks. Original sketches and feature history are not recovered.</p></div>}
      {quality && facetedMode && <div className="notice"><strong>Faceted CAD solid</strong><p>Source triangles are represented by planar CAD faces. Smooth curves and original feature history have not been recovered.{quality.automatic_fallback ? " Smooth recovery did not pass; this is the separately validated fallback." : ""}</p>{quality.automatic_fallback && job && <a href={meshApi.download(job.id, "smooth_report")}>Review smooth recovery measurements</a>}</div>}
      {quality && conformingMode && <div className="notice amber"><strong>CAD recovery · preview</strong><p>Recovered analytic surfaces connect to transition patches and retained mesh facets. This is a mixed BRep; original sketches and feature history are not recovered.</p><dl><dt>Analytic source area</dt><dd>{number(quality.representation.source_recovered_area_pct ?? 0, 2)}%</dd><dt>Curved analytic source area</dt><dd>{number(quality.representation.source_recovered_curved_area_pct ?? 0, 2)}%</dd><dt>Transition source area</dt><dd>{number(quality.representation.source_transition_area_pct ?? 0, 2)}%</dd><dt>Retained facet source area</dt><dd>{number(quality.representation.source_unchanged_facet_area_pct ?? 0, 2)}%</dd></dl><small>Curved analytic area is included in total analytic area. Area percentages describe the input mesh; editability must be checked separately.</small></div>}
      {quality && intentMode && <div className="notice"><strong>Smooth reconstruction using confirmed dimensions</strong><p>Pitch {number(job?.intent?.thread_pitch_mm, 4)} mm · head diameter {number(job?.intent?.head_diameter_mm, 4)} mm · length {number(job?.intent?.overall_length_mm, 4)} mm. Remaining profile details are inferred. Mesh-distance measurements below are reported separately from these design constraints.</p></div>}
      {quality && strategyMode && <div className="notice"><strong>{quality.reconstruction?.strategy === "general_smooth" ? "General smooth reconstruction" : quality.reconstruction?.strategy === "smooth_dome" ? "Smooth dome reconstruction" : quality.reconstruction?.strategy === "radial_shell" ? "Smooth shell reconstruction" : "Mechanical feature reconstruction"}</strong><p>{quality.reconstruction?.message}</p>{quality.reconstruction?.smooth_faces != null && <small>{number(quality.reconstruction.smooth_faces, 0)} {quality.reconstruction.strategy === "radial_shell" ? "main smooth shell faces" : "smooth curved CAD faces"}{quality.reconstruction.source_triangles_replaced != null ? ` replacing ${number(quality.reconstruction.source_triangles_replaced, 0)} mesh triangles` : ""}.</small>}{quality.reconstruction?.transition_faces != null && <small>{number(quality.reconstruction.transition_faces, 0)} connecting CAD surfaces join the recovered shell to the retained details.</small>}<small>Measured surface deviation target: {number(targetTolerance, 3)} mm.</small></div>}
      {quality?.warnings?.map((warning, index) => <p key={index} className="notice amber">{warning}</p>)}
      {quality && hasMeasurements && <div className="notice"><strong>{number(outputFaces, 0)} CAD faces</strong>{job?.step_size_bytes != null && <span> · {number(job.step_size_bytes / 1_000_000, 2)} MB STEP</span>}<p>Check face count, surface types and deviations before using an accepted result.</p></div>}
      {accepted && outputFaces > 2000 && <details className="known-dimensions"><summary>Opening this model in Rhino</summary><p>If Rhino shows separate surfaces, enable “Join surfaces” in its STEP import options and set its face-joining limit above {number(outputFaces, 0)}. A reader's face limit can split a CAD solid during import.</p></details>}
      {quality && hasMeasurements && <section className="quality-summary">
        <h2>Measured result</h2>
        <div className="result-badges"><span className={solid ? "pass-badge" : "fail-badge"}>{solid ? "Solid validity passed" : "Closure not accepted"}</span><span className={fidelity ? "pass-badge" : "warn-badge"}>{fidelity ? `Within ${number(targetTolerance, 3)} mm of mesh` : "Above mesh-distance target"}</span></div>
        <dl>
          <dt>Faces</dt><dd>{outputFaces}</dd>
          <dt>Mesh → CAD max</dt><dd>{number(quality.fidelity.mesh_to_step_proxy.max_mm, 5)} mm</dd>
          <dt>CAD → mesh max</dt><dd>{number(quality.fidelity.step_surface_to_mesh.max_mm, 5)} mm</dd>
          {quality.representation.preserved_source_patch_union_area_pct != null && <><dt>Source patches retained</dt><dd>{number(quality.representation.preserved_source_patch_union_area_pct, 2)}%</dd></>}
          <dt>Free edges</dt><dd>{quality.step_quality.free_edges}</dd>
          <dt>Manifold edge audit</dt><dd>{quality.acceptance.manifold_step_topology ? "Verified" : "Not passed"}</dd>
          <dt>Volume change</dt><dd>{number(quality.step_quality.volume_relative_error * 100, 3)}%</dd>
        </dl>
        <div className="surface-tags">{Object.entries(quality.step_quality.surface_type_counts).map(([type, count]) => <span key={type}>{count} {type}</span>)}</div>
        {!fidelity && <p className="notice amber">{intentMode ? "This exceeds the literal mesh-distance target. Smooth reconstruction is evaluated against the confirmed dimensions and supported feature evidence; the deviation remains reported." : "The measured deviation exceeds the requested mesh-distance target. Review the report for the location and cause of the differences."}</p>}
        <small className="measure-note">{job?.repair?.changed ? "Distances measured against the cleaned working mesh. " : ""}Sampled bidirectional distances, not a certified global bound. Display tessellation is separate from CAD geometry.</small>
      </section>}
      {job && !running && (job.step_ready || job.report_ready) && <div className="download-actions">{downloadReady && job.step_ready && <a className="download-step" href={meshApi.download(job.id, "step")}>{aboveTolerance ? "Download STEP (above tolerance)" : facetedMode ? "Download faceted STEP" : "Download validated STEP"}</a>}{job.report_ready && <a href={meshApi.download(job.id, "report")}>Evaluation JSON</a>}<a href={meshApi.download(job.id, "construction")}>Construction record</a><a href={meshApi.download(job.id, "log")}>Conversion log</a></div>}
      {job?.status === "failed" && <div role="alert" className="notice error-notice"><strong>Processing stopped</strong><p>{quality ? "A measurement record exists, but this job did not finish. Treat any download as a candidate." : "The source is preserved. No candidate is accepted."}</p><details><summary>Details</summary><pre>{job.error}</pre><a href={meshApi.download(job.id, "log")}>Download local log</a></details></div>}
      {face && <section className="selected-facts"><h2>{face.id} · {face.surface_type}</h2><dl><dt>Area</dt><dd>{number(face.area_mm2, 3)} mm²</dd>{face.radius_mm != null && <><dt>Radius</dt><dd>{number(face.radius_mm, 5)} mm</dd></>}</dl>{face.analytic_parameters && <details className="face-parameters"><summary>Analytic parameters</summary><pre>{JSON.stringify(face.analytic_parameters, null, 2)}</pre></details>}<small>Exact properties of the reconstructed BRep face. Original design intent remains a hypothesis.</small></section>}
      {selection?.role === "source" && <p className="notice">Selected {selection.face.faceId}: a mesh triangle, not an analytic CAD face.</p>}
      <footer className="sidebar-footer">Source geometry stays immutable.<br />No cloud upload · no AI provider required.<br />Uses <a href="https://github.com/gregfranco/mesh2cad" target="_blank" rel="noopener noreferrer" style={{ color: "inherit" }}>Mesh2CAD by gregfranco (MIT)</a>, with modifications.</footer>
    </aside><main className="recovery-stage"><div className="viewport-toolbar"><div className="segmented">{(["compare", "source", "candidate"] as const).map((mode) => <button key={mode} className={comparison === mode ? "active" : ""} onClick={() => setComparison(mode)}>{mode === "compare" ? "Compare" : mode === "source" ? "Original" : "Candidate"}</button>)}</div><div className="viewport-tools">{working && <label><input type="checkbox" checked={showCleaned} onChange={(e) => setShowCleaned(e.target.checked)} /> Cleaned mesh</label>}<button onClick={() => setPreset(`iso-${Date.now()}`)}>Fit view</button><button onClick={() => setPreset("front")}>Front</button><button onClick={() => setPreset("top")}>Top</button><label><input type="checkbox" checked={showEdges} onChange={(e) => setShowEdges(e.target.checked)} /> Edges</label><label><input type="checkbox" checked={wireframe} onChange={(e) => setWireframe(e.target.checked)} /> Wireframe</label></div></div><div className={`mesh-views ${comparison === "compare" ? "split" : ""}`}>{comparison !== "candidate" && pane("source")}{comparison !== "source" && pane("candidate")}</div><div className="stage-footer"><span>Drag to orbit · scroll to zoom · click a face to inspect</span><span>Millimetres · local only</span></div></main></div>
  </div>;
}
