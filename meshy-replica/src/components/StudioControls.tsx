import { useRef, useState, type ChangeEvent, type DragEvent, type FormEvent, type ReactNode } from "react";
import { ImagePlus, Sparkles, Upload, X } from "lucide-react";
import type {
  GenerationInput,
  GenerationMode,
  QualityPreset,
  StylePreset,
} from "../providers/ModelProvider";

const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

interface StudioControlsProps {
  isSubmitting: boolean;
  onGenerate: (input: GenerationInput) => Promise<void>;
  defaultMode?: GenerationMode;
}

export function StudioControls({ isSubmitting, onGenerate, defaultMode = "text" }: StudioControlsProps) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<GenerationMode>(defaultMode);
  const [prompt, setPrompt] = useState("");
  const [quality, setQuality] = useState<QualityPreset>("standard");
  const [style, setStyle] = useState<StylePreset>("stylized");
  const [imageFile, setImageFile] = useState<File>();
  const [imageThumbnail, setImageThumbnail] = useState<string>();
  const [validationError, setValidationError] = useState("");
  const [isDragging, setIsDragging] = useState(false);

  async function acceptFile(file?: File) {
    if (!file) return;
    if (!IMAGE_TYPES.has(file.type)) {
      setImageFile(undefined);
      setImageThumbnail(undefined);
      setValidationError("Use a PNG, JPEG or WebP image.");
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setImageFile(undefined);
      setImageThumbnail(undefined);
      setValidationError("This image is over the 10 MB limit. Choose a smaller file.");
      return;
    }

    setValidationError("");
    try {
      const thumbnail = await createThumbnail(file);
      setImageFile(file);
      setImageThumbnail(thumbnail);
    } catch {
      setImageFile(undefined);
      setImageThumbnail(undefined);
      setValidationError("The image could not be opened. Try another image file.");
    }
  }

  function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    void acceptFile(event.currentTarget.files?.[0]);
    event.currentTarget.value = "";
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
    void acceptFile(event.dataTransfer.files?.[0]);
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidationError("");
    if (mode === "text" && prompt.trim().length < 4) {
      setValidationError("Add a short description before generating.");
      return;
    }
    if (mode === "image" && !imageFile) {
      setValidationError("Choose a reference image before generating.");
      return;
    }

    await onGenerate({
      mode,
      prompt: prompt.trim(),
      quality,
      style,
      imageFile,
      imageName: imageFile?.name,
      imageThumbnail,
    });
  }

  function clearImage() {
    setImageFile(undefined);
    setImageThumbnail(undefined);
    setValidationError("");
  }

  return (
    <aside className="flex min-h-0 flex-col border-b border-studio-border bg-studio-panel lg:border-b-0 lg:border-r">
      <div className="flex items-center justify-between border-b border-studio-border px-5 py-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-studio-muted">Creation setup</p>
          <h1 className="mt-1 text-lg font-semibold">New model</h1>
        </div>
        <span className="rounded-full border border-studio-border bg-studio-raised px-2.5 py-1 text-[11px] text-studio-muted">DEMO WORKSPACE</span>
      </div>

      <form className="studio-scrollbar flex-1 space-y-6 overflow-y-auto p-5" onSubmit={onSubmit}>
        <section aria-labelledby="mode-heading">
          <div className="mb-3 flex items-center justify-between">
            <h2 id="mode-heading" className="text-sm font-medium">Start from</h2>
            <span className="text-xs text-studio-muted">Pick a source</span>
          </div>
          <div className="grid grid-cols-2 gap-2 rounded-xl border border-studio-border bg-studio-base p-1">
            <ModeButton mode="text" activeMode={mode} onSelect={setMode} icon={<Sparkles size={15} />} label="Text prompt" />
            <ModeButton mode="image" activeMode={mode} onSelect={setMode} icon={<ImagePlus size={15} />} label="Image input" />
          </div>
        </section>

        {mode === "image" && (
          <section aria-labelledby="image-heading">
            <div className="mb-3 flex items-center justify-between">
              <h2 id="image-heading" className="text-sm font-medium">Reference image</h2>
              <span className="text-xs text-studio-muted">PNG, JPG, WebP · up to 10 MB</span>
            </div>
            <input
              ref={fileInput}
              className="sr-only"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              aria-label="Choose a reference image"
              onChange={onFileChange}
            />
            {imageThumbnail ? (
              <div className="relative overflow-hidden rounded-xl border border-studio-border bg-studio-base">
                <img src={imageThumbnail} alt={`Selected reference: ${imageFile?.name ?? "image"}`} className="h-44 w-full object-contain p-2" />
                <div className="flex items-center justify-between border-t border-studio-border px-3 py-2.5">
                  <span className="max-w-[80%] truncate text-xs text-studio-muted">{imageFile?.name}</span>
                  <button type="button" className="rounded-lg p-1.5 text-studio-muted hover:bg-studio-raised hover:text-studio-text" onClick={clearImage} aria-label="Remove selected image">
                    <X size={15} />
                  </button>
                </div>
              </div>
            ) : (
              <div
                className="drop-target rounded-xl border border-dashed border-studio-border bg-studio-base px-4 py-6 text-center"
                data-dragging={isDragging}
                onDragOver={(event) => { event.preventDefault(); setIsDragging(true); }}
                onDragLeave={() => setIsDragging(false)}
                onDrop={onDrop}
              >
                <div className="mx-auto mb-3 grid size-10 place-items-center rounded-xl bg-studio-raised text-studio-accent"><Upload size={18} /></div>
                <p className="text-sm font-medium">Drop an image to begin</p>
                <p className="mt-1 text-xs text-studio-muted">A clean, front-facing view works best.</p>
                <button type="button" className="mt-4 rounded-lg border border-studio-border px-3 py-2 text-xs font-medium text-studio-text hover:bg-studio-raised" onClick={() => fileInput.current?.click()}>
                  Browse files
                </button>
              </div>
            )}
          </section>
        )}

        <section aria-labelledby="prompt-heading">
          <div className="mb-3 flex items-center justify-between">
            <h2 id="prompt-heading" className="text-sm font-medium">{mode === "image" ? "Extra direction" : "Describe your model"}</h2>
            <span className="text-xs text-studio-muted">{mode === "image" ? "Optional" : "Required"}</span>
          </div>
          <label className="sr-only" htmlFor="model-prompt">Model description</label>
          <textarea
            id="model-prompt"
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            rows={5}
            maxLength={700}
            placeholder={mode === "image"
              ? "Add details such as materials, mood, or shape changes…"
              : "A small ceramic lantern with cutout patterns and a rounded handle…"}
            className="w-full resize-y rounded-xl border border-studio-border bg-studio-base px-3.5 py-3 text-sm leading-6 text-studio-text placeholder:text-studio-muted/70 focus:border-studio-accent/70 focus:outline-none"
          />
          <div className="mt-1.5 flex justify-end text-[11px] text-studio-muted">{prompt.length}/700</div>
        </section>

        <section className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="quality" className="mb-2 block text-sm font-medium">Detail level</label>
            <select id="quality" value={quality} onChange={(event) => setQuality(event.target.value as QualityPreset)} className="w-full rounded-lg border border-studio-border bg-studio-base px-3 py-2.5 text-sm focus:border-studio-accent/70 focus:outline-none">
              <option value="draft">Draft</option>
              <option value="standard">Balanced</option>
              <option value="high">High detail</option>
            </select>
          </div>
          <div>
            <label htmlFor="style" className="mb-2 block text-sm font-medium">Visual style</label>
            <select id="style" value={style} onChange={(event) => setStyle(event.target.value as StylePreset)} className="w-full rounded-lg border border-studio-border bg-studio-base px-3 py-2.5 text-sm focus:border-studio-accent/70 focus:outline-none">
              <option value="stylized">Stylized</option>
              <option value="realistic">Realistic</option>
              <option value="low-poly">Low-poly</option>
            </select>
          </div>
        </section>

        <div aria-live="polite" className="min-h-5 text-xs text-studio-danger">{validationError}</div>
        <button
          type="submit"
          disabled={isSubmitting}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-studio-accent px-4 py-3.5 text-sm font-semibold text-studio-base transition hover:bg-studio-accent-strong disabled:cursor-wait disabled:opacity-60"
        >
          <Sparkles size={16} />
          {isSubmitting ? "Adding to queue…" : "Generate concept"}
        </button>
        <p className="text-center text-[11px] leading-5 text-studio-muted">Demo runs use a local sample model. Image files are sent only when an HTTP provider is configured.</p>
      </form>
    </aside>
  );
}

function ModeButton({
  mode,
  activeMode,
  onSelect,
  icon,
  label,
}: {
  mode: GenerationMode;
  activeMode: GenerationMode;
  onSelect: (mode: GenerationMode) => void;
  icon: ReactNode;
  label: string;
}) {
  const active = mode === activeMode;
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={() => onSelect(mode)}
      className={`flex items-center justify-center gap-2 rounded-lg px-2 py-2.5 text-xs font-medium transition ${active ? "bg-studio-raised text-studio-text shadow-panel" : "text-studio-muted hover:text-studio-text"}`}
    >
      {icon}{label}
    </button>
  );
}

function createThumbnail(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const objectUrl = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => {
      URL.revokeObjectURL(objectUrl);
      const scale = Math.min(1, 320 / Math.max(image.naturalWidth, image.naturalHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
      const context = canvas.getContext("2d");
      if (!context) {
        reject(new Error("Canvas is unavailable"));
        return;
      }
      context.drawImage(image, 0, 0, canvas.width, canvas.height);
      resolve(canvas.toDataURL("image/jpeg", 0.72));
    };
    image.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      reject(new Error("Image decode failed"));
    };
    image.src = objectUrl;
  });
}
