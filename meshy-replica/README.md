# FormaLab Studio MVP

A clean-room React workspace for prompt-to-3D and image-to-3D concepts. It uses a local mock provider by default, persists job history in localStorage and includes an original, locally generated GLB sample.

## Run

```sh
npm install
cp .env.example .env
npm run dev
```

Create a production build with `npm run build`, then preview it with `npm run preview`.

## Provider switch

Edit **`src/providers/index.ts`** to change the default provider selection. Set `VITE_MODEL_PROVIDER=mock` for the local demo or `VITE_MODEL_PROVIDER=http` to use the HTTP adapter. The HTTP adapter calls `POST /api/jobs`, `GET /api/jobs/:id`, and `DELETE /api/jobs/:id` relative to the configured API base URL; that base may be the server origin or a URL ending in `/api`. Requests use JSON for text generation and multipart form data for image generation. Responses should include `id` and `status`, and may include `createdAt`, `progress`, `modelUrl`, `error`, and other job metadata.

`VITE_API_BASE_URL` is a public browser setting, not a secret. Do not put API keys or private credentials in any `VITE_*` variable; keep secrets on your backend.

## Demo asset

The mock provider looks for `/samples/demo.glb`. The included sample is a small, original low-poly crystal generated for this demo. If it is removed, jobs end with an explicit missing-sample error instead of appearing to succeed.

## Upload limits

Image input accepts PNG, JPEG and WebP files up to 10 MB. The image and its thumbnail remain in memory for the current page only; job history stores only the source filename and does not persist image pixels. The source image is sent only to the selected provider.
