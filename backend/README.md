# 3D generation backend proxy

FastAPI proxy for the `meshy-replica` HTTP provider. It keeps external provider configuration and credentials on the server and exposes only validated generation job routes.

## Install

```sh
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## Run

Native Linux or desktop:

```sh
cd agent-video-toolkit
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

Termux with PRoot-Distro Debian:

```sh
cd ~/agent-video-toolkit
bash backend/run-proot.sh
```

The PRoot script installs Python 3.11 and an isolated `.venv-proot`, then starts the same FastAPI app on `127.0.0.1:8000`.

The local adapter advances jobs through `queued`, `processing` and `ready`, then exposes the committed demo GLB through `/api/jobs/{job_id}/model.glb`.

## Environment

- `ALLOWED_ORIGINS`: comma-separated browser origins. No `VITE_*` variables belong here.
- `SAMPLE_GLB_PATH`: optional local fallback GLB path.
- `EXTERNAL_3D_API_URL`: future external provider endpoint.
- `EXTERNAL_3D_API_KEY`: future server-only provider credential. Never expose this to frontend code.

## Try it

```sh
curl -i -X POST http://127.0.0.1:8000/api/jobs \
  -H 'Content-Type: application/json' \
  -d '{"mode":"text-to-3d","prompt":"A small faceted crystal","quality":"standard","style":"stylized"}'

curl -i http://127.0.0.1:8000/api/jobs/JOB_ID
```

The returned job's `asset.glb_url` points to the binary model endpoint.
