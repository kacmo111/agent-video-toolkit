import asyncio
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from .gradio_glb_validation import remove_invalid_glb, validate_glb


@dataclass
class ProviderJobState:
    status: str = "queued"
    progress: int = 5
    remote_id: str | None = None
    remote_glb_url: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class ProviderAdapter(ABC):
    @abstractmethod
    async def submit(self, job_id: str, payload: Mapping[str, Any]) -> ProviderJobState:
        """Submit a generation request and return provider-owned state."""

    @abstractmethod
    async def poll(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        """Poll provider state and return a mapped ProviderJobState."""

    @abstractmethod
    async def ensure_glb(
        self,
        job_id: str,
        state: ProviderJobState,
        cache_dir: Path,
    ) -> Path:
        """Make a local GLB available atomically; return its cache path."""

    @abstractmethod
    async def cancel(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        """Best-effort provider cancellation."""


class SampleGlbAdapter(ProviderAdapter):
    """Local fallback with queued -> processing -> ready transitions."""

    def __init__(self, sample_path: Path) -> None:
        self.sample_path = sample_path.resolve()

    async def submit(self, job_id: str, payload: Mapping[str, Any]) -> ProviderJobState:
        return ProviderJobState(status="queued", progress=5)

    async def poll(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        if state.status in {"ready", "failed", "cancelled"}:
            return state
        if not self.sample_path.is_file():
            return ProviderJobState(
                status="failed",
                progress=0,
                remote_id=state.remote_id,
                error_code="DEMO_GLB_NOT_FOUND",
                error_message="Demo GLB not found at the configured SAMPLE_GLB_PATH.",
            )
        if state.status == "queued":
            return ProviderJobState(status="processing", progress=35, remote_id=state.remote_id)
        if state.status == "processing" and state.progress < 82:
            return ProviderJobState(status="processing", progress=min(82, state.progress + 24), remote_id=state.remote_id)
        return ProviderJobState(status="ready", progress=100, remote_id=job_id)

    async def ensure_glb(
        self,
        job_id: str,
        state: ProviderJobState,
        cache_dir: Path,
    ) -> Path:
        if not self.sample_path.is_file():
            raise FileNotFoundError("Demo GLB not found")
        cache_dir.mkdir(parents=True, exist_ok=True)
        from .gradio_glb_validation import atomically_copy_validated_glb

        return atomically_copy_validated_glb(self.sample_path, cache_dir / f"{job_id}.glb")

    async def cancel(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        return ProviderJobState(
            status="cancelled",
            progress=0,
            remote_id=state.remote_id,
            remote_glb_url=state.remote_glb_url,
        )


class ExternalHttp3DAdapter(ProviderAdapter):
    """Generic server-side HTTP adapter for a future 3D generation provider."""

    def __init__(self, api_url: str, api_key: str, timeout_seconds: float = 30.0) -> None:
        self.api_url = api_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    async def submit(self, job_id: str, payload: Mapping[str, Any]) -> ProviderJobState:
        import httpx

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                f"{self.api_url}/jobs",
                json=dict(payload),
                headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
            )
            if response.status_code not in (200, 201, 202):
                return ProviderJobState(
                    status="failed",
                    progress=0,
                    error_code=f"UPSTREAM_{response.status_code}",
                    error_message=upstream_detail(response),
                )
            data = response.json()
            remote_id = str(data.get("id") or data.get("job_id") or job_id)
            mapped = map_external_state(data)
            mapped.remote_id = remote_id
            return mapped

    async def poll(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        import httpx

        remote_id = state.remote_id or job_id
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(
                    f"{self.api_url}/jobs/{remote_id}",
                    headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
                )
                if response.status_code not in (200,):
                    return ProviderJobState(
                        status="failed",
                        progress=0,
                        remote_id=remote_id,
                        error_code=f"UPSTREAM_{response.status_code}",
                        error_message=upstream_detail(response),
                    )
                mapped = map_external_state(response.json())
                mapped.remote_id = remote_id
                return mapped
        except httpx.RequestError as exc:
            return ProviderJobState(
                status="failed",
                progress=0,
                remote_id=remote_id,
                error_code="UPSTREAM_NETWORK_ERROR",
                error_message=str(exc),
            )

    async def ensure_glb(
        self,
        job_id: str,
        state: ProviderJobState,
        cache_dir: Path,
    ) -> Path:
        target = cache_dir / f"{job_id}.glb"
        if validate_glb(target):
            return target
        if not state.remote_glb_url:
            raise FileNotFoundError("Upstream job has no GLB URL")

        import httpx

        cache_dir.mkdir(parents=True, exist_ok=True)
        remove_invalid_glb(target)
        part = cache_dir / f"{job_id}.{uuid4().hex}.part"

        try:
            async with httpx.AsyncClient(timeout=max(30.0, self.timeout_seconds), follow_redirects=True) as client:
                response = await client.get(
                    state.remote_glb_url,
                    headers={"Authorization": f"Bearer {self.api_key}", "Accept": "model/gltf-binary,*/*"},
                )
                response.raise_for_status()
                part.write_bytes(response.content)

            if part.stat().st_size <= 0 or not validate_glb(part):
                raise ValueError("Downloaded file is not a valid glTF binary")
            part.replace(target)
            if not validate_glb(target):
                remove_invalid_glb(target)
                raise ValueError("Cached GLB failed final validation")
            return target
        except httpx.HTTPError as exc:
            remove_invalid_glb(target)
            raise RuntimeError(f"GLB download failed: {exc}") from exc
        finally:
            try:
                if part.exists() or part.is_symlink():
                    part.unlink()
            except OSError:
                pass

    async def cancel(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        import httpx

        remote_id = state.remote_id or job_id
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.delete(
                    f"{self.api_url}/jobs/{remote_id}",
                    headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
                )
                if response.status_code not in (200, 202, 204):
                    return ProviderJobState(
                        status="failed",
                        progress=0,
                        remote_id=remote_id,
                        error_code=f"UPSTREAM_{response.status_code}",
                        error_message=upstream_detail(response),
                    )
        except httpx.RequestError as exc:
            return ProviderJobState(
                status="failed",
                progress=0,
                remote_id=remote_id,
                error_code="UPSTREAM_NETWORK_ERROR",
                error_message=str(exc),
            )

        return ProviderJobState(status="cancelled", progress=0, remote_id=remote_id)


def map_external_state(data: Mapping[str, Any]) -> ProviderJobState:
    raw_status = str(data.get("status", "queued")).lower()
    status_map = {
        "queued": "queued",
        "pending": "queued",
        "processing": "processing",
        "running": "processing",
        "generating": "processing",
        "ready": "ready",
        "succeeded": "ready",
        "success": "ready",
        "completed": "ready",
        "failed": "failed",
        "error": "failed",
        "cancelled": "cancelled",
        "canceled": "cancelled",
    }
    status = status_map.get(raw_status, "failed" if raw_status else "queued")

    progress_raw = data.get("progress", 5)
    try:
        progress = max(0, min(100, int(progress_raw)))
    except (TypeError, ValueError):
        progress = 100 if status == "ready" else 5

    asset = data.get("asset")
    if isinstance(asset, Mapping):
        glb_url = asset.get("glb_url") or asset.get("glbUrl")
    else:
        glb_url = data.get("glb_url") or data.get("glbUrl") or data.get("remote_glb_url")

    error_code = data.get("error_code")
    error_message = data.get("error_message") or data.get("error")

    return ProviderJobState(
        status=status,
        progress=progress,
        remote_glb_url=str(glb_url) if glb_url else None,
        error_code=str(error_code) if error_code else None,
        error_message=str(error_message) if error_message else None,
    )


def upstream_detail(response: Any) -> str:
    try:
        data = response.json()
        if isinstance(data, Mapping):
            for key in ("detail", "error_message", "error", "message"):
                value = data.get(key)
                if value:
                    return str(value)
    except Exception:
        pass
    text = getattr(response, "text", "")
    return str(text).strip() or "Upstream request failed"


def build_provider_adapter(repo_root: Path) -> ProviderAdapter:
    provider = os.getenv("UPSTREAM_3D_PROVIDER", "sample").strip().lower() or "sample"
    api_url = os.getenv("UPSTREAM_3D_API_URL", "").strip()
    api_key = os.getenv("UPSTREAM_3D_API_KEY", "").strip()
    sample_env = os.getenv("SAMPLE_GLB_PATH", "").strip()

    sample_path = (
        Path(sample_env).expanduser().resolve()
        if sample_env
        else repo_root / "meshy-replica" / "public" / "samples" / "demo.glb"
    )
    sample_adapter = SampleGlbAdapter(sample_path)

    if provider == "sample":
        return sample_adapter

    if provider == "http":
        if not api_url or not api_key:
            raise ValueError(
                "UPSTREAM_3D_PROVIDER=http requires UPSTREAM_3D_API_URL and UPSTREAM_3D_API_KEY."
            )
        return ExternalHttp3DAdapter(api_url=api_url, api_key=api_key)

    if provider == "tripo":
        from .tripo_adapter import (
            TripoAdapter,
            get_tripo_timeout_seconds,
        )

        tripo_api_key = os.getenv("TRIPO_API_KEY", "").strip()
        tripo_base_url = os.getenv("TRIPO_API_BASE_URL", "").strip()
        return TripoAdapter(
            api_key=tripo_api_key,
            api_base_url=tripo_base_url,
            timeout_seconds=get_tripo_timeout_seconds(),
            cache_dir=repo_root / "backend" / "cache",
        )

    if provider == "gradio":
        from .gradio_space_adapter import GradioSpaceAdapter

        space_id = os.getenv("HF_SPACE_ID", "microsoft/TRELLIS.2").strip()
        hf_token = os.getenv("HF_TOKEN", "").strip() or None
        try:
            timeout_seconds = float(os.getenv("HF_TIMEOUT_SEC", "180"))
        except ValueError:
            timeout_seconds = 180.0
        fallback_to_sample = (
            sample_adapter
            if os.getenv("HF_FALLBACK_TO_SAMPLE", "0") == "1"
            else None
        )
        return GradioSpaceAdapter(
            repo_root=repo_root,
            space_id=space_id,
            token=hf_token,
            timeout_seconds=timeout_seconds,
            fallback_to_sample=fallback_to_sample,
        )

    raise ValueError(
        f"Unsupported UPSTREAM_3D_PROVIDER={provider!r}; expected sample, tripo, gradio, or http."
    )


try:
    from .gradio_space_adapter import GradioSpaceAdapter  # noqa: F401
except ImportError:
    # Keep provider module importable if the optional package is absent.
    pass
