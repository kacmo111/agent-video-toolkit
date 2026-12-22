import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Box, CircleHelp, Sparkles } from "lucide-react";
import { JobHistory } from "./components/JobHistory";
import { StudioControls } from "./components/StudioControls";
import type { ModelJob } from "./providers/ModelProvider";

const ModelViewport = lazy(() => import("./components/ModelViewport").then((module) => ({ default: module.ModelViewport })));
import { modelProvider } from "./providers";
import { MockProvider, type GenerationInput } from "./providers/ModelProvider";
import { loadJobs, persistJobs } from "./lib/storage";

const isMockProvider = modelProvider instanceof MockProvider;

function loadVisibleJobs(): ModelJob[] {
  const stored = loadJobs();
  if (isMockProvider) return stored;
  return stored.filter((job) => !job.modelUrl?.includes("/samples/demo.glb"));
}

export default function App() {
  const [jobs, setJobs] = useState<ModelJob[]>(loadVisibleJobs);
  const [selectedId, setSelectedId] = useState<string>(() => loadVisibleJobs()[0]?.id ?? "");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submissionError, setSubmissionError] = useState("");
  const [downloadError, setDownloadError] = useState("");
  const [storageWarning, setStorageWarning] = useState(false);
  const jobsRef = useRef(jobs);
  const pollingRef = useRef(false);

  useEffect(() => {
    jobsRef.current = jobs;
    setStorageWarning(!persistJobs(jobs));
  }, [jobs]);

  useEffect(() => {
    const timer = window.setInterval(async () => {
      if (pollingRef.current) return;
      const activeJobs = jobsRef.current.filter((job) => job.status === "queued" || job.status === "processing");
      if (activeJobs.length === 0) return;

      pollingRef.current = true;
      try {
        const updates = await Promise.all(activeJobs.map(async (job) => {
          try {
            return await modelProvider.getJob(job.id, job);
          } catch (error) {
            return {
              ...job,
              status: "failed" as const,
              progress: 0,
              updatedAt: Date.now(),
              error: errorMessage(error),
            };
          }
        }));
        const byId = new Map(updates.map((job) => [job.id, job]));
        setJobs((current) => current.map((job) => byId.get(job.id) ?? job));
      } finally {
        pollingRef.current = false;
      }
    }, 850);

    return () => window.clearInterval(timer);
  }, []);

  const selectedJob = jobs.find((job) => job.id === selectedId) ?? jobs[0];

  async function generate(input: GenerationInput) {
    setIsSubmitting(true);
    setSubmissionError("");
    try {
      const job = await modelProvider.createJob(input);
      setJobs((current) => [job, ...current.filter((item) => item.id !== job.id)].slice(0, 30));
      setSelectedId(job.id);
    } catch (error) {
      setSubmissionError(errorMessage(error));
    } finally {
      setIsSubmitting(false);
    }
  }

  async function downloadModel(job: ModelJob) {
    setDownloadError("");
    if (!job.modelUrl) {
      setDownloadError("The provider marked this job ready but did not return a model URL.");
      return;
    }

    let objectUrl: string | undefined;
    try {
      const modelUrl = new URL(job.modelUrl, window.location.origin);
      if (modelUrl.protocol !== "https:" && modelUrl.protocol !== "http:") {
        throw new Error("The model URL must use HTTP or HTTPS.");
      }
      if (window.location.protocol === "https:" && modelUrl.protocol === "http:") {
        throw new Error("The model URL uses insecure HTTP. Configure an HTTPS model endpoint.");
      }

      const response = await fetch(modelUrl);
      if (!response.ok) throw new Error(`Could not download the GLB (${response.status}).`);
      const file = await response.blob();
      if (file.size === 0) throw new Error("The GLB file is empty.");

      objectUrl = URL.createObjectURL(file);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = `${makeFilename(job)}.glb`;
      anchor.rel = "noopener";
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => objectUrl && URL.revokeObjectURL(objectUrl), 1_000);
    } catch (error) {
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      setDownloadError(`${errorMessage(error)} Check that the model host allows browser downloads.`);
    }
  }

  async function cancelJob(job: ModelJob) {
    setSubmissionError("");
    try {
      await modelProvider.cancelJob(job.id);
      setJobs((current) => current.map((item) => item.id === job.id
        ? { ...item, status: "failed", progress: 0, updatedAt: Date.now(), error: "Job cancelled." }
        : item));
    } catch (error) {
      setSubmissionError(errorMessage(error));
    }
  }

  function clearJobs() {
    setJobs([]);
    setSelectedId("");
    setDownloadError("");
  }

  return (
    <div className="flex min-h-screen flex-col bg-studio-base lg:h-dvh lg:min-h-[640px]">
      <header className="flex shrink-0 items-center justify-between border-b border-studio-border bg-studio-panel px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="grid size-9 place-items-center rounded-xl bg-studio-accent text-studio-base"><Box size={19} strokeWidth={2.2} /></div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold tracking-tight">FormaLab</span>
              <span className="rounded border border-studio-border px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-studio-muted">Studio</span>
            </div>
            <p className="mt-0.5 hidden text-[10px] text-studio-muted sm:block">A workspace for ideas with dimension</p>
          </div>
        </div>
        <div className="flex items-center gap-2 sm:gap-4">
          <span className="hidden items-center gap-2 rounded-full border border-studio-border bg-studio-base px-3 py-1.5 text-[11px] text-studio-muted sm:inline-flex">
            <span className="size-1.5 rounded-full bg-studio-success" />
            {isMockProvider ? "Local demo provider" : "HTTP provider"}
          </span>
          <a href="./README.md" className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs text-studio-muted hover:bg-studio-raised hover:text-studio-text" aria-label="Open project setup notes">
            <CircleHelp size={15} /><span className="hidden sm:inline">Setup</span>
          </a>
          <div className="hidden items-center gap-1.5 rounded-lg bg-studio-raised px-3 py-2 text-[11px] text-studio-accent md:flex"><Sparkles size={13} />Local-first preview</div>
        </div>
      </header>

      {submissionError && (
        <div className="border-b border-studio-danger/30 bg-studio-danger/10 px-4 py-2.5 text-center text-xs text-studio-danger" role="alert">{submissionError}</div>
      )}
      {storageWarning && (
        <div className="border-b border-studio-warning/30 bg-studio-warning/10 px-4 py-2.5 text-center text-xs text-studio-warning" role="status">Browser storage is full or unavailable. New jobs may not persist after closing this tab.</div>
      )}

      <main className="grid flex-1 grid-cols-1 lg:min-h-0 lg:grid-cols-[minmax(280px,330px)_minmax(0,1fr)_minmax(280px,320px)]">
        <StudioControls isSubmitting={isSubmitting} onGenerate={generate} defaultMode={isMockProvider ? "text" : "image"} />
        <Suspense fallback={<section className="flex min-h-[420px] min-w-0 flex-1 items-center justify-center bg-studio-base p-8 text-sm text-studio-muted lg:min-h-0" aria-label="3D model viewport" aria-busy="true">Loading 3D viewer tools…</section>}>
          <ModelViewport job={selectedJob} />
        </Suspense>
        <JobHistory
          jobs={jobs}
          selectedId={selectedJob?.id}
          downloadError={downloadError}
          onSelect={setSelectedId}
          onDownload={downloadModel}
          onCancel={cancelJob}
          onClear={clearJobs}
        />
      </main>
      <footer className="flex shrink-0 items-center justify-between border-t border-studio-border px-4 py-2 text-[10px] text-studio-muted sm:px-6">
        <span>MVP workspace · Local sample output</span>
        <span className="hidden sm:inline">Image pixels are not saved in browser history.</span>
      </footer>
    </div>
  );
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong while contacting the model provider.";
}

function makeFilename(job: ModelJob): string {
  const base = (job.prompt || job.imageName || "model")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 40);
  return `formalab-${base || job.mode}`;
}
