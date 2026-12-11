import { useEffect, useState } from "react";
import { meshApi, type MeshJob } from "../lib/meshApi";

const readSize = 65_536;
const heartbeatWindow = 75;

const preparationTasks = [
  { label: "Inspect mesh", stages: /^(inspect|inspect_intersections)$/ },
  { label: "Repair mesh", stages: /^repair_crossings$/ },
  { label: "Prepare preview", stages: /^(preview|ready)$/ },
];

const conversionTasks = [
  { label: "Check input", stages: /^(inspect|inspect_intersections|prepare_fit_mesh)$/ },
  { label: "Fit surfaces", stages: /^(fit|fit_warning|segment_\w+|section_fit|section_fit_declined|freeform|mesh_model|smooth_dome|smooth_primitives|reconstruct_shell_fit|projected_graph)$/ },
  { label: "Build STEP", stages: /^(build(?:_\w+)?|write_step|faceted_\w+|conforming|reconstruct_joint|reconstruct_shell_sew)$/ },
  { label: "Measure fit", stages: /^validate(?:_\w+)?$/ },
  { label: "Check topology", stages: /^topology$/ },
  { label: "Prepare preview", stages: /^(preview|complete)$/ },
];

type Activity = { time: string; event: string; message: string };

export function JobProgress({ job, now, elapsed }: { job: MeshJob; now: number; elapsed: string }) {
  const [activity, setActivity] = useState<Activity[]>([]);
  const logUrl = meshApi.download(job.id, "log");

  useEffect(() => {
    const controller = new AbortController();
    let reading = false;
    async function readActivity() {
      if (reading) return;
      reading = true;
      try {
        const response = await fetch(logUrl, {
          headers: { Range: "bytes=-" + readSize },
          cache: "no-store",
          signal: controller.signal,
        });
        const length = response.headers.get("Content-Length");
        if (response.status !== 206 && !(response.ok && length && Number(length) <= readSize)) {
          await response.body?.cancel();
          return;
        }
        const rows = Array.from((await response.text()).matchAll(
          /^\[(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\] (START|STAGE|RUNNING|EXIT|TIMEOUT|ERROR): (.+)$/gm,
        ), ([, time, event, message]) => ({ time, event, message: event === "STAGE" ? message.replace(/^\w+: /, "") : message }));
        if (!controller.signal.aborted) setActivity(rows);
      } catch {
        // The job endpoint remains authoritative if its optional log is unavailable.
      } finally {
        reading = false;
      }
    }

    void readActivity();
    const interval = window.setInterval(readActivity, 10_000);
    return () => {
      controller.abort();
      window.clearInterval(interval);
    };
  }, [logUrl]);

  const last = activity.at(-1);
  const recentWorkerCheck = last && now - Date.parse(last.time) / 1000 < heartbeatWindow;
  const update = job.progress?.updated_at;
  const seconds = update == null ? null : Math.max(0, Math.floor(now - update));
  const updateAge = seconds == null ? "" : seconds < 60 ? seconds + "s" : Math.floor(seconds / 60) + "m " + (seconds % 60) + "s";
  const stages: Pick<Activity, "time" | "message">[] = [];
  for (const row of activity) {
    const message = row.event === "STAGE" ? row.message
      : row.event === "RUNNING" ? row.message.match(/last reported stage: \w+: (.+)$/)?.[1]
      : undefined;
    if (message && stages.at(-1)?.message !== message) stages.push({ time: row.time, message });
  }
  let status = "Waiting for a worker update.";
  if (last?.event === "EXIT" || last?.event === "TIMEOUT" || last?.event === "ERROR") {
    status = "Worker stopped. Checking the job result.";
  } else if (recentWorkerCheck) {
    status = "Worker is running.";
  } else if (last) {
    status = "No recent worker check-in. Waiting for the next update.";
  }

  const tasks = job.status === "preparing" ? preparationTasks : conversionTasks;
  const activeTask = tasks.find(({ stages }) => stages.test(job.progress?.stage ?? "inspect"));

  return <>
    <ol className="job-tasks" aria-label="Processing tasks">
      {tasks.map((task) => <li key={task.label} aria-current={task === activeTask ? "step" : undefined}>
        <span className="job-task-light" aria-hidden="true" />{task.label}
      </li>)}
    </ol>
    <div role="status"><strong>{job.progress?.message || "Starting the local worker."}</strong></div>
    <div className="job-timing"><span>Elapsed {elapsed}</span>{updateAge && <span>Last stage update {updateAge} ago</span>}</div>
    <span>{status}</span>
    {stages.length > 0 && <details className="job-activity">
      <summary>Recent activity</summary>
      <ol>{stages.slice(-5).map(({ time, message }, index) => <li key={time + index}><time dateTime={time}>{time.slice(11)}</time> {message}</li>)}</ol>
    </details>}
    <a href={logUrl}>Download job log</a>
  </>;
}
