import asyncio
import base64
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from .config import get_settings
from .job_store import JobStore
from .models import CreateJobRequest, GenerationJob, JobStatus
from .provider import ProviderJobState, build_provider_adapter


REPO_ROOT = Path(__file__).resolve().parent.parent.parent
settings = get_settings()
provider = build_provider_adapter(REPO_ROOT)
cache_dir = REPO_ROOT / "backend" / "cache"
jobs = JobStore(REPO_ROOT, cache_dir, provider)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.jobs = jobs
    yield


app = FastAPI(title="3D Generation Proxy", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)


@app.exception_handler(HTTPException)
async def http_error_handler(request: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


MAX_IMAGE_UPLOAD_BYTES = 10 * 1024 * 1024


@app.post("/api/jobs", response_model=GenerationJob, status_code=status.HTTP_202_ACCEPTED)
async def create_job(http_request: Request) -> GenerationJob:
    payload = await parse_job_request(http_request)
    if payload.mode.value == "image-to-3d" and not payload.image_base64:
        raise HTTPException(status_code=422, detail="image_base64 is required for image-to-3d")
    if payload.mode.value == "text-to-3d" and not payload.prompt:
        raise HTTPException(status_code=422, detail="prompt is required for text-to-3d")

    job = jobs.create(payload)
    state = await provider.submit(job.id, {
        "id": job.id,
        "mode": payload.mode.value,
        "prompt": payload.prompt,
        "quality": payload.quality,
        "style": payload.style,
        "image_base64": payload.image_base64,
    })
    jobs.set_provider_state(job.id, state)
    task = asyncio.create_task(process_job(job.id))
    jobs.set_task(job.id, task)
    return with_model_url(jobs.get(job.id) or job, http_request)


async def parse_job_request(http_request: Request) -> CreateJobRequest:
    content_type = http_request.headers.get("content-type", "").lower()
    if content_type.startswith(("multipart/form-data", "application/x-www-form-urlencoded")):
        try:
            form = await http_request.form()
        except Exception as exc:
            raise HTTPException(status_code=422, detail="Invalid form body") from exc

        data: dict[str, object] = {}
        for key in ("mode", "prompt", "quality", "style"):
            value = form.get(key)
            if isinstance(value, str):
                data[key] = value

        upload = form.get("image")
        if upload is not None and hasattr(upload, "read"):
            raw = await upload.read(MAX_IMAGE_UPLOAD_BYTES + 1)
            if len(raw) > MAX_IMAGE_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="image must be at most 10 MB")
            if raw:
                data["image_base64"] = base64.b64encode(raw).decode("ascii")
        elif isinstance(upload, str) and upload:
            data["image_base64"] = upload

        try:
            return CreateJobRequest.model_validate(data)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        raw_payload = await http_request.json()
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid JSON body") from exc
    if not isinstance(raw_payload, dict):
        raise HTTPException(status_code=422, detail="Job request must be a JSON object")
    try:
        return CreateJobRequest.model_validate(raw_payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def with_model_url(job: GenerationJob, http_request: Request) -> GenerationJob:
    model_url = None
    if job.status == JobStatus.READY and job.asset is not None:
        model_url = f"{str(http_request.base_url).rstrip('/')}{job.asset.glb_url}"
    return job.model_copy(update={"modelUrl": model_url})


async def process_job(job_id: str) -> None:
    while True:
        current = jobs.get(job_id)
        state = jobs.provider_state(job_id)
        if current is None or state is None:
            return
        if current.status in (JobStatus.CANCELLED, JobStatus.FAILED, JobStatus.READY):
            return

        state = await provider.poll(job_id, state)

        if state.status == "ready":
            try:
                glb_path = await provider.ensure_glb(job_id, state, jobs.cache_dir())
                if not glb_path.is_file() or glb_path.stat().st_size <= 0:
                    raise ValueError("GLB cache file is empty")
                with glb_path.open("rb") as glb_file:
                    if glb_file.read(4) != b"glTF":
                        raise ValueError("GLB cache file failed glTF magic validation")
            except (OSError, ValueError, RuntimeError) as exc:
                state = ProviderJobState(
                    status="failed",
                    progress=0,
                    remote_id=state.remote_id,
                    remote_glb_url=None,
                    error_code="GLB_DOWNLOAD_FAILED",
                    error_message=str(exc),
                )

        jobs.set_provider_state(job_id, state)

        if state.status in {"ready", "failed", "cancelled"}:
            if state.status == "ready":
                try:
                    glb_path = await provider.ensure_glb(job_id, state, jobs.cache_dir())
                    if not glb_path.is_file() or glb_path.stat().st_size <= 0:
                        raise ValueError("GLB cache file is empty")
                    with glb_path.open("rb") as glb_file:
                        if glb_file.read(4) != b"glTF":
                            raise ValueError("GLB cache file failed glTF magic validation")
                    glb_path.parent.mkdir(parents=True, exist_ok=True)
                except (OSError, ValueError, RuntimeError) as exc:
                    jobs.set_provider_state(job_id, ProviderJobState(
                        status="failed",
                        progress=0,
                        remote_id=state.remote_id,
                        remote_glb_url=None,
                        error_code="GLB_DOWNLOAD_FAILED",
                        error_message=str(exc),
                    ))
            return

        await asyncio.sleep(1.0)


@app.get("/api/jobs/{job_id}", response_model=GenerationJob)
async def get_job(job_id: str, http_request: Request) -> GenerationJob:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    state = jobs.provider_state(job_id)
    if state and job.status not in (JobStatus.CANCELLED, JobStatus.FAILED, JobStatus.READY):
        state = await provider.poll(job_id, state)

        if state.status == "ready":
            try:
                glb_path = await provider.ensure_glb(job_id, state, jobs.cache_dir())
                if not glb_path.is_file() or glb_path.stat().st_size <= 0:
                    raise ValueError("GLB cache file is empty")
                with glb_path.open("rb") as glb_file:
                    if glb_file.read(4) != b"glTF":
                        raise ValueError("GLB cache file failed glTF magic validation")
            except (OSError, ValueError, RuntimeError) as exc:
                state = ProviderJobState(
                    status="failed",
                    progress=0,
                    remote_id=state.remote_id,
                    remote_glb_url=None,
                    error_code="GLB_DOWNLOAD_FAILED",
                    error_message=str(exc),
                )

        job = jobs.set_provider_state(job_id, state) or job

        if state.status == "ready":
            try:
                glb_path = await provider.ensure_glb(job_id, state, jobs.cache_dir())
                if not glb_path.is_file() or glb_path.stat().st_size <= 0:
                    raise ValueError("GLB cache file is empty")
                with glb_path.open("rb") as glb_file:
                    if glb_file.read(4) != b"glTF":
                        raise ValueError("GLB cache file failed glTF magic validation")
            except (OSError, ValueError, RuntimeError) as exc:
                job = jobs.set_provider_state(job_id, ProviderJobState(
                    status="failed",
                    progress=0,
                    remote_id=state.remote_id,
                    remote_glb_url=None,
                    error_code="GLB_DOWNLOAD_FAILED",
                    error_message=str(exc),
                )) or job

    return with_model_url(job, http_request)


@app.delete("/api/jobs/{job_id}", response_model=GenerationJob)
async def cancel_job(job_id: str, http_request: Request) -> GenerationJob:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    state = jobs.provider_state(job_id)
    if state:
        state = await provider.cancel(job_id, state)
        job = jobs.set_provider_state(job_id, state) or job
    else:
        job = jobs.cancel(job_id) or job

    return with_model_url(job, http_request)


@app.delete("/api/jobs/{job_id}/purge", status_code=status.HTTP_204_NO_CONTENT)
async def purge_job(job_id: str) -> Response:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    state = jobs.provider_state(job_id)
    if state and job.status not in (JobStatus.READY, JobStatus.FAILED, JobStatus.CANCELLED):
        try:
            await provider.cancel(job_id, state)
        except Exception:
            pass

    jobs.delete(job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/jobs/{job_id}/model.glb")
async def get_model(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status != JobStatus.READY:
        if job.status == JobStatus.FAILED:
            code = job.error_code or "JOB_FAILED"
            raise HTTPException(status_code=409, detail=f"Model is unavailable; job failed ({code}).")
        raise HTTPException(status_code=409, detail=f"Model is not ready (job status: {job.status.value}).")

    state = jobs.provider_state(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Provider state not found")

    try:
        path = await provider.ensure_glb(job_id, state, jobs.cache_dir())
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=f"GLB unavailable: {exc}") from exc

    if not path.is_file() or path.stat().st_size <= 0:
        raise HTTPException(status_code=404, detail="GLB not found")
    try:
        with path.open("rb") as glb_file:
            if glb_file.read(4) != b"glTF":
                raise HTTPException(status_code=502, detail="GLB cache failed glTF validation")
    except OSError as exc:
        raise HTTPException(status_code=404, detail="GLB not readable") from exc

    return FileResponse(
        path,
        media_type="model/gltf-binary",
        filename="generated-model.glb",
        headers={"Cache-Control": "private, no-store"},
    )


@app.get("/health")
@app.get("/api/health", include_in_schema=False)
async def health() -> dict[str, str]:
    return {"status": "ok"}
