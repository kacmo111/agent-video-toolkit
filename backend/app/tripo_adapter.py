import asyncio
import os
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from .gradio_glb_validation import (
    remove_invalid_glb,
    validate_glb,
)
from .provider import ProviderAdapter, ProviderJobState


DEFAULT_TRIPO_API_BASE_URL = "https://api.tripo3d.ai/v2/openapi"
DEFAULT_TRIPO_TIMEOUT_S = 60.0

AUTH_ERROR_TOKENS = (
    "unauthorized",
    "invalid api key",
    "invalid api_key",
    "invalid token",
    "token is invalid",
    "authentication",
    "api key is invalid",
    "forbidden",
    "permission denied",
)
CREDIT_ERROR_TOKENS = (
    "insufficient",
    "credit",
    "balance",
    "quota",
    "exhausted",
    "not enough",
    "out of",
)


class TripoAdapterError(Exception):
    def __init__(self, error_code: str, error_message: str) -> None:
        super().__init__(error_message)
        self.error_code = error_code
        self.error_message = error_message


class TripoAdapter(ProviderAdapter):
    """Server-side Tripo3D text-to-3D and image-to-3D adapter."""

    def __init__(
        self,
        api_key: str,
        api_base_url: str = DEFAULT_TRIPO_API_BASE_URL,
        timeout_seconds: float = DEFAULT_TRIPO_TIMEOUT_S,
        cache_dir: Path | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip()
        base_url = (api_base_url or "").strip()
        self.api_base_url = (base_url or DEFAULT_TRIPO_API_BASE_URL).rstrip("/")
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds and timeout_seconds > 0 else DEFAULT_TRIPO_TIMEOUT_S
        )
        self.cache_dir = (
            cache_dir.resolve()
            if cache_dir is not None
            else (Path(__file__).resolve().parent.parent / "cache")
        )
        self._download_locks: dict[str, asyncio.Lock] = {}

    async def submit(self, job_id: str, payload: Mapping[str, Any]) -> ProviderJobState:
        if not self._api_key:
            return self._failed("TRIPO_API_KEY_MISSING", "TRIPO_API_KEY is not configured.")

        mode = str(payload.get("mode", ""))
        if mode == "image-to-3d":
            return await self._submit_image(payload)
        if mode == "text-to-3d":
            return await self._submit_text(payload)

        return self._failed(
            "TRIPO_UNSUPPORTED_MODE",
            "Tripo adapter supports text-to-3d and image-to-3d modes.",
        )

    async def _submit_image(self, payload: Mapping[str, Any]) -> ProviderJobState:
        image_base64 = payload.get("image_base64")
        if not isinstance(image_base64, str) or not image_base64.strip():
            return self._failed(
                "TRIPO_MISSING_IMAGE",
                "image_base64 is required for Tripo image-to-3d generation.",
            )

        from .gradio_space_adapter import decode_image

        image_bytes = decode_image(image_base64)
        if image_bytes is None:
            return self._failed(
                "TRIPO_INVALID_IMAGE",
                "image_base64 is not valid image data.",
            )

        filename, mime_type, file_type = describe_image(image_bytes)
        try:
            file_token = await self._upload_image(image_bytes, filename, mime_type)
            task_id = await self._create_task(file_token, file_type)
        except TripoAdapterError as exc:
            return self._failed(exc.error_code, exc.error_message)
        except Exception:
            return self._failed("TRIPO_REQUEST_FAILED", "Tripo request failed.")

        return ProviderJobState(
            status="queued",
            progress=5,
            remote_id=task_id,
        )

    async def _submit_text(self, payload: Mapping[str, Any]) -> ProviderJobState:
        raw_prompt = payload.get("prompt")
        if not isinstance(raw_prompt, str) or not raw_prompt.strip():
            return self._failed(
                "TRIPO_MISSING_PROMPT",
                "prompt is required for Tripo text-to-3d generation.",
            )

        prompt = raw_prompt.strip()
        if len(prompt) > 700:
            return self._failed(
                "TRIPO_INVALID_PROMPT",
                "Tripo text prompt must be at most 700 characters.",
            )

        try:
            task_id = await self._create_text_task(prompt)
        except TripoAdapterError as exc:
            return self._failed(exc.error_code, exc.error_message)
        except Exception:
            return self._failed("TRIPO_REQUEST_FAILED", "Tripo request failed.")

        return ProviderJobState(
            status="queued",
            progress=5,
            remote_id=task_id,
        )

    async def poll(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        if state.status in {"ready", "failed", "cancelled"}:
            return state
        if not self._api_key:
            return self._failed("TRIPO_API_KEY_MISSING", "TRIPO_API_KEY is not configured.")
        if not state.remote_id:
            return self._failed(
                "TRIPO_TASK_MISSING",
                "Tripo task id is not available for polling.",
            )

        try:
            data = await self._get_task(state.remote_id)
        except TripoAdapterError as exc:
            return self._failed(exc.error_code, exc.error_message, remote_id=state.remote_id)

        raw_status = str(data.get("status", "")).strip().lower()
        progress = parse_progress(data.get("progress"), raw_status)

        if raw_status in {"succeeded", "success", "completed"}:
            output_url = extract_output_url(data)
            if not output_url:
                return self._failed(
                    "TRIPO_NO_OUTPUT",
                    "Tripo task succeeded without a GLB output URL.",
                    remote_id=state.remote_id,
                )
            try:
                await self._download_glb(job_id, output_url, self.cache_dir)
            except TripoAdapterError as exc:
                return self._failed(exc.error_code, exc.error_message, remote_id=state.remote_id)
            return ProviderJobState(
                status="ready",
                progress=100,
                remote_id=state.remote_id,
                remote_glb_url=output_url,
            )

        if raw_status in {"failed", "error"}:
            message = self._safe_message(
                str(data.get("error") or data.get("message") or "Tripo generation task failed.")
            )
            return self._failed(
                "TRIPO_GENERATION_FAILED",
                message,
                remote_id=state.remote_id,
            )

        if raw_status in {"cancelled", "canceled"}:
            return ProviderJobState(
                status="cancelled",
                progress=0,
                remote_id=state.remote_id,
                remote_glb_url=state.remote_glb_url,
            )

        if raw_status in {"queued", "pending", "waiting"}:
            return ProviderJobState(
                status="queued",
                progress=max(5, progress),
                remote_id=state.remote_id,
            )

        if raw_status in {"running", "processing", "generating"}:
            return ProviderJobState(
                status="processing",
                progress=max(5, min(95, progress)),
                remote_id=state.remote_id,
            )

        return ProviderJobState(
            status="processing",
            progress=max(5, min(95, state.progress + 8)),
            remote_id=state.remote_id,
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

        if state.status == "ready" and state.remote_glb_url:
            try:
                return await self._download_glb(job_id, state.remote_glb_url, cache_dir)
            except TripoAdapterError as exc:
                raise RuntimeError(exc.error_message) from exc

        remove_invalid_glb(target)
        if state.status == "ready":
            raise FileNotFoundError("Tripo ready state has no validated cached GLB")
        raise FileNotFoundError("Tripo GLB is not cached yet")

    async def cancel(self, job_id: str, state: ProviderJobState) -> ProviderJobState:
        remote_id = state.remote_id
        if self._api_key and remote_id:
            import httpx

            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    await client.delete(
                        f"{self.api_base_url}/task/{remote_id}",
                        headers=self._headers(),
                    )
            except httpx.RequestError:
                pass
        return ProviderJobState(
            status="cancelled",
            progress=0,
            remote_id=remote_id,
            remote_glb_url=state.remote_glb_url,
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }

    async def _upload_image(self, image_bytes: bytes, filename: str, mime_type: str) -> str:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    f"{self.api_base_url}/upload",
                    headers=self._headers(),
                    files={"file": (filename, image_bytes, mime_type)},
                )
        except httpx.RequestError as exc:
            raise TripoAdapterError(
                "TRIPO_NETWORK_ERROR",
                self._safe_message(f"Could not reach Tripo upload endpoint: {exc}"),
            ) from exc

        data = self._parse_response(response)
        token = data.get("image_token") or data.get("file_token")
        if not isinstance(token, str) or not token.strip():
            raise TripoAdapterError(
                "TRIPO_UPLOAD_FAILED",
                "Tripo upload response did not include an image token.",
            )
        return token.strip()

    async def _create_task(self, file_token: str, file_type: str) -> str:
        body: dict[str, Any] = {
            "type": "image_to_model",
            "file": {
                "type": file_type,
                "file_token": file_token,
            },
        }
        return await self._post_task(body)

    async def _create_text_task(self, prompt: str) -> str:
        return await self._post_task(build_text_task_body(prompt))

    async def _post_task(self, body: Mapping[str, Any]) -> str:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    f"{self.api_base_url}/task",
                    headers=self._headers(),
                    json=dict(body),
                )
        except httpx.RequestError as exc:
            raise TripoAdapterError(
                "TRIPO_NETWORK_ERROR",
                self._safe_message(f"Could not reach Tripo task endpoint: {exc}"),
            ) from exc

        data = self._parse_response(response)
        task_id = data.get("task_id") or data.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise TripoAdapterError(
                "TRIPO_TASK_CREATE_FAILED",
                "Tripo task response did not include a task_id.",
            )
        return task_id.strip()

    async def _get_task(self, task_id: str) -> Mapping[str, Any]:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(
                    f"{self.api_base_url}/task/{task_id}",
                    headers=self._headers(),
                )
        except httpx.RequestError as exc:
            raise TripoAdapterError(
                "TRIPO_NETWORK_ERROR",
                self._safe_message(f"Could not reach Tripo task status endpoint: {exc}"),
            ) from exc
        return self._parse_response(response)

    async def _download_glb(self, job_id: str, url: str, cache_dir: Path) -> Path:
        import httpx

        target = cache_dir / f"{job_id}.glb"
        lock = self._download_locks.setdefault(job_id, asyncio.Lock())

        async with lock:
            if validate_glb(target):
                return target

            cache_dir.mkdir(parents=True, exist_ok=True)
            remove_invalid_glb(target)
            part = cache_dir / f"{job_id}.{uuid4().hex}.part"

            try:
                async with httpx.AsyncClient(
                    timeout=max(30.0, self.timeout_seconds),
                    follow_redirects=True,
                ) as client:
                    async with client.stream(
                        "GET",
                        url,
                        headers={"Accept": "model/gltf-binary,*/*"},
                    ) as response:
                        if response.status_code != 200:
                            raise TripoAdapterError(
                                "TRIPO_GLB_DOWNLOAD_FAILED",
                                f"Tripo GLB download failed with HTTP {response.status_code}.",
                            )
                        with part.open("wb") as handle:
                            async for chunk in response.aiter_bytes():
                                handle.write(chunk)

                if part.stat().st_size <= 0:
                    raise TripoAdapterError(
                        "TRIPO_GLB_DOWNLOAD_FAILED",
                        "Downloaded Tripo GLB is empty.",
                    )
                if not validate_glb(part):
                    raise TripoAdapterError(
                        "TRIPO_GLB_DOWNLOAD_FAILED",
                        "Downloaded file is not a valid glTF binary.",
                    )
                part.replace(target)
                if not validate_glb(target):
                    remove_invalid_glb(target)
                    raise TripoAdapterError(
                        "TRIPO_GLB_DOWNLOAD_FAILED",
                        "Cached Tripo GLB failed final validation.",
                    )
                return target
            except TripoAdapterError:
                remove_invalid_glb(target)
                raise
            except httpx.RequestError as exc:
                remove_invalid_glb(target)
                raise TripoAdapterError(
                    "TRIPO_NETWORK_ERROR",
                    self._safe_message(f"Could not download Tripo GLB: {exc}"),
                ) from exc
            except OSError as exc:
                remove_invalid_glb(target)
                raise TripoAdapterError(
                    "TRIPO_CACHE_WRITE_FAILED",
                    f"Could not store Tripo GLB: {exc}",
                ) from exc
            finally:
                try:
                    if part.exists():
                        part.unlink()
                except OSError:
                    pass

    def _parse_response(self, response: Any) -> Mapping[str, Any]:
        status_code = int(getattr(response, "status_code", 0) or 0)
        try:
            body = response.json()
        except Exception:
            body = None

        message = ""
        code: Any = None
        data: Any = None
        if isinstance(body, Mapping):
            code = body.get("code")
            data = body.get("data")
            message = str(
                body.get("message")
                or body.get("msg")
                or body.get("error")
                or body.get("detail")
                or ""
            )

        if status_code < 200 or status_code >= 300:
            error_code, error_message = classify_tripo_http_error(status_code, code, message)
            raise TripoAdapterError(error_code, self._safe_message(error_message))

        if body is None:
            raise TripoAdapterError(
                "TRIPO_INVALID_RESPONSE",
                "Tripo returned a non-JSON response.",
            )

        if code is not None and not is_success_code(code):
            error_code, error_message = classify_tripo_api_error(code, message)
            raise TripoAdapterError(error_code, self._safe_message(error_message))

        if isinstance(data, Mapping):
            return data
        if isinstance(body, Mapping) and any(key in body for key in ("task_id", "status", "image_token", "file_token")):
            return body
        raise TripoAdapterError(
            "TRIPO_INVALID_RESPONSE",
            "Tripo response did not include a data object.",
        )

    def _failed(
        self,
        error_code: str,
        error_message: str,
        remote_id: str | None = None,
    ) -> ProviderJobState:
        return ProviderJobState(
            status="failed",
            progress=0,
            remote_id=remote_id,
            error_code=error_code,
            error_message=self._safe_message(error_message) or error_code,
        )

    def _safe_message(self, message: str) -> str:
        text = (message or "").strip()
        if self._api_key:
            text = text.replace(self._api_key, "[redacted]")
        return text[:500]


def is_success_code(code: Any) -> bool:
    if code in (0, "0", None):
        return True
    try:
        return int(code) == 0
    except (TypeError, ValueError):
        return False


def build_text_task_body(prompt: str) -> dict[str, Any]:
    """Minimal Tripo text_to_model payload; quality/style stay server defaults."""
    return {
        "type": "text_to_model",
        "prompt": prompt.strip(),
    }


def describe_image(image_bytes: bytes) -> tuple[str, str, str]:
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image.png", "image/png", "png"
    if image_bytes.startswith(b"\xff\xd8"):
        return "image.jpg", "image/jpeg", "jpg"
    if image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
        return "image.webp", "image/webp", "webp"
    return "image.png", "image/png", "png"


def parse_progress(value: Any, raw_status: str) -> int:
    try:
        progress = int(value)
    except (TypeError, ValueError):
        progress = 100 if raw_status in {"succeeded", "success", "completed"} else 5
    return max(0, min(100, progress))


def extract_output_url(data: Mapping[str, Any]) -> str | None:
    output = data.get("output")
    candidates: list[Any] = []
    if isinstance(output, Mapping):
        for key in ("pbr_model", "model", "base_model", "glb", "glb_url", "url"):
            candidates.append(output.get(key))
    elif isinstance(output, str):
        candidates.append(output)
    for key in ("pbr_model", "model", "base_model", "glb_url", "glb", "output_url"):
        candidates.append(data.get(key))

    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip().startswith(("http://", "https://")):
            return candidate.strip()
    return None


def classify_tripo_http_error(status_code: int, code: Any, message: str) -> tuple[str, str]:
    lowered = (message or "").lower()
    if status_code == 402 or str(code) == "2010" or any(token in lowered for token in CREDIT_ERROR_TOKENS):
        return "TRIPO_INSUFFICIENT_CREDITS", "Tripo credits or quota are exhausted."
    if status_code in (401, 403) or any(token in lowered for token in AUTH_ERROR_TOKENS):
        return "TRIPO_AUTH_ERROR", "Tripo API key is invalid or unauthorized."
    if status_code == 429:
        return "TRIPO_RATE_LIMITED", "Tripo rate limit was reached."
    if status_code in (400, 404, 409, 422):
        return "TRIPO_INVALID_REQUEST", message or "Tripo rejected the request."
    if status_code >= 500:
        return "TRIPO_UPSTREAM_ERROR", "Tripo service returned a server error."
    return f"TRIPO_HTTP_{status_code}", message or f"Tripo request failed with HTTP {status_code}."


def classify_tripo_api_error(code: Any, message: str) -> tuple[str, str]:
    lowered = (message or "").lower()
    if str(code) == "2010" or any(token in lowered for token in CREDIT_ERROR_TOKENS):
        return "TRIPO_INSUFFICIENT_CREDITS", "Tripo credits or quota are exhausted."
    if any(token in lowered for token in AUTH_ERROR_TOKENS):
        return "TRIPO_AUTH_ERROR", "Tripo API key is invalid or unauthorized."
    if "rate limit" in lowered or "too many requests" in lowered:
        return "TRIPO_RATE_LIMITED", "Tripo rate limit was reached."
    return "TRIPO_API_ERROR", message or f"Tripo API returned error code {code}."


def get_tripo_timeout_seconds() -> float:
    raw = os.getenv("TRIPO_TIMEOUT_S", "").strip()
    if not raw:
        return DEFAULT_TRIPO_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TRIPO_TIMEOUT_S
    return value if value > 0 else DEFAULT_TRIPO_TIMEOUT_S
