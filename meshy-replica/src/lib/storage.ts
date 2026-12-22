import type { ModelJob } from "../providers/ModelProvider";

const STORAGE_KEY = "formalab.jobs.v1";
const MAX_JOBS = 30;

export function loadJobs(): ModelJob[] {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    if (!value) return [];
    const parsed: unknown = JSON.parse(value);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(isModelJob)
      .sort((a, b) => b.createdAt - a.createdAt)
      .slice(0, MAX_JOBS);
  } catch {
    return [];
  }
}

export function persistJobs(jobs: ModelJob[]): boolean {
  try {
    const newest = [...jobs]
      .sort((a, b) => b.createdAt - a.createdAt)
      .slice(0, MAX_JOBS)
      .map((job) => {
        const persistedJob = { ...job };
        delete persistedJob.imageThumbnail;
        return persistedJob;
      });
    localStorage.setItem(STORAGE_KEY, JSON.stringify(newest));
    return true;
  } catch {
    return false;
  }
}

function isModelJob(value: unknown): value is ModelJob {
  if (typeof value !== "object" || value === null) return false;
  const job = value as Partial<ModelJob>;
  const validStatus = ["queued", "processing", "ready", "failed"].includes(String(job.status));
  const validMode = job.mode === "text" || job.mode === "image";
  return typeof job.id === "string"
    && typeof job.createdAt === "number"
    && validMode
    && validStatus
    && typeof job.prompt === "string";
}
