import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.gradio_glb_validation import (
    atomically_copy_validated_glb,
    remove_invalid_glb,
    remove_job_cache,
    validate_glb,
)
from backend.app.job_store import JobStore
from backend.app.models import CreateJobRequest
from backend.app.provider import (
    ExternalHttp3DAdapter,
    ProviderJobState,
    SampleGlbAdapter,
    build_provider_adapter,
)
from backend.app.tripo_adapter import TripoAdapter, build_text_task_body

VALID_GLB = b"glTF" + b"\x02\x00\x00\x00" + b"\x0c\x00\x00\x00"


class TextTo3DRequestTests(unittest.TestCase):
    def test_text_request_requires_prompt(self):
        with self.assertRaises(ValidationError):
            CreateJobRequest(mode="text-to-3d")
        with self.assertRaises(ValidationError):
            CreateJobRequest(mode="text", prompt="   ")

    def test_text_request_accepts_alias_and_trims_prompt(self):
        request = CreateJobRequest(mode="text", prompt="  A faceted bronze helmet  ")
        self.assertEqual(request.mode.value, "text-to-3d")
        self.assertEqual(request.prompt, "A faceted bronze helmet")

    def test_text_prompt_max_length_is_enforced(self):
        with self.assertRaises(ValidationError):
            CreateJobRequest(mode="text-to-3d", prompt="x" * 701)

    def test_image_request_keeps_prompt_optional(self):
        request = CreateJobRequest(mode="image-to-3d", image_base64="aGVsbG8=")
        self.assertEqual(request.mode.value, "image-to-3d")
        self.assertEqual(request.prompt, "")


class GlbValidationTests(unittest.TestCase):
    def test_validate_glb_requires_magic_and_header_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid = root / "valid.glb"
            valid.write_bytes(VALID_GLB)
            self.assertTrue(validate_glb(valid))

            empty = root / "empty.glb"
            empty.write_bytes(b"")
            self.assertFalse(validate_glb(empty))

            short_magic = root / "short.glb"
            short_magic.write_bytes(b"glTF")
            self.assertFalse(validate_glb(short_magic))

            wrong_magic = root / "wrong.glb"
            wrong_magic.write_bytes(b"nope" + b"\x00" * 8)
            self.assertFalse(validate_glb(wrong_magic))

    def test_atomic_copy_validates_and_cleans_part_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.glb"
            source.write_bytes(VALID_GLB)
            target = root / "job.glb"
            self.assertEqual(atomically_copy_validated_glb(source, target), target)
            self.assertTrue(validate_glb(target))
            self.assertEqual(list(root.glob("*.part")), [])

            bad = root / "bad.glb"
            bad.write_bytes(b"not-a-glb-file")
            bad_target = root / "bad-target.glb"
            with self.assertRaises(ValueError):
                atomically_copy_validated_glb(bad, bad_target)
            self.assertFalse(bad_target.exists())
            self.assertEqual(list(root.glob("*.part")), [])

    def test_remove_job_cache_is_scoped_to_one_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            job_id = "job-one"
            for name in (f"{job_id}.glb", f"{job_id}.glb.part", f"{job_id}.abc123.part", "job-two.glb"):
                (cache_dir / name).write_bytes(VALID_GLB)

            remove_job_cache(cache_dir, job_id)
            self.assertFalse((cache_dir / f"{job_id}.glb").exists())
            self.assertFalse((cache_dir / f"{job_id}.glb.part").exists())
            self.assertFalse((cache_dir / f"{job_id}.abc123.part").exists())
            self.assertTrue((cache_dir / "job-two.glb").exists())

            remove_job_cache(cache_dir, "../job-two")
            self.assertTrue((cache_dir / "job-two.glb").exists())

    def test_remove_invalid_glb_cleans_target_and_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "job.glb"
            part = root / "job.glb.part"
            target.write_bytes(b"bad")
            part.write_bytes(b"bad")
            remove_invalid_glb(target)
            self.assertFalse(target.exists())
            self.assertFalse(part.exists())


class ProviderFactoryTests(unittest.TestCase):
    def _base_env(self):
        return {
            "UPSTREAM_3D_PROVIDER": "sample",
            "UPSTREAM_3D_API_URL": "",
            "UPSTREAM_3D_API_KEY": "",
            "SAMPLE_GLB_PATH": "",
            "TRIPO_API_KEY": "",
            "TRIPO_API_BASE_URL": "",
            "HF_SPACE_ID": "microsoft/TRELLIS.2",
            "HF_TOKEN": "",
            "HF_FALLBACK_TO_SAMPLE": "0",
        }

    def test_factory_selects_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "demo.glb"
            sample.write_bytes(VALID_GLB)
            env = self._base_env() | {"UPSTREAM_3D_PROVIDER": "sample", "SAMPLE_GLB_PATH": str(sample)}
            with mock.patch.dict(os.environ, env, clear=True):
                adapter = build_provider_adapter(ROOT)
            self.assertIsInstance(adapter, SampleGlbAdapter)
            self.assertEqual(adapter.sample_path, sample.resolve())

    def test_factory_selects_tripo(self):
        from backend.app.tripo_adapter import TripoAdapter

        env = self._base_env() | {"UPSTREAM_3D_PROVIDER": "tripo", "TRIPO_API_KEY": "test-key"}
        with mock.patch.dict(os.environ, env, clear=True):
            adapter = build_provider_adapter(ROOT)
        self.assertIsInstance(adapter, TripoAdapter)
        self.assertEqual(adapter.cache_dir, (ROOT / "backend" / "cache").resolve())

    def test_factory_selects_gradio_without_silent_fallback(self):
        from backend.app.gradio_space_adapter import GradioSpaceAdapter

        env = self._base_env() | {"UPSTREAM_3D_PROVIDER": "gradio", "HF_FALLBACK_TO_SAMPLE": "0"}
        with mock.patch.dict(os.environ, env, clear=True):
            adapter = build_provider_adapter(ROOT)
        self.assertIsInstance(adapter, GradioSpaceAdapter)
        self.assertIsNone(adapter.fallback)

    def test_factory_rejects_unknown_provider(self):
        env = self._base_env() | {"UPSTREAM_3D_PROVIDER": "mystery"}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ValueError):
                build_provider_adapter(ROOT)


class ProviderPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_sample_image_to_3d_pipeline_caches_valid_glb(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "demo.glb"
            sample.write_bytes(VALID_GLB)
            cache_dir = root / "cache"
            adapter = SampleGlbAdapter(sample)
            state = await adapter.submit("job-sample", {"mode": "image-to-3d"})
            self.assertEqual(state.status, "queued")
            for _ in range(6):
                state = await adapter.poll("job-sample", state)
                if state.status == "ready":
                    break
            self.assertEqual(state.status, "ready")
            target = await adapter.ensure_glb("job-sample", state, cache_dir)
            self.assertTrue(validate_glb(target))
            self.assertEqual(target.read_bytes(), VALID_GLB)
            self.assertEqual(list(cache_dir.glob("*.part")), [])

    async def test_sample_text_to_3d_pipeline_caches_valid_glb(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "demo.glb"
            sample.write_bytes(VALID_GLB)
            cache_dir = root / "cache"
            adapter = SampleGlbAdapter(sample)
            state = await adapter.submit("job-text-sample", {"mode": "text-to-3d", "prompt": "A crystal"})
            self.assertEqual(state.status, "queued")
            for _ in range(6):
                state = await adapter.poll("job-text-sample", state)
                if state.status == "ready":
                    break
            self.assertEqual(state.status, "ready")
            target = await adapter.ensure_glb("job-text-sample", state, cache_dir)
            self.assertTrue(validate_glb(target))
            self.assertEqual(target.read_bytes(), VALID_GLB)
            self.assertEqual(list(cache_dir.glob("*.part")), [])

    async def test_tripo_missing_key_fails_without_sample_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = TripoAdapter(api_key="", cache_dir=Path(tmp))
            state = await adapter.submit(
                "job-tripo",
                {"mode": "image-to-3d", "image_base64": "aGVsbG8="},
            )
            self.assertEqual(state.status, "failed")
            self.assertEqual(state.error_code, "TRIPO_API_KEY_MISSING")
            self.assertIsNone(state.remote_glb_url)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    async def test_tripo_text_requires_prompt_without_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = TripoAdapter(api_key="test-key", cache_dir=Path(tmp))
            state = await adapter.submit("job-text", {"mode": "text-to-3d", "prompt": "   "})
            self.assertEqual(state.status, "failed")
            self.assertEqual(state.error_code, "TRIPO_MISSING_PROMPT")
            self.assertIsNone(state.remote_glb_url)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    async def test_tripo_text_creates_task_without_image_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = TripoAdapter(api_key="test-key", cache_dir=Path(tmp))
            with mock.patch.object(
                adapter,
                "_create_text_task",
                mock.AsyncMock(return_value="task-text"),
            ) as create_text, mock.patch.object(
                adapter,
                "_upload_image",
                mock.AsyncMock(return_value="image-token"),
            ) as upload_image:
                state = await adapter.submit(
                    "job-text",
                    {"mode": "text-to-3d", "prompt": "  A bronze helmet  ", "quality": "high"},
                )
            self.assertEqual(state.status, "queued")
            self.assertEqual(state.remote_id, "task-text")
            create_text.assert_awaited_once_with("A bronze helmet")
            upload_image.assert_not_awaited()
            self.assertEqual(build_text_task_body("  A bronze helmet  "), {
                "type": "text_to_model",
                "prompt": "A bronze helmet",
            })

    async def test_tripo_text_poll_ready_downloads_glb(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            adapter = TripoAdapter(api_key="test-key", cache_dir=cache_dir)
            cached = cache_dir / "job-text.glb"
            cached.write_bytes(VALID_GLB)
            state = ProviderJobState(status="queued", progress=5, remote_id="task-text")
            with mock.patch.object(
                adapter,
                "_get_task",
                mock.AsyncMock(return_value={
                    "status": "succeeded",
                    "progress": 100,
                    "output": {"pbr_model": "https://example.test/model.glb"},
                }),
            ), mock.patch.object(
                adapter,
                "_download_glb",
                mock.AsyncMock(return_value=cached),
            ) as download:
                result = await adapter.poll("job-text", state)
            self.assertEqual(result.status, "ready")
            self.assertEqual(result.progress, 100)
            self.assertEqual(result.remote_glb_url, "https://example.test/model.glb")
            download.assert_awaited_once_with("job-text", "https://example.test/model.glb", cache_dir)

    async def test_external_http_adapter_requires_glb_url(self):
        adapter = ExternalHttp3DAdapter(api_url="http://127.0.0.1:9", api_key="test")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                await adapter.ensure_glb(
                    "job-http",
                    ProviderJobState(status="ready", progress=100, remote_glb_url=None),
                    Path(tmp),
                )

    async def test_job_store_delete_removes_job_and_cache_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "demo.glb"
            sample.write_bytes(VALID_GLB)
            cache_dir = root / "cache"
            cache_dir.mkdir()
            store = JobStore(ROOT, cache_dir, SampleGlbAdapter(sample))
            job = store.create(CreateJobRequest(mode="image-to-3d", image_base64="aGVsbG8="))
            other_id = "other-job"
            (cache_dir / f"{job.id}.glb").write_bytes(VALID_GLB)
            (cache_dir / f"{job.id}.glb.part").write_bytes(VALID_GLB)
            (cache_dir / f"{other_id}.glb").write_bytes(VALID_GLB)

            self.assertTrue(store.delete(job.id))
            self.assertIsNone(store.get(job.id))
            self.assertFalse((cache_dir / f"{job.id}.glb").exists())
            self.assertFalse((cache_dir / f"{job.id}.glb.part").exists())
            self.assertTrue((cache_dir / f"{other_id}.glb").exists())
            self.assertFalse(store.delete(job.id))


if __name__ == "__main__":
    unittest.main()
