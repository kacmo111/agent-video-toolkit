# 3D generation backend proxy

FastAPI proxy for the `meshy-replica` HTTP provider. It keeps external provider configuration and credentials on the server and exposes validated image-to-3D and text-to-3D job routes.

## Install

```sh
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## Run

Native Linux or desktop (loads `backend/.env` without printing secrets):

```sh
cd agent-video-toolkit
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000 --env-file backend/.env
```

Termux with PRoot-Distro Debian:

```sh
cd ~/agent-video-toolkit
bash backend/run-proot.sh
```

The PRoot script installs Python 3.11 and an isolated `.venv-proot`, then starts the same FastAPI app on `127.0.0.1:8000` with `--env-file backend/.env` when that file exists.

The `sample` adapter supports both modes: it advances jobs through `queued`, `processing` and `ready`, then exposes a validated copy of the demo GLB through `/api/jobs/{job_id}/model.glb`. The `tripo` adapter supports `text-to-3d` (`text_to_model`) and `image-to-3d` (`image_to_model`) with the same `TRIPO_*` error codes. Remote providers never silently substitute the demo GLB on failure; the Gradio adapter remains image-only and returns `UNSUPPORTED_MODE` for text jobs.

## Environment

- `UPSTREAM_3D_PROVIDER`: `sample` (default), `tripo`, `gradio`, or `http`. Unknown values fail at startup.
- `ALLOWED_ORIGINS`: comma-separated browser origins. No `VITE_*` variables belong here.
- `SAMPLE_GLB_PATH`: optional demo GLB path for the `sample` provider.
- `TRIPO_API_KEY`, `TRIPO_API_BASE_URL`, `TRIPO_TIMEOUT_S`: server-only Tripo settings for `UPSTREAM_3D_PROVIDER=tripo`.
- `HF_SPACE_ID`, `HF_TOKEN`, `HF_TIMEOUT_SEC`: server-only Gradio settings for `UPSTREAM_3D_PROVIDER=gradio`.
- `HF_FALLBACK_TO_SAMPLE`: `0` by default; set `1` only if an explicit demo fallback is wanted for Gradio.
- `UPSTREAM_3D_API_URL`, `UPSTREAM_3D_API_KEY`: server-only settings for the generic `http` adapter.

## Generation API

Text-to-3D (`prompt` is required, at most 700 characters):

```sh
curl -i -X POST http://127.0.0.1:8000/api/jobs \
  -H "Content-Type: application/json" \
  -d '{"mode":"text","prompt":"A small faceted crystal","quality":"standard","style":"stylized"}'
```

Image-to-3D (`image` is required):

```sh
curl -i -X POST http://127.0.0.1:8000/api/jobs \
  -F mode=image \
  -F prompt="A small faceted crystal" \
  -F quality=standard \
  -F style=stylized \
  -F image=@reference.png

curl -i http://127.0.0.1:8000/api/jobs/JOB_ID
curl -i http://127.0.0.1:8000/api/jobs/JOB_ID/model.glb
```

Both modes share `queued -> processing -> ready/failed` state, `409` before completion, and the same purge route. Empty text prompts are rejected with `422`; Tripo also reports `TRIPO_MISSING_PROMPT` / `TRIPO_INVALID_PROMPT` if a provider call bypasses request validation.

`GET /api/jobs/{job_id}/model.glb` returns `409` while a job is queued, processing, or failed, and never falls back to `demo.glb`. GLB files are validated for the `glTF` header and non-zero size, written through a temporary `.part` file and atomically renamed; stray `.part` files are cleaned on failure or purge.

## Purge a job and its cache

```sh
curl -i -X DELETE http://127.0.0.1:8000/api/jobs/JOB_ID/purge
```

Returns `204 No Content`, cancels an active task when needed, removes only that job's cache files inside `backend/cache/`, and removes the in-memory job record. `DELETE /api/jobs/{job_id}` still cancels a job while keeping its record.
