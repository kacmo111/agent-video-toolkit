export type GenerationMode = "text" | "image";
export type JobStatus = "queued" | "processing" | "ready" | "failed";
export type QualityPreset = "draft" | "standard" | "high";
export type StylePreset = "realistic" | "stylized" | "low-poly";

export interface GenerationInput {
  mode: GenerationMode;
  prompt: string;
  quality: QualityPreset;
  style: StylePreset;
  imageFile?: File;
  imageName?: string;
  imageThumbnail?: string;
}

export interface ModelJob {
  id: string;
  createdAt: number;
  updatedAt: number;
  mode: GenerationMode;
  prompt: string;
  quality: QualityPreset;
  style: StylePreset;
  imageName?: string;
  imageThumbnail?: string;
  status: JobStatus;
  progress: number;
  modelUrl?: string;
  error?: string;
  errorCode?: string;
}

export interface ModelProvider {
  createJob(input: GenerationInput): Promise<ModelJob>;
  getJob(jobId: string, fallback?: ModelJob): Promise<ModelJob>;
  cancelJob(jobId: string): Promise<void>;
  deleteJob(jobId: string): Promise<void>;
  checkHealth(): Promise<void>;
}

const DEMO_MODEL_URL = "/samples/demo.glb";

export class MockProvider implements ModelProvider {
  private sampleCheck?: Promise<boolean>;
  private readonly jobs = new Map<string, ModelJob>();
  private readonly cancelledJobs = new Set<string>();

  async createJob(input: GenerationInput): Promise<ModelJob> {
    const now = Date.now();
    const job: ModelJob = {
      id: createId(),
      createdAt: now,
      updatedAt: now,
      mode: input.mode,
      prompt: input.prompt,
      quality: input.quality,
      style: input.style,
      imageName: input.imageName,
      imageThumbnail: input.imageThumbnail,
      status: "queued",
      progress: 4,
    };
    this.jobs.set(job.id, job);
    return job;
  }

  async getJob(jobId: string, fallback?: ModelJob): Promise<ModelJob> {
    const job = fallback ?? this.jobs.get(jobId);
    if (!job || job.id !== jobId) {
      throw new Error(`Mock job not found: ${jobId}`);
    }

    if (this.cancelledJobs.has(jobId)) {
      const cancelled = {
        ...job,
        status: "failed" as const,
        progress: 0,
        updatedAt: Date.now(),
        error: "Job cancelled.",
      };
      this.jobs.set(jobId, cancelled);
      return cancelled;
    }

    if (job.status === "ready" || job.status === "failed") return job;

    const elapsed = Math.max(0, Date.now() - job.createdAt);
    const now = Date.now();
    if (elapsed < 1_100) {
      return this.remember({ ...job, status: "queued", progress: 8, updatedAt: now });
    }

    if (elapsed < 6_200) {
      const progress = Math.min(92, 12 + Math.round(((elapsed - 1_100) / 5_100) * 80));
      return this.remember({ ...job, status: "processing", progress, updatedAt: now });
    }

    if (!await this.hasSample()) {
      return this.remember({
        ...job,
        status: "failed",
        progress: 0,
        updatedAt: now,
        error: "Demo model is missing. Add a valid GLB file at public/samples/demo.glb, then retry.",
      });
    }

    return this.remember({
      ...job,
      status: "ready",
      progress: 100,
      updatedAt: now,
      modelUrl: DEMO_MODEL_URL,
    });
  }

  async cancelJob(jobId: string): Promise<void> {
    this.cancelledJobs.add(jobId);
  }

  async deleteJob(jobId: string): Promise<void> {
    this.jobs.delete(jobId);
    this.cancelledJobs.delete(jobId);
  }

  async checkHealth(): Promise<void> {
    return;
  }

  private remember(job: ModelJob): ModelJob {
    this.jobs.set(job.id, job);
    return job;
  }

  private hasSample(): Promise<boolean> {
    this.sampleCheck ??= fetch(DEMO_MODEL_URL, { method: "HEAD" })
      .then((response) => response.ok)
      .catch(() => false);
    return this.sampleCheck;
  }
}

function createId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `job-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}
