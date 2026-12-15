import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { Canvas, ThreeEvent, useThree } from "@react-three/fiber";
import { Html, OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import type { DisplayMesh, FaceAnalysis, GeometryAnalysis } from "../lib/api";
import { occPointToThree } from "../lib/coords";
import { FaceMappingError, selectionFromTriangle, type FaceSelection } from "../lib/faceSelection";

export type ViewportFrame = { key: string; min: [number, number, number]; max: [number, number, number] };

type Props = {
  frameBounds?: ViewportFrame;
  mesh: DisplayMesh | null;
  analysis: GeometryAnalysis | null;
  selectedFaceId: string | null;
  onSelectFace: (selection: FaceSelection | null) => void;
  onMappingError?: (message: string) => void;
  viewMode: "perspective" | "orthographic";
  cameraPreset: string | null;
  showFaceIdDiagnostics: boolean;
  wireframe?: boolean;
  showHelpers?: boolean;
  showEdges?: boolean;
  showIsocurves?: boolean;
};

function CadMesh({
  mesh,
  selectedFaceId,
  onSelectFace,
  onMappingError,
  wireframe,
}: {
  mesh: DisplayMesh;
  wireframe?: boolean;
  selectedFaceId: string | null;
  onSelectFace: (selection: FaceSelection | null) => void;
  onMappingError?: (message: string) => void;
}) {
  const geom = useMemo(() => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(mesh.positions, 3));
    g.setAttribute("normal", new THREE.Float32BufferAttribute(mesh.normals, 3));
    g.setIndex(mesh.indices);
    g.computeBoundingSphere();
    return g;
  }, [mesh]);

  useEffect(() => () => geom.dispose(), [geom]);

  const onClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    const faceIndex = e.faceIndex;
    if (faceIndex == null) return;
    try {
      // faceIndex from Three.js raycast = triangle index in this BufferGeometry.
      // Canonical identity comes from triangle_face_ids, never from Three UUIDs.
      const selection = selectionFromTriangle(mesh, faceIndex);
      onSelectFace(selection);
    } catch (err) {
      const msg = err instanceof FaceMappingError ? err.message : String(err);
      onMappingError?.(msg);
      onSelectFace(null);
    }
  };

  const colored = useMemo(() => {
    const g = geom.clone();
    const index = g.getIndex();
    const pos = g.getAttribute("position");
    const colors = new Float32Array(pos.count * 3);
    const selected = selectedFaceId;
    const baseColor = new THREE.Color(mesh.authoritative_representation === "brep" ? "#439cb0" : "#a1b4c4");
    const faceIdAttr = mesh.triangle_face_ids;
    const triCount = index ? index.count / 3 : 0;
    for (let t = 0; t < triCount; t++) {
      const fid = faceIdAttr[t];
      const highlight = selected && fid === selected;
      const r = highlight ? 0.95 : baseColor.r;
      const gre = highlight ? 0.55 : baseColor.g;
      const b = highlight ? 0.2 : baseColor.b;
      for (let k = 0; k < 3; k++) {
        const vi = index!.getX(t * 3 + k);
        colors[vi * 3] = r;
        colors[vi * 3 + 1] = gre;
        colors[vi * 3 + 2] = b;
      }
    }
    g.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    return g;
  }, [geom, mesh.triangle_face_ids, mesh.authoritative_representation, selectedFaceId]);

  useEffect(() => () => colored.dispose(), [colored]);

  return (
    <mesh geometry={colored} onClick={onClick} onPointerMissed={() => onSelectFace(null)}>
      <meshStandardMaterial polygonOffset polygonOffsetFactor={1} polygonOffsetUnits={1} wireframe={wireframe} vertexColors metalness={0.15} roughness={0.45} side={THREE.DoubleSide} />
    </mesh>
  );
}

function EdgeCurves({ mesh }: { mesh: DisplayMesh }) {
  const geometry = useMemo(() => {
    if (mesh.edge_source === "brep_curves" && mesh.edge_positions?.length) {
      const lines = new THREE.BufferGeometry();
      lines.setAttribute("position", new THREE.Float32BufferAttribute(mesh.edge_positions, 3));
      return lines;
    }
    // The source has only triangle edges. A candidate never falls back to
    // triangulation wireframe and presents it as recovered CAD curves.
    if (mesh.authoritative_representation !== "mesh") return null;
    const source = new THREE.BufferGeometry();
    source.setAttribute("position", new THREE.Float32BufferAttribute(mesh.positions, 3));
    source.setIndex(mesh.indices);
    const lines = new THREE.WireframeGeometry(source);
    source.dispose();
    return lines;
  }, [mesh]);
  useEffect(() => () => geometry?.dispose(), [geometry]);
  if (!geometry) return null;
  return <lineSegments geometry={geometry} renderOrder={1}>
    <lineBasicMaterial color={mesh.authoritative_representation === "mesh" ? "#172a40" : "#76b6ed"} depthTest depthWrite={false} transparent opacity={mesh.authoritative_representation === "mesh" ? 0.27 : 0.72} />
  </lineSegments>;
}

function SurfaceIsocurves({ mesh }: { mesh: DisplayMesh }) {
  const geometry = useMemo(() => {
    if (mesh.authoritative_representation !== "brep" || mesh.iso_source !== "brep_surface_isocurves" || !mesh.iso_positions?.length) return null;
    const lines = new THREE.BufferGeometry();
    lines.setAttribute("position", new THREE.Float32BufferAttribute(mesh.iso_positions, 3));
    return lines;
  }, [mesh]);
  useEffect(() => () => geometry?.dispose(), [geometry]);
  return geometry ? <lineSegments geometry={geometry} renderOrder={2}><lineBasicMaterial color="#65c6d4" depthTest depthWrite={false} transparent opacity={0.8} /></lineSegments> : null;
}

function FaceIdLabels({
  analysis,
  selectedFaceId,
}: {
  analysis: GeometryAnalysis;
  selectedFaceId: string | null;
}) {
  const faces = Object.values(analysis.faces);
  return (
    <>
      {faces.map((face: FaceAnalysis) => {
        const [x, y, z] = occPointToThree(
          face.centroid_mm[0],
          face.centroid_mm[1],
          face.centroid_mm[2]
        );
        const selected = face.id === selectedFaceId;
        return (
          <Html key={face.id} position={[x, y, z]} center style={{ pointerEvents: "none" }}>
            <div className={selected ? "face-label selected" : "face-label"}>{face.id}</div>
          </Html>
        );
      })}
    </>
  );
}

function CameraRig({
  preset,
  mesh,
  frameBounds,
}: {
  frameBounds?: ViewportFrame;
  preset: string | null;
  mesh: DisplayMesh | null;
}) {
  const camera = useThree((state) => state.camera);
  const size = useThree((state) => state.size);
  const controls = useThree((state) => state.controls) as unknown as {
    target: THREE.Vector3;
    update: () => void;
  } | null;
  const applied = useRef<{ key: string; camera: THREE.Camera; controls: unknown } | null>(null);

  useLayoutEffect(() => {
    if (!mesh || !preset) return;
    const key = `${preset}:${mesh.artifact_id}:${frameBounds?.key ?? "self"}:${size.width}:${size.height}`;
    const previous = applied.current;
    // Camera/controls can be installed after the mesh. An artifact-only cache
    // skipped fitting the replacement camera and left off-origin models blank.
    if (previous?.key === key && previous.camera === camera && previous.controls === controls) return;
    const box = frameBounds ? new THREE.Box3(new THREE.Vector3(...frameBounds.min), new THREE.Vector3(...frameBounds.max)) : new THREE.Box3().setFromArray(mesh.positions);
    const center = box.getCenter(new THREE.Vector3());
    const extent = box.getSize(new THREE.Vector3());
    const span = Math.max(extent.x, extent.y, extent.z) || 25;
    const aspect = Math.max(size.width, 1) / Math.max(size.height, 1);
    const directions: Record<string, THREE.Vector3> = {
      iso: new THREE.Vector3(1, .72, 1), front: new THREE.Vector3(0, 0, 1),
      rear: new THREE.Vector3(0, 0, -1), left: new THREE.Vector3(-1, 0, 0),
      right: new THREE.Vector3(1, 0, 0), top: new THREE.Vector3(0, 1, 0),
      bottom: new THREE.Vector3(0, -1, 0),
    };
    const towardCamera = (directions[preset] ?? directions.iso).normalize();
    const across = new THREE.Vector3().crossVectors(camera.up, towardCamera);
    if (across.lengthSq() < 1e-10) across.set(1, 0, 0);
    across.normalize();
    const up = new THREE.Vector3().crossVectors(towardCamera, across);
    const tangent = Math.tan(THREE.MathUtils.degToRad(45 / 2));
    let dist = 0;
    let orthoHalfHeight = 0;
    const offset = new THREE.Vector3();
    const include = (x: number, y: number, z: number) => {
      offset.set(x, y, z).sub(center);
      const half = Math.max(Math.abs(offset.dot(across)) / aspect, Math.abs(offset.dot(up)));
      orthoHalfHeight = Math.max(orthoHalfHeight, half);
      dist = Math.max(dist, offset.dot(towardCamera) + half * 1.14 / tangent);
    };
    if (frameBounds) {
      for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y])
        for (const z of [box.min.z, box.max.z]) include(x, y, z);
    } else {
      for (let i = 0; i < mesh.positions.length; i += 3)
        include(mesh.positions[i], mesh.positions[i + 1], mesh.positions[i + 2]);
    }
    dist = Math.max(dist, span / 10);
    camera.position.copy(center).addScaledVector(towardCamera, dist);
    camera.near = Math.max(.001, span / 10000);
    camera.far = Math.max(10000, dist * 100);
    if (camera instanceof THREE.PerspectiveCamera) camera.fov = 45;
    if (camera instanceof THREE.OrthographicCamera) camera.zoom = size.height / (2 * Math.max(orthoHalfHeight, .001) * 1.14);
    camera.lookAt(center);
    camera.updateProjectionMatrix();
    if (controls) { controls.target.copy(center); controls.update(); }
    applied.current = { key, camera, controls };
  }, [preset, mesh, frameBounds, camera, controls, size.width, size.height]);
  // Canvas owns one stable camera. No nested makeDefault camera swaps or
  // declarative position props can reset it during a sibling preview update.
  return null;
}

export function Viewport(props: Props) {
  return (
    <div className="viewport">
      <Canvas
        key={props.viewMode}
        orthographic={props.viewMode === "orthographic"}
        gl={{ antialias: true }}
        onPointerMissed={() => props.onSelectFace(null)}
        style={{ background: "#172331" }}
      >
        <hemisphereLight args={["#e3f7ff", "#8196ac", 1.0]} />
        <directionalLight position={[50, 80, 40]} intensity={1.1} />
        <directionalLight position={[-40, 20, -30]} intensity={0.35} />
        <CameraRig preset={props.cameraPreset} mesh={props.mesh} frameBounds={props.frameBounds} />
        <OrbitControls makeDefault enableDamping dampingFactor={0.08} />
        {props.mesh && !(props.wireframe && props.mesh.authoritative_representation === "brep") ? (
          <CadMesh
            mesh={props.mesh}
            wireframe={props.wireframe}
            selectedFaceId={props.selectedFaceId}
            onSelectFace={props.onSelectFace}
            onMappingError={props.onMappingError}
          />
        ) : null}
        {(props.showEdges || props.wireframe) && props.mesh && <EdgeCurves mesh={props.mesh} />}
        {props.showIsocurves && props.mesh && <SurfaceIsocurves mesh={props.mesh} />}
        {props.showFaceIdDiagnostics && props.analysis ? (
          <FaceIdLabels analysis={props.analysis} selectedFaceId={props.selectedFaceId} />
        ) : null}
        {props.showHelpers !== false && <><gridHelper args={[200, 20, "#2a3340", "#1a222c"]} /><axesHelper args={[40]} /></>}
      </Canvas>
    </div>
  );
}
