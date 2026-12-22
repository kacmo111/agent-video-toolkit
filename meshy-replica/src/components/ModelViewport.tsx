import { Component, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ComponentRef, type ErrorInfo, type ReactNode } from "react";
import { Canvas } from "@react-three/fiber";
import { Bounds, Center, Grid, Html, OrbitControls, useGLTF } from "@react-three/drei";
import { Box, CircleAlert, Download, Expand, LoaderCircle, RefreshCw, Rotate3D, ScanLine, ZoomIn } from "lucide-react";
import { Mesh, type Material, type Object3D } from "three";
import type { ModelJob } from "../providers/ModelProvider";

interface ModelViewportProps {
  job?: ModelJob;
  onRetry?: (job: ModelJob) => void;
  onRefresh?: (job: ModelJob) => void;
  onDownload?: (job: ModelJob) => Promise<void>;
}

type ViewMode = "solid" | "wireframe";
type PreviewLoadState = "idle" | "loading" | "loaded" | "error";

export function ModelViewport({ job, onRetry, onRefresh, onDownload }: ModelViewportProps) {
  const [viewMode, setViewMode] = useState<ViewMode>("solid");
  const [viewerNonce, setViewerNonce] = useState(0);
  const [loadState, setLoadState] = useState<PreviewLoadState>("idle");
  const [isDownloading, setIsDownloading] = useState(false);
  const controlsRef = useRef<ComponentRef<typeof OrbitControls>>(null);
  const readyUrl = job?.status === "ready" ? job.modelUrl : undefined;

  useEffect(() => {
    setViewMode("solid");
    setViewerNonce(0);
    setLoadState(readyUrl ? "loading" : "idle");
  }, [job?.id, readyUrl]);

  useEffect(() => {
    if (!readyUrl) {
      setLoadState("idle");
      return;
    }
    setLoadState("loading");
  }, [readyUrl, viewerNonce]);

  const handleModelLoaded = useCallback(() => setLoadState("loaded"), []);
  const handleModelError = useCallback(() => setLoadState("error"), []);

  function resetCamera() {
    const controls = controlsRef.current;
    if (!controls) return;
    controls.reset();
    controls.update();
  }

  function reloadPreview() {
    if (readyUrl) useGLTF.clear(readyUrl);
    setViewerNonce((value) => value + 1);
    if (job) onRefresh?.(job);
  }

  async function downloadModel() {
    if (!job || !onDownload) return;
    setIsDownloading(true);
    try {
      await onDownload(job);
    } finally {
      setIsDownloading(false);
    }
  }

  return (
    <section className="flex min-h-[420px] min-w-0 flex-1 flex-col bg-studio-base lg:min-h-0" aria-label="3D model viewport">
      <div className="flex flex-col gap-3 border-b border-studio-border px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
            <span className={`size-2 rounded-full ${job?.status === "failed" ? "bg-studio-danger" : readyUrl ? "bg-studio-success" : "bg-studio-accent"}`} />
            Preview stage
            {readyUrl && (
              <span className="inline-flex items-center gap-1 rounded-full border border-studio-border bg-studio-panel px-2 py-0.5 text-[10px] font-normal text-studio-muted">
                {loadState === "loaded" && <span className="size-1.5 rounded-full bg-studio-success" />}
                {loadState === "loading" && <LoaderCircle size={10} className="animate-spin" />}
                {loadState === "loading" ? "Loading GLB…" : loadState === "loaded" ? "Model ready" : loadState === "error" ? "Load failed" : "Ready"}
              </span>
            )}
          </div>
          <p className="mt-1 max-w-[42ch] truncate text-xs text-studio-muted">
            {job ? job.prompt || job.imageName || "Image-based concept" : "Your generated asset will appear here"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg border border-studio-border bg-studio-panel p-1" role="group" aria-label="Model shading mode">
            <button type="button" aria-pressed={viewMode === "solid"} disabled={!readyUrl} onClick={() => setViewMode("solid")} className={`rounded-md px-2.5 py-1.5 text-xs transition disabled:cursor-not-allowed disabled:opacity-40 ${viewMode === "solid" ? "bg-studio-raised text-studio-text" : "text-studio-muted hover:text-studio-text"}`}>Solid</button>
            <button type="button" aria-pressed={viewMode === "wireframe"} disabled={!readyUrl} onClick={() => setViewMode("wireframe")} className={`rounded-md px-2.5 py-1.5 text-xs transition disabled:cursor-not-allowed disabled:opacity-40 ${viewMode === "wireframe" ? "bg-studio-raised text-studio-text" : "text-studio-muted hover:text-studio-text"}`}>Wireframe</button>
          </div>
          <button
            type="button"
            className="inline-flex items-center justify-center rounded-lg border border-studio-border p-2 text-studio-muted hover:bg-studio-raised hover:text-studio-text disabled:cursor-not-allowed disabled:opacity-40"
            aria-label="Reset camera"
            title="Reset camera"
            disabled={!readyUrl}
            onClick={resetCamera}
          >
            <Expand size={15} />
          </button>
          {readyUrl && onDownload && (
            <button
              type="button"
              onClick={() => void downloadModel()}
              disabled={isDownloading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-studio-border bg-studio-raised px-2.5 py-2 text-[11px] font-medium text-studio-text hover:bg-studio-accent/15 disabled:cursor-wait disabled:opacity-60"
            >
              {isDownloading ? <LoaderCircle size={13} className="animate-spin" /> : <Download size={13} />}
              {isDownloading ? "Saving…" : <><span className="hidden sm:inline">Download GLB</span><span className="sm:hidden">GLB</span></>}
            </button>
          )}
        </div>
      </div>

      <div className="model-canvas relative min-h-[350px] flex-1 overflow-hidden sm:min-h-[440px] lg:min-h-0">
        {readyUrl ? (
          <ViewerBoundary
            key={`${job?.id}:${readyUrl}:${viewerNonce}`}
            onError={handleModelError}
            renderFallback={(message) => (
              <ViewerError
                message={message}
                onRetry={reloadPreview}
                onCheckJob={() => job && onRefresh?.(job)}
              />
            )}
          >
            <Canvas camera={{ position: [3.3, 2.4, 4.3], fov: 38 }} dpr={[1, 1.7]} gl={{ antialias: true, alpha: true }}>
              <ambientLight intensity={0.9} />
              <directionalLight position={[4, 7, 5]} intensity={2.2} />
              <directionalLight position={[-4, 3, -3]} intensity={0.8} />
              <Grid
                position={[0, -1.05, 0]}
                args={[10, 10]}
                cellSize={0.5}
                cellThickness={0.35}
                sectionSize={2}
                sectionThickness={0.75}
                fadeDistance={12}
                fadeStrength={1.2}
                followCamera={false}
                infiniteGrid
              />
              <Suspense fallback={<SceneLoading />}>
                <Bounds fit clip observe margin={1.45}>
                  <Center>
                    <LoadedModel url={readyUrl} viewMode={viewMode} onLoaded={handleModelLoaded} />
                  </Center>
                </Bounds>
              </Suspense>
              <OrbitControls ref={controlsRef} makeDefault enableDamping minDistance={1.5} maxDistance={10} />
            </Canvas>
          </ViewerBoundary>
        ) : (
          <ViewportFallback job={job} onRetry={job && onRetry ? () => onRetry(job) : undefined} />
        )}

        {readyUrl && loadState === "loading" && (
          <div className="pointer-events-none absolute left-4 top-4 inline-flex items-center gap-2 rounded-full border border-studio-border bg-studio-panel/90 px-3 py-1.5 text-[11px] text-studio-muted shadow-panel backdrop-blur">
            <LoaderCircle size={13} className="animate-spin text-studio-accent" />
            Downloading and preparing GLB…
          </div>
        )}

        {readyUrl && (
          <div className="pointer-events-none absolute bottom-4 left-1/2 hidden -translate-x-1/2 items-center gap-4 rounded-full border border-studio-border bg-studio-panel/90 px-4 py-2 text-[11px] text-studio-muted shadow-panel backdrop-blur sm:flex">
            <span className="inline-flex items-center gap-1.5"><Rotate3D size={13} /> Drag to orbit</span>
            <span className="inline-flex items-center gap-1.5"><ZoomIn size={13} /> Scroll to zoom</span>
            <span className="inline-flex items-center gap-1.5"><ScanLine size={13} /> Right-drag to pan</span>
          </div>
        )}
      </div>
    </section>
  );
}

function LoadedModel({ url, viewMode, onLoaded }: { url: string; viewMode: ViewMode; onLoaded: () => void }) {
  const { scene } = useGLTF(url);
  const model = useMemo(() => cloneSceneWithMaterials(scene), [scene]);

  useEffect(() => {
    onLoaded();
  }, [onLoaded, model]);

  useEffect(() => {
    model.traverse((object) => {
      if (!(object instanceof Mesh)) return;
      const materials = Array.isArray(object.material) ? object.material : [object.material];
      materials.forEach((material) => {
        if ("wireframe" in material) {
          (material as Material & { wireframe: boolean }).wireframe = viewMode === "wireframe";
          material.needsUpdate = true;
        }
      });
    });
  }, [model, viewMode]);

  return <primitive object={model} />;
}

function cloneSceneWithMaterials(scene: Object3D): Object3D {
  const copy = scene.clone(true);
  copy.traverse((object) => {
    if (!(object instanceof Mesh)) return;
    object.material = Array.isArray(object.material)
      ? object.material.map((material) => material.clone())
      : object.material.clone();
  });
  return copy;
}

function ViewportFallback({ job, onRetry }: { job?: ModelJob; onRetry?: () => void }) {
  if (!job) {
    return (
      <div className="absolute inset-0 grid place-items-center p-8">
        <div className="max-w-sm text-center">
          <div className="relative mx-auto mb-6 grid size-24 place-items-center rounded-[28px] border border-studio-border bg-studio-panel shadow-panel">
            <Box size={39} strokeWidth={1.2} className="text-studio-accent" />
            <span className="absolute -right-2 -top-2 size-4 rounded-full border-4 border-studio-base bg-studio-accent" />
          </div>
          <p className="text-sm font-semibold">A blank stage, ready for an image</p>
          <p className="mt-2 text-sm leading-6 text-studio-muted">Add a reference image and generate a model. When the backend finishes, the validated GLB appears here.</p>
        </div>
      </div>
    );
  }

  if (job.status === "ready") {
    return (
      <div className="absolute inset-0 grid place-items-center p-8">
        <div className="max-w-md rounded-2xl border border-studio-warning/30 bg-studio-panel p-6 text-center shadow-panel">
          <div className="mx-auto mb-4 grid size-11 place-items-center rounded-xl bg-studio-warning/10 text-studio-warning"><Box size={21} /></div>
          <p className="font-medium">Model URL is missing</p>
          <p className="mt-2 text-sm leading-6 text-studio-muted">The backend reported a completed job without a validated GLB URL. No demo model is substituted.</p>
          {onRetry && (
            <button type="button" onClick={onRetry} className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-studio-border bg-studio-raised px-3 py-2 text-xs font-medium text-studio-text hover:bg-studio-accent/15">
              <Rotate3D size={13} />Retry
            </button>
          )}
        </div>
      </div>
    );
  }

  if (job.status === "failed") {
    return (
      <div className="absolute inset-0 grid place-items-center overflow-y-auto p-6 sm:p-8">
        <div className="max-w-md rounded-2xl border border-studio-danger/30 bg-studio-panel p-6 text-center shadow-panel">
          <div className="mx-auto mb-4 grid size-11 place-items-center rounded-xl bg-studio-danger/10 text-studio-danger"><CircleAlert size={21} /></div>
          <p className="font-medium">This job could not finish</p>
          {job.errorCode && (
            <span className="mt-2 inline-block rounded border border-studio-danger/30 bg-studio-danger/10 px-2 py-0.5 font-mono text-[11px] text-studio-danger">{job.errorCode}</span>
          )}
          <p className="mt-2 break-words text-sm leading-6 text-studio-muted">{job.error || "The provider did not return a model. No demo model is substituted."}</p>
          <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
            {onRetry && (
              <button type="button" onClick={onRetry} className="inline-flex items-center gap-1.5 rounded-lg bg-studio-accent px-3 py-2 text-xs font-semibold text-studio-base hover:bg-studio-accent-strong">
                <RefreshCw size={13} />Retry
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }

  const isQueued = job.status === "queued";
  return (
    <div className="absolute inset-0 grid place-items-center p-8">
      <div className="w-full max-w-sm rounded-2xl border border-studio-border bg-studio-panel/90 p-6 shadow-panel backdrop-blur">
        <div className="flex items-center gap-3">
          <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-studio-accent/10 text-studio-accent">
            <LoaderCircle size={18} className="animate-spin" />
          </div>
          <div>
            <p className="font-medium">{isQueued ? "Waiting for a worker" : "Generating your 3D model"}</p>
            <p className="mt-1 text-xs text-studio-muted">{isQueued ? "Your image is queued on the backend." : "The provider is processing the image…"}</p>
          </div>
        </div>
        <div className="mt-5 h-1.5 overflow-hidden rounded-full bg-studio-raised" role="progressbar" aria-label="Job progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={job.progress}>
          <div className="h-full rounded-full bg-studio-accent transition-all duration-500" style={{ width: `${Math.max(4, job.progress)}%` }} />
        </div>
        <div className="mt-2 flex justify-between text-[11px] text-studio-muted"><span>{isQueued ? "Queued" : "Processing"}</span><span>{job.progress}%</span></div>
      </div>
    </div>
  );
}

function SceneLoading() {
  return (
    <Html center>
      <div className="inline-flex items-center gap-2 whitespace-nowrap rounded-lg border border-studio-border bg-studio-panel px-3 py-2 text-xs text-studio-muted">
        <LoaderCircle size={13} className="animate-spin text-studio-accent" />
        Loading the GLB preview…
      </div>
    </Html>
  );
}

function ViewerError({ message, onRetry, onCheckJob }: { message: string; onRetry: () => void; onCheckJob?: () => void }) {
  const parsed = describeViewerError(message);
  return (
    <div className="absolute inset-0 grid place-items-center overflow-y-auto p-6 sm:p-8">
      <div className="max-w-md rounded-2xl border border-studio-danger/30 bg-studio-panel p-6 text-center shadow-panel">
        <div className="mx-auto mb-4 grid size-11 place-items-center rounded-xl bg-studio-danger/10 text-studio-danger"><CircleAlert size={21} /></div>
        <p className="font-medium">3D preview could not load</p>
        {parsed.code && (
          <span className="mt-2 inline-block rounded border border-studio-danger/30 bg-studio-danger/10 px-2 py-0.5 font-mono text-[11px] text-studio-danger">{parsed.code}</span>
        )}
        <p className="mt-2 text-sm leading-6 text-studio-muted">{parsed.text}</p>
        <p className="mt-2 break-all rounded-lg bg-studio-base px-2 py-1.5 font-mono text-[10px] leading-4 text-studio-muted/80">{message}</p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          <button type="button" onClick={onRetry} className="inline-flex items-center gap-1.5 rounded-lg bg-studio-accent px-3 py-2 text-xs font-semibold text-studio-base hover:bg-studio-accent-strong">
            <RefreshCw size={13} />Retry preview
          </button>
          {onCheckJob && (
            <button type="button" onClick={onCheckJob} className="inline-flex items-center gap-1.5 rounded-lg border border-studio-border bg-studio-raised px-3 py-2 text-xs font-medium text-studio-text hover:bg-studio-accent/15">
              Check job status
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function describeViewerError(message: string): { code?: string; text: string } {
  const codeMatch = /\(([A-Z][A-Z0-9_]{2,})\)/.exec(message);
  if (/\b409\b/.test(message)) {
    return {
      code: codeMatch?.[1] ?? "HTTP_409",
      text: "The backend has no downloadable GLB for this job yet. The job may have failed, been purged, or its cache is missing. No demo model is substituted.",
    };
  }
  if (/failed to fetch|networkerror|load failed|fetch/i.test(message)) {
    return {
      code: "NETWORK_ERROR",
      text: "The model host could not be reached. Check that the backend is running and allows browser downloads.",
    };
  }
  return {
    code: codeMatch?.[1],
    text: message || "Check that this browser supports WebGL and the provider returned a valid GLB URL.",
  };
}

interface ViewerBoundaryProps {
  children: ReactNode;
  onError?: () => void;
  renderFallback: (message: string) => ReactNode;
}

interface ViewerBoundaryState {
  message?: string;
}

class ViewerBoundary extends Component<ViewerBoundaryProps, ViewerBoundaryState> {
  state: ViewerBoundaryState = {};

  static getDerivedStateFromError(error: unknown): ViewerBoundaryState {
    return { message: error instanceof Error ? error.message : "Unknown viewer error" };
  }

  componentDidCatch(error: Error, _info: ErrorInfo) {
    // Do not log prompt or uploaded file content; surface only the viewer error.
    void error;
    this.props.onError?.();
  }

  render() {
    return this.state.message ? this.props.renderFallback(this.state.message) : this.props.children;
  }
}
