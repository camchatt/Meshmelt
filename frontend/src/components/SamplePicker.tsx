import { useEffect, useRef, useState } from "react";

const assets = "/assets/samples";
const localAssets = "/assets/local-samples";

export type SampleMesh = {
  name: string;
  file: string;
  description: string;
  image: string;
  faceCount: number;
  kind: "bolt" | "mesh";
  local?: boolean;
  reference?: string;
  stepFaceCount?: number;
};

const samples: SampleMesh[] = [
  { name: "Twisted flower vase", file: "Twisted-Flower-Vase.stl", description: "Original mesh has surface crossings", image: "Twisted-Flower-Vase.webp", faceCount: 58080, kind: "mesh", reference: "Twisted-Flower-Vase-Reference.step", stepFaceCount: 8 },
  { name: "Lotus petal", file: "Lotus-Petal.stl", description: "Original mesh has surface crossings", image: "Lotus-Petal.webp", faceCount: 52254, kind: "mesh", reference: "Lotus-Petal-Reference.step", stepFaceCount: 4 },
  { name: "Bolt", file: "Bolt_Test.stl", faceCount: 26062, description: "Threaded fastener", image: "Bolt.webp", kind: "bolt", reference: "Bolt-Test-Reference.step", stepFaceCount: 563 },
];

function assetUrl(sample: SampleMesh, file: string) {
  return `${sample.local ? localAssets : assets}/${encodeURIComponent(file)}`;
}

export async function readSampleMesh(sample: SampleMesh): Promise<File> {
  const response = await fetch(assetUrl(sample, sample.file));
  if (!response.ok) throw new Error(`Could not load ${sample.file} from the bundled samples.`);
  return new File([await response.blob()], sample.file, { type: "application/octet-stream" });
}

export function SamplePicker({ onPick, onClose }: { onPick: (sample: SampleMesh) => void; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [localSamples, setLocalSamples] = useState<SampleMesh[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    void fetch(`${localAssets}/catalog.json`, { signal: controller.signal })
      .then(async response => {
        if (response.ok) setLocalSamples(await response.json() as SampleMesh[]);
      })
      .catch(() => {}); // A public build has no local catalog.
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
  }, []);

  return <dialog ref={dialog} className="sample-picker" aria-labelledby="sample-picker-title" onClose={onClose}>
    <header>
      <h2 id="sample-picker-title">Sample files</h2>
      <form method="dialog"><button type="submit" autoFocus>Close</button></form>
    </header>
    <ul className="sample-grid">
      {[...localSamples.filter(local => !samples.some(sample => sample.file === local.file)), ...samples].map((sample) => <li key={sample.name}>
        <button type="button" className="sample-card" onClick={() => { dialog.current?.close(); onPick(sample); }}>
          <img src={assetUrl(sample, sample.image)} alt="" width={320} height={180} />
          <span className="sample-card-details">
            <strong>{sample.name}</strong>
            <span>{sample.description}</span>
            <small>{sample.faceCount.toLocaleString()} mesh faces</small>
            {sample.reference && <small>{sample.stepFaceCount == null ? "STEP face count unavailable" : `${sample.stepFaceCount.toLocaleString()} CAD faces in STEP`}</small>}
            <small>{sample.file}</small>
          </span>
        </button>
        {sample.reference && <a className="sample-reference" href={assetUrl(sample, sample.reference)}
          download={sample.reference} aria-label={`Download ${sample.local ? "reference " : ""}STEP for ${sample.name}`}>
          {sample.local ? "Download reference STEP" : "Download STEP"}
        </a>}
      </li>)}
    </ul>
  </dialog>;
}
