import type {
  GenerationInput,
  GenerationMode,
  JobStatus,
  ModelJob,
  ModelProvider,
  QualityPreset,
  StylePreset,
} from "./ModelProvider";

export interface HttpProviderOptions {
  /** Overrides VITE_API_BASE_URL. Supply an origin or a URL ending in /api. */
  baseUrl?: string;
  timeoutMs?: number;
}

const DEFAULT_TIMEOUT_MS = 30_000;

export class HttpProvider implements ModelProvider {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(options: HttpProviderOptions = {}) {
    const configuredUrl = options.baseUrl !== undefined
      ? options.baseUrl
      : import.meta.env.VITE_API_BASE_URL;
    this.baseUrl = configuredUrl?.trim() ?? "";
    this.timeoutMs = options.timeoutMs && options.timeoutMs > 0
      ? options.timeoutMs
      : DEFAULT_TIMEOUT_MS;
  }

  async createJob(input: GenerationInput): Promise<ModelJob> {
    const headers: Record<string, string> = { Accept: "application/json" };
    let body: BodyInit;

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

    const response = await this.request(this.jobsUrl(), {
      method: "POST",
      headers,
      body,
    });
    const payload = await readJobResponse(response);
    return normalizeJob(payload, input);
  }

  async getJob(jobId: string, fallback?: ModelJob): Promise<ModelJob> {
    const response = await this.request(this.jobsUrl(jobId), {
      method: "GET",
      headers: { Accept: "application/json" },
    });
    const payload = await readJobResponse(response);
    return normalizeJob(payload, fallback);
  }

  async cancelJob(jobId: string): Promise<void> {
    await this.request(this.jobsUrl(jobId), {
      method: "DELETE",
      headers: { Accept: "application/json" },
    });
  }

  async deleteJob(jobId: string): Promise<void> {
    await this.request(this.jobsUrl(jobId, "purge"), {
      method: "DELETE",
      headers: { Accept: "application/json" },
    });
  }

  async checkHealth(): Promise<void> {
    await this.request(this.apiUrl("/health"), {
      method: "GET",
      headers: { Accept: "application/json" },
    });
  }

  private async request(url: string, init: RequestInit): Promise<Response> {
    const controller = new AbortController();
    const timeout = globalThis.setTimeout(() => controller.abort(), this.timeoutMs);

    try {
      const response = await fetch(url, { ...init, signal: controller.signal });
      if (!response.ok) {
        const detail = await responseDetail(response);
        throw new Error(`HTTP_${response.status}: ${detail}`);
      }
      return response;
    } catch (error) {
      if (error instanceof Error && /^HTTP_[A-Z0-9_]+:/.test(error.message)) throw error;
      if (error instanceof Error && error.name === "AbortError") {
        throw new Error("HTTP_TIMEOUT: Backend did not respond in time. Check that the backend is running and retry.");
      }
      throw new Error("HTTP_NETWORK_ERROR: Backend is not reachable. Check that the backend is running and VITE_API_BASE_URL is correct.");
    } finally {
      globalThis.clearTimeout(timeout);
    }
  }

  private jobsUrl(jobId?: string, action?: string): string {
    const jobPath = jobId === undefined
      ? "/jobs"
      : `/jobs/${encodeURIComponent(jobId)}${action ? `/${action}` : ""}`;
    return this.apiUrl(jobPath);
  }

  private apiUrl(path: string): string {
    if (!this.baseUrl) {
      throw new Error("HTTP_CONFIG_ERROR: Set VITE_API_BASE_URL or pass options.baseUrl.");
    }

    let url: URL;
    try {
      url = new URL(this.baseUrl);
    } catch {
      throw new Error("HTTP_CONFIG_ERROR: baseUrl must be an absolute HTTP or HTTPS URL.");
    }
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      throw new Error("HTTP_CONFIG_ERROR: baseUrl must use HTTP or HTTPS.");
    }

    const configuredPath = url.pathname.replace(/\/+$/, "");
    const apiPath = configuredPath.endsWith("/api") ? configuredPath : `${configuredPath}/api`;
    url.pathname = `${apiPath}${path}`;
    url.search = "";
    url.hash = "";
    return url.toString();
  }
}

async function readJobResponse(response: Response): Promise<Record<string, unknown>> {
  const payload: unknown = await response.json().catch(() => null);
  if (!isRecord(payload) || typeof payload.id !== "string" || !isSupportedStatus(payload.status)) {
    throw new Error("HTTP_RESPONSE_ERROR: Expected JSON containing an id and supported job status.");
  }
  return payload;
}

async function responseDetail(response: Response): Promise<string> {
  const text = await response.text().catch(() => "");
  if (!text.trim()) return response.statusText || "Request failed.";

  try {
    const payload: unknown = JSON.parse(text);
    if (typeof payload === "string") return payload;
    if (isRecord(payload)) {
      for (const key of ["detail", "error", "message"]) {
        const value = payload[key];
        if (typeof value === "string" && value.trim()) return value;
        if (value !== undefined && value !== null) return JSON.stringify(value);
      }
    }
  } catch {
    // Keep a plain-text error body as the detail.
  }
  return text.trim();
}

function normalizeJob(
  payload: Record<string, unknown>,
  fallback?: GenerationInput | ModelJob,
): ModelJob {
  const now = Date.now();
  const fallbackCreatedAt = fallback && "createdAt" in fallback ? fallback.createdAt : now;
  const mode = isGenerationMode(payload.mode) ? payload.mode : fallback?.mode ?? "text";
  const prompt = typeof payload.prompt === "string" ? payload.prompt : fallback?.prompt ?? "";
  const quality = isQualityPreset(payload.quality) ? payload.quality : fallback?.quality ?? "standard";
  const style = isStylePreset(payload.style) ? payload.style : fallback?.style ?? "stylized";
  const rawStatus = optionalString(payload.status);
  const status: JobStatus = rawStatus === "cancelled"
    ? "failed"
    : isJobStatus(rawStatus) ? rawStatus : "queued";
  const progress = typeof payload.progress === "number" && Number.isFinite(payload.progress)
    ? Math.max(0, Math.min(100, Math.round(payload.progress)))
    : status === "ready" ? 100 : 0;
  const error = optionalString(payload.error) ?? (rawStatus === "cancelled" ? "Job cancelled." : undefined);

  return {
    id: payload.id as string,
    createdAt: parseTimestamp(payload.createdAt) ?? fallbackCreatedAt,
    updatedAt: parseTimestamp(payload.updatedAt) ?? now,
    mode,
    prompt,
    quality,
    style,
    imageName: optionalString(payload.imageName) ?? fallback?.imageName,
    imageThumbnail: optionalString(payload.imageThumbnail) ?? fallback?.imageThumbnail,
    status,
    progress,
    modelUrl: status === "ready" ? optionalString(payload.modelUrl) : undefined,
    error,
    errorCode: optionalString(payload.errorCode) ?? optionalString(payload.error_code) ?? (rawStatus === "cancelled" ? "CANCELLED" : undefined),
  };
}

function parseTimestamp(value: unknown): number | undefined {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Date.parse(value);
    return Number.isNaN(parsed) ? undefined : parsed;
  }
  return undefined;
}

function optionalString(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isJobStatus(value: unknown): value is JobStatus {
  return value === "queued" || value === "processing" || value === "ready" || value === "failed";
}

function isSupportedStatus(value: unknown): value is JobStatus | "cancelled" {
  return isJobStatus(value) || value === "cancelled";
}

function isGenerationMode(value: unknown): value is GenerationMode {
  return value === "text" || value === "image";
}

function isQualityPreset(value: unknown): value is QualityPreset {
  return value === "draft" || value === "standard" || value === "high";
}

function isStylePreset(value: unknown): value is StylePreset {
  return value === "realistic" || value === "stylized" || value === "low-poly";
}
