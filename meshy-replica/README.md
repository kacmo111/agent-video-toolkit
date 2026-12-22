# FormaLab Studio MVP

A clean-room React workspace for image-to-3D and text-to-3D generation. The default provider is the HTTP backend adapter; an explicit local mock provider remains available for offline UI demos. Job history is persisted in localStorage and never stores uploaded image pixels.

## Run

```sh
npm install
cp .env.example .env
npm run dev
```

Create a production build with `npm run build`, then preview it with `npm run preview`.

The backend must be running for the HTTP provider, for example:

```sh
cd ..
bash backend/run-proot.sh
```

## Provider switch

`VITE_MODEL_PROVIDER` defaults to `http`. Set `VITE_MODEL_PROVIDER=mock` only for an explicit local demo without a backend. The HTTP adapter calls:

- `GET /api/health` for the connection status badge,
- `POST /api/jobs` with JSON for text-to-3D jobs and multipart form data for image-to-3D jobs,
- `GET /api/jobs/:id` for polling,
- `DELETE /api/jobs/:id` to cancel a queued or processing job,
- `DELETE /api/jobs/:id/purge` to delete a job and its cached GLB,
- `GET /api/jobs/:id/model.glb` for the preview and download.

The configured base may be the server origin or a URL ending in `/api`. Clients never fall back to a demo GLB when a job is `failed` or the model endpoint returns `409`; the UI shows the backend `error_code` with a retry action instead.

`VITE_API_BASE_URL` is a public browser setting, not a secret. Do not put API keys or private credentials in any `VITE_*` variable; keep secrets on your backend.

## Generation modes

The setup panel has an `Image` / `Text` switch above the form:

- **Image** sends a PNG, JPEG or WebP reference image as multipart form data.
- **Text** sends a required prompt as JSON. Text jobs can be retried from history even after a reload because the prompt is stored with the job; image retries require selecting the source file again.

## Preview and jobs

- **Preview stage** supports camera reset, `Solid` / `Wireframe` shading, a loading state, GLB download, and responsive layout on mobile. If the backend is unreachable, a clear banner appears with a retry-connection button.
- **Recent jobs** supports selection, per-job deletion (including backend cache purge), `Queued` / `Processing` / `Ready` / `Failed` badges, cancel, download, and retry for both modes.
- A new job immediately clears the previous model from the preview; failed jobs show `error_code` plus retry.

## Demo asset

The mock provider still looks for `/samples/demo.glb`. That sample is used only when `VITE_MODEL_PROVIDER=mock` is explicitly selected; the HTTP provider never substitutes it.

## Upload limits

Image input accepts PNG, JPEG and WebP files up to 10 MB. The image and its thumbnail remain in memory for the current page only; job history stores only the source filename and does not persist image pixels. The source image is sent only to the configured backend.
