import asyncio
import os
from pathlib import Path
from typing import Protocol


class ProviderAdapter(Protocol):
    async def start(self, job_id: str, mode: str, prompt: str) -> None:
        """Submit a generation request and start provider-owned progress."""

    async def status(self, job_id: str) -> tuple[str, int, str | None, str | None]:
        """Return status, progress, asset GLB URL and error."""

    async def cancel(self, job_id: str) -> None:
        """Best-effort provider cancellation."""


class ExternalProviderAdapter:
    """Placeholder for a server-side API or GPU worker.

    Configure EXTERNAL_3D_API_URL and EXTERNAL_3D_API_KEY through environment
    variables. The key is deliberately never accepted or returned by this API.
    """

    def __init__(self) -> None:
        self.api_url = os.getenv("EXTERNAL_3D_API_URL", "").strip()
        self.api_key = os.getenv("EXTERNAL_3D_API_KEY", "").strip()

    async def start(self, job_id: str, mode: str, prompt: str) -> None:
        if not self.api_url:
            raise RuntimeError("EXTERNAL_3D_API_URL is not configured")

    async def status(self, job_id: str) -> tuple[str, int, str | None, str | None]:
        if not self.api_url:
            raise RuntimeError("EXTERNAL_3D_API_URL is not configured")
        return "failed", 0, None, "External 3D provider is not implemented"

    async def cancel(self, job_id: str) -> None:
        if not self.api_url:
            raise RuntimeError("EXTERNAL_3D_API_URL is not configured")


class SampleProviderAdapter:
    """Local fallback that advances jobs and serves the committed demo GLB."""

    def __init__(self, sample_path: Path) -> None:
        self.sample_path = sample_path.resolve()

    async def start(self, job_id: str, mode: str, prompt: str) -> None:
        await asyncio.sleep(0)

    async def status(self, job_id: str) -> tuple[str, int, str | None, str | None]:
        if not self.sample_path.is_file():
            return "failed", 0, None, "Demo GLB not found"
        return "processing", 25, None, None

    async def cancel(self, job_id: str) -> None:
        await asyncio.sleep(0)
