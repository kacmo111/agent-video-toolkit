import asyncio
import base64
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .provider import ProviderAdapter, ProviderJobState
from .gradio_glb_validation import (
    atomically_copy_validated_glb,
    remove_invalid_glb,
    validate_glb,
)


@dataclass
class GradioJobRuntime:
    future: asyncio.Future[ProviderJobState] | None = None
    thread_task: asyncio.Task[ProviderJobState] | None = None
    state: ProviderJobState = field(default_factory=ProviderJobState)
    use_fallback: bool = False


class GradioSpaceAdapter(ProviderAdapter):
    """Background Gradio/ZeroGPU adapter for an image-to-3D Hugging Face Space."""

    def __init__(
        self,
        repo_root: Path,
        space_id: str,
        token: str | None,
        timeout_seconds: float,
        fallback_to_sample: ProviderAdapter | None = None,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.space_id = space_id.strip()
        self.token = token.strip() if token else None
        self.timeout_seconds = timeout_seconds
        self.fallback = fallback_to_sample
        self._runtimes: dict[str, GradioJobRuntime] = {}
        self._cancelled: set[str] = set()

    async def submit(self, job_id: str, payload: Mapping[str, Any]) -> ProviderJobState:
        mode = str(payload.get("mode", ""))
        if mode != "image-to-3d":
            state = ProviderJobState(
                status="failed",
                progress=0,
                error_code="UNSUPPORTED_MODE",
                error_message="TRELLIS.2 adapter requires image-to-3d mode.",
            )
            if self.fallback:
                return await self._submit_fallback(job_id, payload)
            return state

        image_base64 = payload.get("image_base64")
        if not isinstance(image_base64, str) or not image_base64.strip():
            state = ProviderJobState(
                status="failed",
                progress=0,
                error_code="MISSING_IMAGE",
                error_message="image_base64 is required for TRELLIS.2 image-to-3d generation.",
            )
            if self.fallback:
                return await self._submit_fallback(job_id, payload)
            return state

        if not self.space_id:
            state = ProviderJobState(
                status="failed",
                progress=0,
                error_code="HF_SPACE_NOT_CONFIGURED",
                error_message="HF_SPACE_ID is not configured.",
            )
            if self.fallback:
                return await self._submit_fallback(job_id, payload)
            return state

        runtime = GradioJobRuntime(state=ProviderJobState(status="queued", progress=5))
        runtime.thread_task = asyncio.create_task(
            self._run_generation(job_id, payload, image_base64)
        )
        runtime.thread_task.add_done_callback(
            lambda task, job_id=job_id: self._generation_done(job_id, task)
        )
        self._runtimes[job_id] = runtime
        return runtime.state

    async def _submit_fallback(self, job_id: str, payload: Mapping[str, Any]) -> ProviderJobState:
        runtime = GradioJobRuntime(state=ProviderJobState(status="queued", progress=5), use_fallback=True)
        runtime.state = await self.fallback.submit(job_id, payload)  # type: ignore[union-attr]
        self._runtimes[job_id] = runtime
        return runtime.state

    async def poll(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        runtime = self._runtimes.get(job_id)
        if job_id in self._cancelled:
            return ProviderJobState(status="cancelled", progress=0, remote_id=job_id)
        if runtime is None:
            return state
        if runtime.use_fallback:
            state = await self.fallback.poll(job_id, state)  # type: ignore[union-attr]
            runtime.state = state
            return state

        task = runtime.thread_task
        if task and task.done():
            try:
                final_state = task.result()
            except asyncio.CancelledError:
                return ProviderJobState(status="cancelled", progress=0, remote_id=job_id)
            except Exception as exc:
                final_state = ProviderJobState(
                    status="failed",
                    progress=0,
                    remote_id=job_id,
                    error_code="GRADIO_GENERATION_FAILED",
                    error_message=str(exc),
                )
            if final_state.status == "ready":
                target = self.repo_root / "backend" / "cache" / f"{job_id}.glb"
                if not validate_glb(target):
                    remove_invalid_glb(target)
                    final_state = ProviderJobState(
                        status="failed",
                        progress=0,
                        remote_id=job_id,
                        error_code="GLB_DOWNLOAD_FAILED",
                        error_message="TRELLIS.2 result has no valid cached GLB.",
                    )
            runtime.state = final_state
            return final_state

        progress = min(82, state.progress + 8)
        runtime.state = ProviderJobState(
            status="processing",
            progress=max(progress, 8),
            remote_id=job_id,
        )

        target = self.repo_root / "backend" / "cache" / f"{job_id}.glb"
        if not validate_glb(target):
            remove_invalid_glb(target)
        return runtime.state

    async def ensure_glb(
        self,
        job_id: str,
        state: ProviderJobState,
        cache_dir: Path,
    ) -> Path:
        cache_dir.mkdir(parents=True, exist_ok=True)
        target = cache_dir / f"{job_id}.glb"
        runtime = self._runtimes.get(job_id)
        if runtime and runtime.use_fallback:
            return await self.fallback.ensure_glb(job_id, state, cache_dir)  # type: ignore[union-attr]

        if validate_glb(target):
            return target

        remove_invalid_glb(target)
        if state.status == "ready":
            raise FileNotFoundError("TRELLIS.2 ready state has no validated cached GLB")

        raise FileNotFoundError("TRELLIS.2 GLB is not cached yet")

    async def cancel(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        self._cancelled.add(job_id)
        runtime = self._runtimes.get(job_id)
        if runtime and runtime.use_fallback and self.fallback:
            return await self.fallback.cancel(job_id, state)
        if runtime and runtime.thread_task and not runtime.thread_task.done():
            runtime.thread_task.cancel()
        return ProviderJobState(status="cancelled", progress=0, remote_id=job_id)

    def _generation_done(self, job_id: str, task: asyncio.Task[ProviderJobState]) -> None:
        runtime = self._runtimes.get(job_id)
        if runtime is None:
            return
        try:
            final_state = task.result()
            if final_state.status == "ready":
                target = self.repo_root / "backend" / "cache" / f"{job_id}.glb"
                if not validate_glb(target):
                    remove_invalid_glb(target)
                    final_state = ProviderJobState(
                        status="failed",
                        progress=0,
                        remote_id=job_id,
                        error_code="GLB_DOWNLOAD_FAILED",
                        error_message="TRELLIS.2 result has no valid cached GLB.",
                    )
            runtime.state = final_state
        except asyncio.CancelledError:
            runtime.state = ProviderJobState(status="cancelled", progress=0, remote_id=job_id)
        except Exception as exc:
            runtime.state = ProviderJobState(
                status="failed",
                progress=0,
                remote_id=job_id,
                error_code="GRADIO_GENERATION_FAILED",
                error_message=str(exc),
            )

    async def _run_generation(
        self,
        job_id: str,
        payload: Mapping[str, Any],
        image_base64: str,
    ) -> ProviderJobState:
        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(
                None,
                self._generate_in_thread,
                job_id,
                dict(payload),
                image_base64,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error_code, error_message = classify_gradio_error(exc)
            result = ProviderJobState(
                status="failed",
                progress=0,
                remote_id=job_id,
                error_code=error_code,
                error_message=error_message,
            )

        if result.status == "failed" and self.fallback:
            runtime = self._runtimes.get(job_id)
            if runtime:
                runtime.use_fallback = True
            return await self._submit_fallback(job_id, payload)
        return result

    def _generate_in_thread(
        self,
        job_id: str,
        payload: Mapping[str, Any],
        image_base64: str,
    ) -> ProviderJobState:
        try:
            from gradio_client import Client, handle_file
        except ImportError:
            return ProviderJobState(
                status="failed",
                progress=0,
                remote_id=job_id,
                error_code="GRADIO_CLIENT_MISSING",
                error_message="gradio_client is not installed; install backend/requirements.txt.",
            )

        cache_dir = self.repo_root / "backend" / "cache"
        cache_dir.mkdir(parents=True, exist_ok=True)

        decoded = decode_image(image_base64)
        if decoded is None:
            return ProviderJobState(
                status="failed",
                progress=0,
                remote_id=job_id,
                error_code="INVALID_IMAGE",
                error_message="image_base64 is not valid image data.",
            )

        temp_dir = Path(tempfile.mkdtemp(prefix="trellis2-", dir=str(cache_dir)))
        input_path = temp_dir / "input.png"
        input_path.write_bytes(decoded)

        try:
            client = Client(self.space_id, hf_token=self.token) if self.token else Client(self.space_id)

            # TRELLIS.2 public API: preprocess, then generate GLB.
            preprocessed = client.predict(
                handle_file(str(input_path)),
                api_name="/preprocess_image",
            )

            glb_result = client.predict(
                handle_file(str(preprocessed)),
                0,
                "1024",
                7.5,
                0.7,
                12,
                5.0,
                7.5,
                0.5,
                12,
                3.0,
                1.0,
                0.0,
                12,
                3.0,
                300000,
                2048,
                api_name="/generate_glb",
            )

            glb_candidate = find_glb_output(glb_result)
            if glb_candidate:
                source = resolve_gradio_file(glb_candidate)
                if source:
                    target = cache_dir / f"{job_id}.glb"
                    try:
                        atomically_copy_validated_glb(source, target)
                    except (OSError, ValueError) as exc:
                        return ProviderJobState(
                            status="failed",
                            progress=0,
                            remote_id=job_id,
                            error_code="GLB_DOWNLOAD_FAILED",
                            error_message=str(exc),
                        )
                    if validate_glb(target):
                        return ProviderJobState(
                            status="ready",
                            progress=100,
                            remote_id=job_id,
                            remote_glb_url=f"/api/jobs/{job_id}/model.glb",
                        )
                    remove_invalid_glb(target)
                    return ProviderJobState(
                        status="failed",
                        progress=0,
                        remote_id=job_id,
                        error_code="GLB_DOWNLOAD_FAILED",
                        error_message="TRELLIS.2 output failed GLB validation.",
                    )

            raise RuntimeError("TRELLIS.2 returned no downloadable .glb file")
        except Exception as exc:
            error_code, error_message = classify_gradio_error(exc)
            return ProviderJobState(
                status="failed",
                progress=0,
                remote_id=job_id,
                error_code=error_code,
                error_message=error_message,
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)


def decode_image(image_base64: str) -> bytes | None:
    value = image_base64.strip()
    if value.startswith("data:"):
        comma = value.find(",")
        if comma >= 0:
            value = value[comma + 1:]
    try:
        decoded = base64.b64decode(value, validate=True)
    except Exception:
        return None
    if not decoded:
        return None
    if not decoded.startswith(b"\x89PNG\r\n\x1a\n") and decoded[:2] not in (b"\xff\xd8",):
        # Accept valid GLB images only by common raster signatures; WebP can be
        # routed with RIFF/WEBP and remains useful for HF uploads.
        if not (decoded.startswith(b"RIFF") and decoded[8:12] == b"WEBP"):
            return None
    return decoded


def classify_gradio_error(exc: Exception) -> tuple[str, str]:
    text = str(exc)
    lower = text.lower()
    if any(token in lower for token in (
        "exceeded",
        "quota",
        "zero gpu",
        "zerogpu",
        "rate limit",
        "gpu duration",
        "subscribe to hugging face pro",
    )):
        return "HF_QUOTA_ERROR", "Hugging Face Space quota or ZeroGPU limit was reached."
    if any(token in lower for token in ("401", "403", "unauthorized", "invalid token", "invalid hf_token")):
        return "HF_AUTH_ERROR", "Hugging Face token is missing or invalid."
    if any(token in lower for token in ("timeout", "timed out", "network", "connection", "dns", "connect")):
        return "UPSTREAM_NETWORK_ERROR", "Could not reach or complete the Hugging Face Space request."
    if "glb" in lower:
        return "GLB_DOWNLOAD_FAILED", "TRELLIS.2 did not return a valid GLB output."
    return "GRADIO_GENERATION_FAILED", text or "TRELLIS.2 generation failed."


def find_glb_output(result: Any) -> Path | str | None:
    candidates: list[Any] = []
    if isinstance(result, (list, tuple)):
        candidates.extend(result)
    elif isinstance(result, Mapping):
        candidates.extend(result.values())
    else:
        candidates.append(result)

    for candidate in candidates:
        if isinstance(candidate, Path):
            if candidate.suffix.lower() == ".glb":
                return candidate
        if isinstance(candidate, str):
            if candidate.lower().split("?")[0].endswith(".glb"):
                return candidate
            if Path(candidate).suffix.lower() == ".glb":
                return candidate
    return None


def resolve_gradio_file(candidate: Any) -> Path | None:
    if isinstance(candidate, Mapping):
        candidate = candidate.get("path") or candidate.get("url")
    if isinstance(candidate, Path):
        return candidate if candidate.is_file() else None
    if isinstance(candidate, str):
        path = Path(candidate)
        if path.is_file():
            return path
    return None


def discover_api_names(client: Any) -> tuple[str, ...]:
    """Read the public Space schema and prefer image-to-3D-like endpoints."""
    preferred = []
    try:
        info = client.view_api(return_format="dict")
    except Exception:
        info = None

    if isinstance(info, Mapping):
        named = info.get("named_endpoints") or info.get("endpoints") or {}
        if isinstance(named, Mapping):
            for api_name in named:
                name = str(api_name).lower()
                if any(token in name for token in ("image", "3d", "generate", "predict")):
                    preferred.append(str(api_name))

    if not preferred:
        preferred = ["/generate", "/generate_3d", "/image_to_3d", "/predict"]
    return tuple(dict.fromkeys(preferred))


def atomically_copy(source: Path, target: Path) -> Path:
    from .gradio_glb_validation import atomically_copy_validated_glb

    return atomically_copy_validated_glb(source, target)
