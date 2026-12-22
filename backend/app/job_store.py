import asyncio
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from .models import CreateJobRequest, GenerationJob, JobAsset, JobStatus


class JobStore:
    def __init__(self, sample_glb_path: Path) -> None:
        self._jobs: dict[str, GenerationJob] = {}
        self._lock = Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._sample_glb_path = sample_glb_path.resolve()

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
        return job.model_copy(deep=True)

    def get(self, job_id: str) -> GenerationJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.model_copy(deep=True) if job else None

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

    def sample_glb_path(self) -> Path:
        return self._sample_glb_path

    def sample_exists(self) -> bool:
        return self._sample_glb_path.is_file()

    def set_task(self, job_id: str, task: asyncio.Task[None]) -> None:
        self._tasks[job_id] = task

    def has_task(self, job_id: str) -> bool:
        task = self._tasks.get(job_id)
        return task is not None and not task.done()

    def ready_asset(self) -> JobAsset:
        return JobAsset(glb_url="/api/jobs/{job_id}/model.glb")
