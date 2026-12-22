import { Component, Suspense, useEffect, useMemo, useRef, useState, type ComponentRef, type ErrorInfo, type ReactNode } from "react";
import { Canvas } from "@react-three/fiber";
import { Bounds, Center, Grid, Html, OrbitControls, useGLTF } from "@react-three/drei";
import { Box, Expand, Rotate3D, ScanLine, ZoomIn } from "lucide-react";
import { Mesh, type Material, type Object3D } from "three";
import type { ModelJob } from "../providers/ModelProvider";

interface ModelViewportProps {
  job?: ModelJob;
}

type ViewMode = "solid" | "wireframe";

export function ModelViewport({ job }: ModelViewportProps) {
  const [viewMode, setViewMode] = useState<ViewMode>("solid");
  const controlsRef = useRef<ComponentRef<typeof OrbitControls>>(null);
  const readyUrl = job?.status === "ready" ? job.modelUrl : undefined;

  useEffect(() => setViewMode("solid"), [readyUrl]);

  return (
    <section className="flex min-h-[420px] min-w-0 flex-1 flex-col bg-studio-base lg:min-h-0" aria-label="3D model viewport">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-studio-border px-4 py-3 sm:px-6">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-sm font-medium">
            <span className="size-2 rounded-full bg-studio-accent" />
            Preview stage
          </div>
          <p className="mt-1 max-w-[42ch] truncate text-xs text-studio-muted">
            {job ? job.prompt || job.imageName || "Image-based concept" : "Your generated asset will appear here"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-lg border border-studio-border bg-studio-panel p-1" role="group" aria-label="Model shading mode">
            <button type="button" aria-pressed={viewMode === "solid"} disabled={!readyUrl} onClick={() => setViewMode("solid")} className={`rounded-md px-2.5 py-1.5 text-xs transition disabled:cursor-not-allowed disabled:opacity-40 ${viewMode === "solid" ? "bg-studio-raised text-studio-text" : "text-studio-muted hover:text-studio-text"}`}>Solid</button>
            <button type="button" aria-pressed={viewMode === "wireframe"} disabled={!readyUrl} onClick={() => setViewMode("wireframe")} className={`rounded-md px-2.5 py-1.5 text-xs transition disabled:cursor-not-allowed disabled:opacity-40 ${viewMode === "wireframe" ? "bg-studio-raised text-studio-text" : "text-studio-muted hover:text-studio-text"}`}>Wireframe</button>
          </div>
          <button type="button" className="hidden rounded-lg border border-studio-border p-2 text-studio-muted hover:bg-studio-raised hover:text-studio-text sm:inline-flex disabled:cursor-not-allowed disabled:opacity-40" aria-label="Reset 3D view" title="Reset view" disabled={!readyUrl} onClick={() => controlsRef.current?.reset()}>
            <Expand size={15} />
          </button>
        </div>
      </div>

      <div className="model-canvas relative min-h-[350px] flex-1 overflow-hidden sm:min-h-[440px] lg:min-h-0">
        {readyUrl ? (
          <ViewerBoundary key={job?.id} fallback={<ViewerError />}>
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
                    <LoadedModel url={readyUrl} viewMode={viewMode} />
                  </Center>
                </Bounds>
              </Suspense>
              <OrbitControls ref={controlsRef} makeDefault enableDamping minDistance={1.5} maxDistance={10} />
            </Canvas>
          </ViewerBoundary>
        ) : (
          <ViewportFallback job={job} />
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

function LoadedModel({ url, viewMode }: { url: string; viewMode: ViewMode }) {
  const { scene } = useGLTF(url);
  const model = useMemo(() => cloneSceneWithMaterials(scene), [scene]);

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

function ViewportFallback({ job }: { job?: ModelJob }) {
  if (!job) {
    return (
      <div className="absolute inset-0 grid place-items-center p-8">
        <div className="max-w-sm text-center">
          <div className="relative mx-auto mb-6 grid size-24 place-items-center rounded-[28px] border border-studio-border bg-studio-panel shadow-panel">
            <Box size={39} strokeWidth={1.2} className="text-studio-accent" />
            <span className="absolute -right-2 -top-2 size-4 rounded-full border-4 border-studio-base bg-studio-accent" />
          </div>
          <p className="text-sm font-semibold">A blank stage, ready for an idea</p>
          <p className="mt-2 text-sm leading-6 text-studio-muted">Describe a shape or add a reference image. Your local demo model will appear when the job finishes.</p>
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
          <p className="mt-2 text-sm leading-6 text-studio-muted">The provider reported a completed job without a GLB URL. Return a modelUrl field to display and download the result.</p>
        </div>
      </div>
    );
  }

  if (job.status === "failed") {
    return (
      <div className="absolute inset-0 grid place-items-center p-8">
        <div className="max-w-md rounded-2xl border border-studio-danger/30 bg-studio-panel p-6 text-center shadow-panel">
          <div className="mx-auto mb-4 grid size-11 place-items-center rounded-xl bg-studio-danger/10 text-studio-danger"><Box size={21} /></div>
          <p className="font-medium">This job could not finish</p>
          <p className="mt-2 text-sm leading-6 text-studio-muted">{job.error || "The provider did not return a model. Review the job details and try again."}</p>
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
            <SparklePulse />
          </div>
          <div>
            <p className="font-medium">{isQueued ? "Waiting for a worker" : "Building your concept"}</p>
            <p className="mt-1 text-xs text-studio-muted">{isQueued ? "Your request is in the local queue." : "Preparing a preview asset…"}</p>
          </div>
        </div>
        <div className="mt-5 h-1.5 overflow-hidden rounded-full bg-studio-raised" role="progressbar" aria-label="Job progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={job.progress}>
          <div className="h-full rounded-full bg-studio-accent transition-all duration-500" style={{ width: `${job.progress}%` }} />
        </div>
        <div className="mt-2 flex justify-between text-[11px] text-studio-muted"><span>{isQueued ? "Queued" : "Processing"}</span><span>{job.progress}%</span></div>
      </div>
    </div>
  );
}

function SparklePulse() {
  return <Rotate3D size={18} className="animate-pulse" />;
}

function SceneLoading() {
  return <Html center><div className="rounded-lg border border-studio-border bg-studio-panel px-3 py-2 text-xs text-studio-muted">Loading the GLB preview…</div></Html>;
}

function ViewerError() {
  return (
    <div className="absolute inset-0 grid place-items-center p-8">
      <div className="max-w-sm rounded-xl border border-studio-danger/30 bg-studio-panel p-5 text-center">
        <p className="font-medium">3D preview could not start</p>
        <p className="mt-2 text-sm text-studio-muted">Check that this browser supports WebGL, the provider returned a valid GLB URL, and remote model hosts allow CORS.</p>
      </div>
    </div>
  );
}

interface ViewerBoundaryProps {
  children: ReactNode;
  fallback: ReactNode;
}

interface ViewerBoundaryState {
  hasError: boolean;
}

class ViewerBoundary extends Component<ViewerBoundaryProps, ViewerBoundaryState> {
  state: ViewerBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ViewerBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // The fallback is intentionally local; do not log prompt or uploaded file content.
  }

  render() {
    return this.state.hasError ? this.props.fallback : this.props.children;
  }
}
