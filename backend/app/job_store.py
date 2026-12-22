import asyncio
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from .models import CreateJobRequest, GenerationJob, JobAsset, JobStatus
from .provider import ProviderAdapter, ProviderJobState
from .gradio_glb_validation import (
    remove_invalid_glb,
    remove_job_cache,
    validate_glb as validate_cached_glb,
)


class JobStore:
    def __init__(
        self,
        repo_root: Path,
        cache_dir: Path,
        provider: ProviderAdapter,
    ) -> None:
        self._jobs: dict[str, GenerationJob] = {}
        self._provider_states: dict[str, ProviderJobState] = {}
        self._lock = Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._cache_dir = cache_dir.resolve()
        self._provider = provider
        self._repo_root = repo_root.resolve()

    def create(self, request: CreateJobRequest) -> GenerationJob:
        now = datetime.now(timezone.utc)
        job = GenerationJob(
            id=str(uuid4()),
            created_at=now,
            updated_at=now,
            mode=request.mode,
            prompt=request.prompt,
            quality=request.quality,
            style=request.style,
            status=JobStatus.QUEUED,
            progress=5,
        )
        with self._lock:
            self._jobs[job.id] = job
            self._provider_states[job.id] = ProviderJobState(status="queued", progress=5)
        return job.model_copy(deep=True)

    def get(self, job_id: str) -> GenerationJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.model_copy(deep=True) if job else None

    def provider_state(self, job_id: str) -> ProviderJobState | None:
        with self._lock:
            state = self._provider_states.get(job_id)
            return ProviderJobState(
                status=state.status,
                progress=state.progress,
                remote_id=state.remote_id,
                remote_glb_url=state.remote_glb_url,
                error_code=state.error_code,
                error_message=state.error_message,
            ) if state else None

    def set_provider_state(self, job_id: str, state: ProviderJobState) -> GenerationJob | None:
        status_value = map_status(state.status)
        progress = max(0, min(100, state.progress))
        error = state.error_message or (state.error_code if state.error_code else None)
        error_code = state.error_code
        asset = None
        effective_state = state

        if status_value == JobStatus.READY:
            cache_path = self._cache_dir / f"{job_id}.glb"
            if validate_cached_glb(cache_path):
                asset = JobAsset(glb_url=f"/api/jobs/{job_id}/model.glb")
                error = None
                error_code = None
            else:
                remove_invalid_glb(cache_path)
                status_value = JobStatus.FAILED
                progress = 0
                error = "TRELLIS.2 result has no valid cached GLB."
                error_code = "GLB_DOWNLOAD_FAILED"
                effective_state = ProviderJobState(
                    status="failed",
                    progress=0,
                    remote_id=state.remote_id,
                    remote_glb_url=None,
                    error_code="GLB_DOWNLOAD_FAILED",
                    error_message=error,
                )

        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            job = job.model_copy(
                update={
                    "status": status_value,
                    "progress": progress,
                    "asset": asset,
                    "error": error,
                    "error_code": error_code,
                    "updated_at": datetime.now(timezone.utc),
                },
                deep=True,
            )
            self._jobs[job_id] = job
            self._provider_states[job.id] = effective_state
            return job.model_copy(deep=True)

    def update(self, job_id: str, **changes: object) -> GenerationJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            job = job.model_copy(update=changes | {"updated_at": datetime.now(timezone.utc)}, deep=True)
            self._jobs[job_id] = job
            return job.model_copy(deep=True)

    def cancel(self, job_id: str) -> GenerationJob | None:
        task = self._tasks.pop(job_id, None)
        if task and not task.done():
            task.cancel()
        return self.update(
            job_id,
            status=JobStatus.CANCELLED,
            progress=0,
            asset=None,
            error="Job cancelled.",
        )

    def set_task(self, job_id: str, task: asyncio.Task[None]) -> None:
        self._tasks[job_id] = task

    def delete(self, job_id: str) -> bool:
        task = self._tasks.pop(job_id, None)
        if task and not task.done():
            task.cancel()
        with self._lock:
            job = self._jobs.pop(job_id, None)
            self._provider_states.pop(job_id, None)
        if job is None:
            return False
        remove_job_cache(self._cache_dir, job_id)
        return True

    def provider(self) -> ProviderAdapter:
        return self._provider

    def cache_dir(self) -> Path:
        return self._cache_dir


def map_status(status: str) -> JobStatus:
    try:
        return JobStatus(status)
    except ValueError:
        if status in {"succeeded", "success", "completed"}:
            return JobStatus.READY
        if status in {"pending", "running", "generating"}:
            return JobStatus.PROCESSING
        if status in {"canceled"}:
            return JobStatus.CANCELLED
        return JobStatus.FAILED
