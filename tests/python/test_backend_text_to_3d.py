import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.gradio_glb_validation import validate_glb
from backend.app.job_store import JobStore
from backend.app.models import CreateJobRequest, JobStatus
from backend.app.provider import ProviderJobState, SampleGlbAdapter
from backend.app.tripo_adapter import TripoAdapter

VALID_GLB = b"glTF" + b"\x02\x00\x00\x00" + b"\x0c\x00\x00\x00"


class TextTo3DValidationTests(unittest.TestCase):
    def test_text_mode_rejects_missing_or_blank_prompt(self):
        for kwargs in ({"mode": "text-to-3d"}, {"mode": "text", "prompt": "   "}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValidationError):
                    CreateJobRequest(**kwargs)

    def test_text_mode_trims_prompt_and_keeps_quality_style(self):
        request = CreateJobRequest(
            mode="text",
            prompt="  A faceted bronze helmet  ",
            quality="high",
            style="low-poly",
        )
        self.assertEqual(request.mode.value, "text-to-3d")
        self.assertEqual(request.prompt, "A faceted bronze helmet")
        self.assertEqual(request.quality, "high")
        self.assertEqual(request.style, "low-poly")

    def test_text_mode_prompt_length_limit(self):
        self.assertEqual(
            CreateJobRequest(mode="text", prompt="x" * 700).prompt,
            "x" * 700,
        )
        with self.assertRaises(ValidationError):
            CreateJobRequest(mode="text", prompt="x" * 701)

    def test_image_mode_still_allows_empty_prompt(self):
        request = CreateJobRequest(mode="image", image_base64="aGVsbG8=")
        self.assertEqual(request.mode.value, "image-to-3d")
        self.assertEqual(request.prompt, "")


class TextTo3DCacheGuardTests(unittest.IsolatedAsyncioTestCase):
    async def _advance_to_ready(self, adapter, job_id):
        state = await adapter.submit(job_id, {"mode": "text-to-3d", "prompt": "A crystal"})
        self.assertEqual(state.status, "queued")
        for _ in range(6):
            state = await adapter.poll(job_id, state)
            if state.status == "ready":
                break
        self.assertEqual(state.status, "ready")
        return state

    async def test_sample_text_rejects_invalid_demo_glb_without_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "demo.glb"
            sample.write_bytes(b"not-a-glb-file")
            cache_dir = root / "cache"
            adapter = SampleGlbAdapter(sample)

            state = await self._advance_to_ready(adapter, "job-text-invalid")
            with self.assertRaises(ValueError):
                await adapter.ensure_glb("job-text-invalid", state, cache_dir)

            self.assertEqual([p.name for p in cache_dir.iterdir()], [])
            self.assertFalse((cache_dir / "job-text-invalid.glb").exists())

    async def test_sample_text_missing_demo_glb_fails_without_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache_dir = root / "cache"
            adapter = SampleGlbAdapter(root / "missing.glb")

            state = await adapter.poll(
                "job-text-missing",
                ProviderJobState(status="queued", progress=5),
            )
            self.assertEqual(state.status, "failed")
            self.assertEqual(state.error_code, "DEMO_GLB_NOT_FOUND")
            self.assertIsNone(state.remote_glb_url)
            with self.assertRaises(FileNotFoundError):
                await adapter.ensure_glb("job-text-missing", state, cache_dir)
            self.assertFalse((cache_dir / "job-text-missing.glb").exists())

    async def test_job_store_text_ready_requires_valid_cached_glb(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "demo.glb"
            sample.write_bytes(VALID_GLB)
            cache_dir = root / "cache"
            cache_dir.mkdir()
            store = JobStore(ROOT, cache_dir, SampleGlbAdapter(sample))
            job = store.create(CreateJobRequest(mode="text", prompt="A crystal"))

            # A ready provider result without a valid cached GLB must fail, not serve a demo fallback.
            failed = store.set_provider_state(
                job.id,
                ProviderJobState(status="ready", progress=100, remote_id=job.id),
            )
            self.assertIsNotNone(failed)
            self.assertEqual(failed.status, JobStatus.FAILED)
            self.assertEqual(failed.error_code, "GLB_DOWNLOAD_FAILED")
            self.assertIsNone(failed.asset)
            self.assertFalse((cache_dir / f"{job.id}.glb").exists())

            # Corrupt cache must be removed and the job failed.
            corrupt = cache_dir / f"{job.id}.glb"
            corrupt.write_bytes(b"tampered")
            failed = store.set_provider_state(
                job.id,
                ProviderJobState(status="ready", progress=100, remote_id=job.id),
            )
            self.assertEqual(failed.status, JobStatus.FAILED)
            self.assertEqual(failed.error_code, "GLB_DOWNLOAD_FAILED")
            self.assertFalse(corrupt.exists())
            self.assertTrue(validate_glb(sample))

    async def test_job_store_delete_text_job_purges_only_own_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "demo.glb"
            sample.write_bytes(VALID_GLB)
            cache_dir = root / "cache"
            cache_dir.mkdir()
            store = JobStore(ROOT, cache_dir, SampleGlbAdapter(sample))
            job = store.create(CreateJobRequest(mode="text", prompt="A crystal"))
            other_id = "other-text-job"
            (cache_dir / f"{job.id}.glb").write_bytes(VALID_GLB)
            (cache_dir / f"{job.id}.glb.part").write_bytes(VALID_GLB)
            (cache_dir / f"{job.id}.deadbeef.part").write_bytes(VALID_GLB)
            (cache_dir / f"{other_id}.glb").write_bytes(VALID_GLB)

            self.assertTrue(store.delete(job.id))
            self.assertIsNone(store.get(job.id))
            self.assertFalse((cache_dir / f"{job.id}.glb").exists())
            self.assertFalse((cache_dir / f"{job.id}.glb.part").exists())
            self.assertFalse((cache_dir / f"{job.id}.deadbeef.part").exists())
            self.assertTrue((cache_dir / f"{other_id}.glb").exists())

            # Cache guard against path traversal in job_id.
            remove_attempt = store.delete("../other-text-job")
            self.assertFalse(remove_attempt)
            self.assertTrue((cache_dir / f"{other_id}.glb").exists())

    async def test_tripo_text_without_api_key_has_no_cache_or_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            env = {
                "UPSTREAM_3D_PROVIDER": "sample",
                "TRIPO_API_KEY": "",
                "TRIPO_API_BASE_URL": "",
            }
            with mock.patch.dict(os.environ, env, clear=True):
                adapter = TripoAdapter(api_key="", cache_dir=cache_dir)
            state = await adapter.submit(
                "job-text-tripo",
                {"mode": "text-to-3d", "prompt": "A crystal"},
            )
            self.assertEqual(state.status, "failed")
            self.assertEqual(state.error_code, "TRIPO_API_KEY_MISSING")
            self.assertIsNone(state.remote_glb_url)
            self.assertEqual(list(cache_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
