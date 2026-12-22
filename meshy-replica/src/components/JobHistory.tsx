import { useState, type ReactNode } from "react";
import { Check, CircleAlert, Clock3, Download, LoaderCircle, Trash2 } from "lucide-react";
import type { ModelJob } from "../providers/ModelProvider";

interface JobHistoryProps {
  jobs: ModelJob[];
  selectedId?: string;
  downloadError?: string;
  onSelect: (id: string) => void;
  onDownload: (job: ModelJob) => Promise<void>;
  onCancel: (job: ModelJob) => Promise<void>;
  onClear: () => void;
}

export function JobHistory({ jobs, selectedId, downloadError, onSelect, onDownload, onCancel, onClear }: JobHistoryProps) {
  const [downloadingId, setDownloadingId] = useState<string>();
  const [showClearConfirm, setShowClearConfirm] = useState(false);

  async function download(job: ModelJob) {
    setDownloadingId(job.id);
    try {
      await onDownload(job);
    } finally {
      setDownloadingId(undefined);
    }
  }

  return (
    <aside className="flex min-h-[280px] flex-col border-t border-studio-border bg-studio-panel lg:min-h-0 lg:border-l lg:border-t-0">
      <div className="flex items-center justify-between border-b border-studio-border px-4 py-4 sm:px-5">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold">Recent jobs</h2>
            <span className="rounded-full bg-studio-raised px-2 py-0.5 text-[10px] text-studio-muted">{jobs.length}</span>
          </div>
          <p className="mt-1 text-xs text-studio-muted">Saved on this device</p>
        </div>
        {jobs.length > 0 && (
          <button type="button" className="rounded-lg p-2 text-studio-muted hover:bg-studio-raised hover:text-studio-text" aria-label="Clear job history" title="Clear history" onClick={() => setShowClearConfirm(true)}>
            <Trash2 size={15} />
          </button>
        )}
      </div>

      {showClearConfirm && (
        <div className="m-3 rounded-xl border border-studio-warning/30 bg-studio-base p-3">
          <p className="text-xs leading-5 text-studio-text">Remove all saved jobs from this browser?</p>
          <div className="mt-2 flex justify-end gap-2">
            <button type="button" className="rounded-md px-2.5 py-1.5 text-xs text-studio-muted hover:bg-studio-raised" onClick={() => setShowClearConfirm(false)}>Keep</button>
            <button type="button" className="rounded-md bg-studio-danger/15 px-2.5 py-1.5 text-xs font-medium text-studio-danger hover:bg-studio-danger/20" onClick={() => { onClear(); setShowClearConfirm(false); }}>Clear jobs</button>
          </div>
        </div>
      )}

      <div className="studio-scrollbar flex-1 space-y-2 overflow-y-auto p-3">
        {jobs.length === 0 ? (
          <div className="grid min-h-40 place-items-center rounded-xl border border-dashed border-studio-border p-5 text-center">
            <div>
              <div className="mx-auto mb-2 grid size-9 place-items-center rounded-lg bg-studio-raised text-studio-muted"><Clock3 size={17} /></div>
              <p className="text-xs font-medium">No jobs yet</p>
              <p className="mt-1 text-[11px] leading-5 text-studio-muted">Your new concepts will appear here.</p>
            </div>
          </div>
        ) : (
          jobs.map((job) => (
            <JobCard
              key={job.id}
              job={job}
              selected={job.id === selectedId}
              isDownloading={downloadingId === job.id}
              onSelect={() => onSelect(job.id)}
              onDownload={() => void download(job)}
              onCancel={() => void onCancel(job)}
            />
          ))
        )}
      </div>

      {downloadError && <p role="alert" className="mx-3 mb-3 rounded-lg border border-studio-danger/30 bg-studio-danger/10 p-2.5 text-xs leading-5 text-studio-danger">{downloadError}</p>}
      <div className="border-t border-studio-border px-4 py-3 text-[10px] leading-4 text-studio-muted sm:px-5">
        History is stored in this browser only. Source images and previews are not saved after the page is closed.
      </div>
    </aside>
  );
}

function JobCard({
  job,
  selected,
  isDownloading,
  onSelect,
  onDownload,
  onCancel,
}: {
  job: ModelJob;
  selected: boolean;
  isDownloading: boolean;
  onSelect: () => void;
  onDownload: () => void;
  onCancel: () => void;
}) {
  return (
    <article className={`group rounded-xl border transition ${selected ? "border-studio-accent/50 bg-studio-accent/5" : "border-studio-border bg-studio-base hover:border-studio-border/80"}`}>
      <button type="button" onClick={onSelect} className="flex w-full gap-3 p-3 text-left" aria-pressed={selected}>
        <div className="grid size-12 shrink-0 place-items-center overflow-hidden rounded-lg border border-studio-border bg-studio-raised">
          {job.imageThumbnail ? <img src={job.imageThumbnail} alt="" className="size-full object-cover" /> : <span className="text-studio-muted">{job.mode === "image" ? <ImageMark /> : <ModelMark />}</span>}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-2">
            <p className="line-clamp-2 text-xs font-medium leading-5 text-studio-text">{job.prompt || job.imageName || "Image-based concept"}</p>
          </div>
          <div className="mt-2 flex items-center justify-between gap-2">
            <JobStatus status={job.status} />
            <time className="shrink-0 text-[10px] text-studio-muted" dateTime={new Date(job.createdAt).toISOString()}>{formatTime(job.createdAt)}</time>
          </div>
        </div>
      </button>
      {(job.status === "queued" || job.status === "processing") && (
        <div className="flex items-center gap-2 px-3 pb-3">
          {job.status === "processing" && (
            <div className="h-1 flex-1 overflow-hidden rounded-full bg-studio-raised"><div className="h-full rounded-full bg-studio-accent transition-all" style={{ width: `${job.progress}%` }} /></div>
          )}
          <button type="button" onClick={onCancel} className="ml-auto rounded-md px-2 py-1 text-[10px] text-studio-danger hover:bg-studio-danger/10">Cancel job</button>
        </div>
      )}
      {job.status === "ready" && (
        <div className="flex items-center justify-between border-t border-studio-border px-3 py-2">
          <span className="text-[10px] text-studio-success">Preview ready</span>
          <button type="button" onClick={onDownload} disabled={isDownloading} className="inline-flex items-center gap-1.5 rounded-md bg-studio-raised px-2.5 py-1.5 text-[11px] font-medium text-studio-text hover:bg-studio-accent/15 disabled:opacity-60">
            {isDownloading ? <LoaderCircle size={13} className="animate-spin" /> : <Download size={13} />}
            {isDownloading ? "Saving…" : "Download GLB"}
          </button>
        </div>
      )}
      {job.status === "failed" && job.error && <p className="border-t border-studio-border px-3 py-2 text-[10px] leading-4 text-studio-danger">{job.error}</p>}
    </article>
  );
}

function JobStatus({ status }: { status: ModelJob["status"] }) {
  const variants = {
    queued: { label: "Queued", icon: <Clock3 size={12} />, classes: "text-studio-warning" },
    processing: { label: "Processing", icon: <LoaderCircle size={12} className="animate-spin" />, classes: "text-studio-accent" },
    ready: { label: "Ready", icon: <Check size={12} />, classes: "text-studio-success" },
    failed: { label: "Failed", icon: <CircleAlert size={12} />, classes: "text-studio-danger" },
  } satisfies Record<ModelJob["status"], { label: string; icon: ReactNode; classes: string }>;
  const item = variants[status];
  return <span className={`inline-flex items-center gap-1.5 text-[10px] font-medium ${item.classes}`}>{item.icon}{item.label}</span>;
}

function ModelMark() {
  return <span className="text-sm">3D</span>;
}

function ImageMark() {
  return <span className="text-sm">IMG</span>;
}

function formatTime(timestamp: number): string {
  return new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(timestamp);
}
