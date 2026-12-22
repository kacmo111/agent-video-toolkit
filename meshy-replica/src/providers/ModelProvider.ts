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
}

export interface ModelProvider {
  createJob(input: GenerationInput): Promise<ModelJob>;
  poll(job: ModelJob): Promise<ModelJob>;
}

const DEMO_MODEL_URL = "/samples/demo.glb";

export class MockProvider implements ModelProvider {
  private sampleCheck?: Promise<boolean>;

  async createJob(input: GenerationInput): Promise<ModelJob> {
    const now = Date.now();
    return {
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
  }

  async poll(job: ModelJob): Promise<ModelJob> {
    if (job.status === "ready" || job.status === "failed") return job;

    const elapsed = Math.max(0, Date.now() - job.createdAt);
    const now = Date.now();
    if (elapsed < 1_100) {
      return { ...job, status: "queued", progress: 8, updatedAt: now };
    }

    if (elapsed < 6_200) {
      const progress = Math.min(92, 12 + Math.round(((elapsed - 1_100) / 5_100) * 80));
      return { ...job, status: "processing", progress, updatedAt: now };
    }

    const sampleExists = await this.hasSample();
    if (!sampleExists) {
      return {
        ...job,
        status: "failed",
        progress: 0,
        updatedAt: now,
        error: "Demo model is missing. Add a valid GLB file at public/samples/demo.glb, then retry.",
      };
    }

    return {
      ...job,
      status: "ready",
      progress: 100,
      updatedAt: now,
      modelUrl: DEMO_MODEL_URL,
    };
  }

  private hasSample(): Promise<boolean> {
    this.sampleCheck ??= fetch(DEMO_MODEL_URL, { method: "HEAD" })
      .then((response) => response.ok)
      .catch(() => false);
    return this.sampleCheck;
  }
}

interface ApiJob {
  id: string;
  createdAt?: string | number;
  updatedAt?: string | number;
  mode?: GenerationMode;
  prompt?: string;
  quality?: QualityPreset;
  style?: StylePreset;
  imageName?: string;
  imageThumbnail?: string;
  status: JobStatus;
  progress?: number;
  modelUrl?: string;
  error?: string;
}

export class HttpProvider implements ModelProvider {
  private readonly baseUrl: string;

  constructor(baseUrl = import.meta.env.VITE_API_BASE_URL?.trim()) {
    if (!baseUrl) {
      this.baseUrl = "";
      return;
    }
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  async createJob(input: GenerationInput): Promise<ModelJob> {
    this.ensureConfigured();
    let body: BodyInit;
    const headers: Record<string, string> = {};

    if (input.mode === "image") {
      if (!input.imageFile) throw new Error("Choose an image before starting image generation.");
      const form = new FormData();
      form.set("mode", input.mode);
      form.set("prompt", input.prompt);
      form.set("quality", input.quality);
      form.set("style", input.style);
      form.set("image", input.imageFile, input.imageFile.name);
      body = form;
    } else {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify({
        mode: input.mode,
        prompt: input.prompt,
        quality: input.quality,
        style: input.style,
      });
    }

    const response = await fetch(`${this.baseUrl}/jobs`, {
      method: "POST",
      headers,
      body,
    });
    const payload = await readResponse(response);
    return normalizeApiJob(payload, input);
  }

  async poll(job: ModelJob): Promise<ModelJob> {
    this.ensureConfigured();
    const response = await fetch(`${this.baseUrl}/jobs/${encodeURIComponent(job.id)}`, {
      headers: { Accept: "application/json" },
    });
    const payload = await readResponse(response);
    return normalizeApiJob(payload, job);
  }

  private ensureConfigured() {
    if (!this.baseUrl) {
      throw new Error("Set VITE_API_BASE_URL in .env before selecting the HTTP provider.");
    }
  }
}

async function readResponse(response: Response): Promise<ApiJob> {
  const payload = await response.json().catch(() => null) as ApiJob | null;
  if (!response.ok) {
    const message = payload && typeof payload.error === "string"
      ? payload.error
      : `Model API request failed (${response.status}).`;
    throw new Error(message);
  }
  const validStatuses: JobStatus[] = ["queued", "processing", "ready", "failed"];
  if (!payload || typeof payload.id !== "string" || !validStatuses.includes(payload.status)) {
    throw new Error("Model API returned an invalid job response. Expected an id and a supported status.");
  }
  return payload;
}

function normalizeApiJob(payload: ApiJob, previous: GenerationInput | ModelJob): ModelJob {
  const now = Date.now();
  const createdAt = parseTimestamp(payload.createdAt) ?? ("createdAt" in previous ? previous.createdAt : now);
  const mode = payload.mode ?? previous.mode;
  const prompt = payload.prompt ?? previous.prompt;
  const quality = payload.quality ?? previous.quality;
  const style = payload.style ?? previous.style;

  return {
    id: payload.id,
    createdAt,
    updatedAt: parseTimestamp(payload.updatedAt) ?? now,
    mode,
    prompt,
    quality,
    style,
    imageName: payload.imageName ?? previous.imageName,
    imageThumbnail: payload.imageThumbnail ?? previous.imageThumbnail,
    status: payload.status,
    progress: clampProgress(payload.progress ?? (payload.status === "ready" ? 100 : 0)),
    modelUrl: payload.modelUrl,
    error: payload.error,
  };
}

function parseTimestamp(value?: string | number): number | undefined {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Date.parse(value);
    return Number.isNaN(parsed) ? undefined : parsed;
  }
  return undefined;
}

function clampProgress(value: number): number {
  return Math.max(0, Math.min(100, Math.round(value)));
}

function createId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `job-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}
