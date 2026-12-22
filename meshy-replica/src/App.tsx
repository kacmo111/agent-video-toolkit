import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Box, CircleHelp, RefreshCw, Sparkles } from "lucide-react";
import { JobHistory } from "./components/JobHistory";
import { StudioControls } from "./components/StudioControls";
import type { ModelJob } from "./providers/ModelProvider";

const ModelViewport = lazy(() => import("./components/ModelViewport").then((module) => ({ default: module.ModelViewport })));
import { modelProvider } from "./providers";
import { MockProvider, type GenerationInput } from "./providers/ModelProvider";
import { loadJobs, persistJobs } from "./lib/storage";

const isMockProvider = modelProvider instanceof MockProvider;
type BackendStatus = "checking" | "online" | "offline";

function loadVisibleJobs(): ModelJob[] {
  const stored = loadJobs();
  if (isMockProvider) return stored;
  return stored
    .filter((job) => !job.modelUrl?.includes("/samples/demo.glb"))
    .map((job) => job.status === "ready" ? job : { ...job, modelUrl: undefined });
}

export default function App() {
  const [jobs, setJobs] = useState<ModelJob[]>(loadVisibleJobs);
  const [selectedId, setSelectedId] = useState<string>(() => loadVisibleJobs()[0]?.id ?? "");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submissionError, setSubmissionError] = useState("");
  const [downloadError, setDownloadError] = useState("");
  const [storageWarning, setStorageWarning] = useState(false);
  const [backendStatus, setBackendStatus] = useState<BackendStatus>(() => isMockProvider ? "online" : "checking");
  const backendStatusRef = useRef<BackendStatus>(backendStatus);
  const lastHealthAttemptRef = useRef(0);
  const jobsRef = useRef(jobs);
  const pollingRef = useRef(false);
  const lastInputsRef = useRef(new Map<string, GenerationInput>());

  function markBackendOnline() {
    backendStatusRef.current = "online";
    setBackendStatus("online");
  }

  function markBackendOffline() {
    backendStatusRef.current = "offline";
    lastHealthAttemptRef.current = Date.now();
    setBackendStatus("offline");
  }

  async function recheckBackend() {
    if (isMockProvider) return;
    setBackendStatus("checking");
    backendStatusRef.current = "checking";
    try {
      await modelProvider.checkHealth();
      markBackendOnline();
    } catch {
      markBackendOffline();
    }
  }

  useEffect(() => {
    jobsRef.current = jobs;
    setStorageWarning(!persistJobs(jobs));
  }, [jobs]);

  useEffect(() => {
    if (isMockProvider) return;
    let cancelled = false;
    void modelProvider.checkHealth()
      .then(() => {
        if (!cancelled) {
          backendStatusRef.current = "online";
          setBackendStatus("online");
        }
      })
      .catch(() => {
        if (!cancelled) {
          backendStatusRef.current = "offline";
          lastHealthAttemptRef.current = Date.now();
          setBackendStatus("offline");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const timer = window.setInterval(async () => {
      if (pollingRef.current) return;
      const activeJobs = jobsRef.current.filter((job) => job.status === "queued" || job.status === "processing");
      if (activeJobs.length === 0) return;

      if (!isMockProvider && backendStatusRef.current === "offline") {
        const now = Date.now();
        if (now - lastHealthAttemptRef.current < 4000) return;
        lastHealthAttemptRef.current = now;
        try {
          await modelProvider.checkHealth();
          backendStatusRef.current = "online";
          setBackendStatus("online");
        } catch {
          return;
        }
      }

      pollingRef.current = true;
      try {
        let unreachable = false;
        const updates = await Promise.all(activeJobs.map(async (job) => {
          try {
            const fresh = await modelProvider.getJob(job.id, job);
            return fresh.status === "ready" ? fresh : { ...fresh, modelUrl: undefined };
          } catch (error) {
            if (isUnreachable(error)) {
              unreachable = true;
              return null;
            }
            return {
              ...job,
              status: "failed" as const,
              progress: 0,
              updatedAt: Date.now(),
              modelUrl: undefined,
              error: errorMessage(error),
              errorCode: providerErrorCode(error),
            };
          }
        }));
        if (unreachable) {
          backendStatusRef.current = "offline";
          lastHealthAttemptRef.current = Date.now();
          setBackendStatus("offline");
        } else if (!isMockProvider && backendStatusRef.current !== "online") {
          backendStatusRef.current = "online";
          setBackendStatus("online");
        }
        const byId = new Map(
          updates
            .filter((job): job is ModelJob => job !== null)
            .map((job) => [job.id, job]),
        );
        if (byId.size > 0) {
          setJobs((current) => current.map((job) => byId.get(job.id) ?? job));
        }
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
      lastInputsRef.current.set(job.id, input);
      setJobs((current) => [job, ...current.filter((item) => item.id !== job.id)].slice(0, 30));
      setSelectedId(job.id);
      setDownloadError("");
      if (!isMockProvider) markBackendOnline();
    } catch (error) {
      if (isUnreachable(error)) markBackendOffline();
      setSubmissionError(errorMessage(error));
    } finally {
      setIsSubmitting(false);
    }
  }

  async function retryJob(job: ModelJob) {
    setSubmissionError("");
    const input = lastInputsRef.current.get(job.id) ?? (job.mode === "text"
      ? {
          mode: "text" as const,
          prompt: job.prompt,
          quality: job.quality,
          style: job.style,
        }
      : undefined);
    if (input) {
      await generate(input);
      return;
    }
    try {
      const fresh = await modelProvider.getJob(job.id, job);
      setJobs((current) => current.map((item) => item.id === job.id ? fresh : item));
      if (fresh.status === "failed") {
        const hint = job.mode === "text"
          ? "Enter the prompt again and generate a new model."
          : "The source image is no longer in memory — choose it again and generate a new model.";
        setSubmissionError(
          `Job ${job.id.slice(0, 8)} is still failed (${fresh.errorCode ?? "JOB_FAILED"}). ${hint}`,
        );
      }
    } catch (error) {
      if (isUnreachable(error)) markBackendOffline();
      setSubmissionError(errorMessage(error));
    }
  }

  async function refreshJob(job: ModelJob) {
    setSubmissionError("");
    try {
      const fresh = await modelProvider.getJob(job.id, job);
      const next = fresh.status === "ready" ? fresh : { ...fresh, modelUrl: undefined };
      setJobs((current) => current.map((item) => item.id === job.id ? next : item));
      if (!isMockProvider) markBackendOnline();
    } catch (error) {
      if (isUnreachable(error)) markBackendOffline();
      setSubmissionError(errorMessage(error));
    }
  }

  async function deleteJob(job: ModelJob) {
    setDownloadError("");
    try {
      await modelProvider.deleteJob(job.id);
    } catch (error) {
      if (!isNotFound(error)) {
        if (isUnreachable(error)) markBackendOffline();
        setSubmissionError(errorMessage(error));
        return;
      }
    }
    lastInputsRef.current.delete(job.id);
    const next = jobsRef.current.filter((item) => item.id !== job.id);
    jobsRef.current = next;
    setJobs(next);
    if (selectedId === job.id) {
      setSelectedId(next[0]?.id ?? "");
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
      if (!response.ok) {
        const detail = await readErrorDetail(response);
        const code = /\(([A-Z][A-Z0-9_]+)\)/.exec(detail)?.[1];
        throw new Error(
          `Could not download the GLB (HTTP ${response.status}${code ? `, ${code}` : ""}): ${detail || response.statusText}`,
        );
      }
      const file = await response.blob();
      if (file.size < 12) throw new Error("The GLB file is empty or truncated.");
      const header = new Uint8Array(await file.slice(0, 4).arrayBuffer());
      if (header.length < 4 || header[0] !== 0x67 || header[1] !== 0x6c || header[2] !== 0x54 || header[3] !== 0x46) {
        throw new Error("The downloaded file is not a valid GLB (missing glTF header).");
      }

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
        ? {
            ...item,
            status: "failed",
            progress: 0,
            updatedAt: Date.now(),
            modelUrl: undefined,
            error: "Job cancelled.",
            errorCode: "CANCELLED",
          }
        : item));
    } catch (error) {
      if (isUnreachable(error)) markBackendOffline();
      setSubmissionError(errorMessage(error));
    }
  }

  function clearJobs() {
    const toDelete = jobsRef.current;
    jobsRef.current = [];
    lastInputsRef.current.clear();
    setJobs([]);
    setSelectedId("");
    setDownloadError("");
    void Promise.all(toDelete.map((job) => modelProvider.deleteJob(job.id).catch(() => undefined)));
  }

  const backendBadge = isMockProvider
    ? { label: "Local demo provider", dot: "bg-studio-success", tone: "text-studio-muted" }
    : backendStatus === "online"
      ? { label: "Backend connected", dot: "bg-studio-success", tone: "text-studio-muted" }
      : backendStatus === "offline"
        ? { label: "Backend offline", dot: "bg-studio-danger", tone: "text-studio-danger" }
        : { label: "Checking backend…", dot: "bg-studio-warning animate-pulse", tone: "text-studio-muted" };

  return (
    <div className="flex min-h-screen flex-col bg-studio-base lg:h-dvh lg:min-h-[640px]">
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-studio-border bg-studio-panel px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="grid size-9 place-items-center rounded-xl bg-studio-accent text-studio-base"><Box size={19} strokeWidth={2.2} /></div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold tracking-tight">FormaLab</span>
              <span className="rounded border border-studio-border px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-studio-muted">Studio</span>
            </div>
            <p className="mt-0.5 hidden text-[10px] text-studio-muted sm:block">Image &amp; text-to-3D workspace</p>
          </div>
        </div>
        <div className="flex items-center gap-2 sm:gap-4">
          <span className={`inline-flex items-center gap-2 rounded-full border border-studio-border bg-studio-base px-3 py-1.5 text-[11px] ${backendBadge.tone}`}>
            <span className={`size-1.5 rounded-full ${backendBadge.dot}`} />
            <span className="hidden sm:inline">{backendBadge.label}</span>
          </span>
          <a href="./README.md" className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs text-studio-muted hover:bg-studio-raised hover:text-studio-text" aria-label="Open project setup notes">
            <CircleHelp size={15} /><span className="hidden sm:inline">Setup</span>
          </a>
          <div className="hidden items-center gap-1.5 rounded-lg bg-studio-raised px-3 py-2 text-[11px] text-studio-accent md:flex"><Sparkles size={13} />Image &amp; Text-to-3D</div>
        </div>
      </header>

      {!isMockProvider && backendStatus === "offline" && (
        <div className="flex flex-wrap items-center justify-center gap-2 border-b border-studio-danger/30 bg-studio-danger/10 px-4 py-2.5 text-center text-xs text-studio-danger" role="alert">
          <span>Backend is unavailable or not responding. Start it with <code className="rounded bg-studio-base/60 px-1 py-0.5">bash backend/run-proot.sh</code> and retry. No demo model is substituted.</span>
          <button
            type="button"
            className="inline-flex items-center gap-1.5 rounded-md border border-studio-danger/40 bg-studio-base/60 px-2.5 py-1.5 font-medium hover:bg-studio-danger/15"
            onClick={() => void recheckBackend()}
          >
            <RefreshCw size={12} />Retry connection
          </button>
        </div>
      )}
      {submissionError && (
        <div className="flex flex-wrap items-center justify-center gap-2 border-b border-studio-danger/30 bg-studio-danger/10 px-4 py-2.5 text-center text-xs text-studio-danger" role="alert">
          <span>{submissionError}</span>
        </div>
      )}
      {storageWarning && (
        <div className="border-b border-studio-warning/30 bg-studio-warning/10 px-4 py-2.5 text-center text-xs text-studio-warning" role="status">Browser storage is full or unavailable. New jobs may not persist after closing this tab.</div>
      )}

      <main className="grid flex-1 grid-cols-1 lg:min-h-0 lg:grid-cols-[minmax(280px,330px)_minmax(0,1fr)_minmax(280px,320px)]">
        <StudioControls isSubmitting={isSubmitting} onGenerate={generate} />
        <Suspense fallback={<section className="flex min-h-[420px] min-w-0 flex-1 items-center justify-center bg-studio-base p-8 text-sm text-studio-muted lg:min-h-0" aria-label="3D model viewport" aria-busy="true">Loading 3D viewer tools…</section>}>
          <ModelViewport
            job={selectedJob}
            onRetry={(job) => void retryJob(job)}
            onRefresh={(job) => void refreshJob(job)}
            onDownload={downloadModel}
          />
        </Suspense>
        <JobHistory
          jobs={jobs}
          selectedId={selectedJob?.id}
          downloadError={downloadError}
          onSelect={setSelectedId}
          onDownload={downloadModel}
          onCancel={cancelJob}
          onDelete={deleteJob}
          onRetry={(job) => void retryJob(job)}
          onClear={clearJobs}
        />
      </main>
      <footer className="flex shrink-0 items-center justify-between gap-3 border-t border-studio-border px-4 py-2 text-[10px] text-studio-muted sm:px-6">
        <span>Image &amp; text-to-3D studio · Validated GLB output</span>
        <span className="hidden sm:inline">Source images stay in memory and are not saved in browser history.</span>
      </footer>
    </div>
  );
}

function isUnreachable(error: unknown): boolean {
  const message = errorMessage(error);
  return message.startsWith("HTTP_NETWORK_ERROR") || message.startsWith("HTTP_TIMEOUT");
}

function isNotFound(error: unknown): boolean {
  return errorMessage(error).startsWith("HTTP_404:");
}

function providerErrorCode(error: unknown): string {
  const match = /^HTTP_([0-9]+|[A-Z0-9_]+):/.exec(errorMessage(error));
  if (!match) return "PROVIDER_ERROR";
  if (match[1] === "404") return "JOB_NOT_FOUND";
  if (match[1] === "409") return "CONFLICT";
  return `HTTP_${match[1]}`;
}

async function readErrorDetail(response: Response): Promise<string> {
  const text = await response.text().catch(() => "");
  if (!text.trim()) return "";
  try {
    const payload: unknown = JSON.parse(text);
    if (typeof payload === "object" && payload !== null && "detail" in payload) {
      const detail = (payload as { detail?: unknown }).detail;
      if (typeof detail === "string") return detail;
    }
  } catch {
    // Keep plain-text body.
  }
  return text.trim();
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
