import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from .config import get_settings
from .job_store import JobStore
from .models import CreateJobRequest, GenerationJob, JobStatus



settings = get_settings()
sample_glb = settings.sample_glb_path
jobs = JobStore(sample_glb)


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


@app.post("/api/jobs", response_model=GenerationJob, status_code=status.HTTP_202_ACCEPTED)
async def create_job(request: CreateJobRequest) -> GenerationJob:
    if request.mode.value == "image-to-3d" and not request.image_base64:
        raise HTTPException(status_code=422, detail="image_base64 is required for image-to-3d")

    job = jobs.create(request)
    task = asyncio.create_task(process_job(job.id))
    jobs.set_task(job.id, task)
    return job


async def process_job(job_id: str) -> None:
    jobs.update(job_id, status=JobStatus.PROCESSING, progress=15)

    for progress in (35, 60, 82):
        await asyncio.sleep(1.0)
        current = jobs.get(job_id)
        if current is None or current.status in (JobStatus.CANCELLED, JobStatus.FAILED):
            return
        jobs.update(job_id, status=JobStatus.PROCESSING, progress=progress)

    await asyncio.sleep(0.8)
    current = jobs.get(job_id)
    if current is None or current.status in (JobStatus.CANCELLED, JobStatus.FAILED):
        return

    if not jobs.sample_exists():
        jobs.update(
            job_id,
            status=JobStatus.FAILED,
            progress=0,
            asset=None,
            error="Demo GLB not found at the configured SAMPLE_GLB_PATH.",
        )
        return

    asset = jobs.ready_asset()
    asset.glb_url = f"/api/jobs/{job_id}/model.glb"
    jobs.update(
        job_id,
        status=JobStatus.READY,
        progress=100,
        asset=asset,
        error=None,
    )


@app.get("/api/jobs/{job_id}", response_model=GenerationJob)
async def get_job(job_id: str) -> GenerationJob:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.delete("/api/jobs/{job_id}", response_model=GenerationJob)
async def cancel_job(job_id: str) -> GenerationJob:
    job = jobs.cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/api/jobs/{job_id}/model.glb")
async def get_model(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status != JobStatus.READY:
        raise HTTPException(status_code=409, detail="Model is not ready")

    path = jobs.sample_glb_path()
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Demo GLB not found")

    return FileResponse(
        path,
        media_type="model/gltf-binary",
        filename="generated-model.glb",
        headers={"Cache-Control": "private, no-store"},
    )


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
