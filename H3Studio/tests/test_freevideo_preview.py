"""The preview is a resumable stage and only explicit confirmation runs pass two."""

import asyncio
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

import app as studio
from comfy_client import ComfyExecutionError
from domain import RequestError, compile_request
from video_models import VIDEO_MODEL_FREEVIDEO


PREVIEW_OUTPUT = {"filename": "video.mp4", "subfolder": f"FreeVideo/2026-11-19/{'a' * 32}", "type": "output"}
REFINED_OUTPUT = {**PREVIEW_OUTPUT, "subfolder": f"FreeVideo/2026-11-19/{'b' * 32}"}
PREVIEW_PATH = f"{PREVIEW_OUTPUT['subfolder']}/{PREVIEW_OUTPUT['filename']}"
READY = {"freevideo_nodes_ready": True, "freevideo_runtime_ready": True, "freevideo_preview_supported": True}


def payload(**changes):
    return {"video_model": VIDEO_MODEL_FREEVIDEO, "mode": "t2v", "duration": 5, "seed": 98271,
            "prompt": "A toy robot slowly waves.", "freevideo_quality": "medium", "freevideo_preview_first": True,
            **changes}


def history(graph, output):
    preview = graph["2"]["inputs"]["preview"]
    return {"prompt": [0, "prompt-id", copy.deepcopy(graph)],
            "status": {"status_str": "success", "completed": True, "messages": []},
            "outputs": {"2": {"images": [output], "freevideo_summary": [{"preview": preview,
                "upscaled_preview": not preview, "video": f"{output['subfolder']}/{output['filename']}",
                "preview_geometry": {"width": 576, "height": 320}}]}}}


class FreeVideoPreviewCompileTests(unittest.TestCase):
    def test_preview_rejects_unstageable_quality_models_and_workspaces(self):
        for bad in (dict(freevideo_preview_first="true"), dict(freevideo_quality="high"), dict(video_model="h3"),
                    dict(mode="replace"), dict(mode="extend"), dict(prompt_profile="shortfilm")):
            with self.subTest(bad=bad), self.assertRaises(RequestError):
                compile_request(payload(**bad))


class FreeVideoPreviewAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.enterContext(patch.multiple(studio, DATA_DIR=root, ASSET_DIR=root / "assets", JOB_DIR=root / "jobs",
                                         OUTPUT_DIR=root / "outputs", CONFIG_PATH=root / "config.json"))
        self.app = studio.create_app()
        self.app.on_startup.clear()
        self.jobs = self.app["jobs"]
        self.comfy = self.jobs.comfy
        self.comfy.ensure_running = AsyncMock()
        self.comfy.model_inventory = AsyncMock(return_value=READY)
        self.comfy.upload_asset = AsyncMock(return_value="h3studio/source/anchor.png")
        self.comfy.fetch_output = AsyncMock(return_value=(b"video-file-contents", "video/mp4"))
        self.refine_started = asyncio.Event()
        self.refine_finish = asyncio.Event()

        async def render(graph, progress, cancel_event, **options):
            is_preview = graph["2"]["inputs"]["preview"] is True
            prompt = "preview-prompt" if is_preview else "refine-prompt"
            await progress({"prompt_id": prompt, "status": "running"})
            if not is_preview:
                self.refine_started.set()
                await self.refine_finish.wait()
            return prompt, history(graph, PREVIEW_OUTPUT if is_preview else REFINED_OUTPUT)

        self.comfy.run_prompt = AsyncMock(side_effect=render)
        self.client = TestClient(TestServer(self.app))
        self.addAsyncCleanup(self.client.close)
        self.addCleanup(self.refine_finish.set)
        await self.client.start_server()

    async def create_preview(self, raw):
        response = await self.client.post("/api/compile", json=raw)
        self.assertEqual(response.status, 200, await response.text())
        reviewed = await response.json()
        self.assertTrue(reviewed["freevideo_preview_first"])
        self.assertEqual(reviewed["freevideo_preview_upscale_factor"], 2)
        body = {**reviewed["prepared_payload"], "review_receipt": reviewed["review_receipt"]}
        response = await self.client.post("/api/render", json=body)
        self.assertEqual(response.status, 202, await response.text())
        job = await response.json()
        self.assertEqual(job["freevideo_stage"], "preview")
        await self.jobs.tasks[job["id"]]
        response = await self.client.get(f"/api/jobs/{job['id']}")
        result = await response.json()
        self.assertEqual(result["status"], "completed", result.get("error"))
        return reviewed, result

    async def test_preview_then_one_refinement_after_confirmation_and_restart(self):
        restored_asset = "1" * 32
        image_path = studio.ASSET_DIR / "anchor.png"
        Image.new("RGB", (64, 64), (28, 88, 88)).save(image_path)
        path_for = self.enterContext(patch.object(self.jobs.assets, "path_for",
                                                  return_value=image_path))
        reviewed, preview = await self.create_preview(payload(mode="fl2va", first_image_asset_id=restored_asset))
        source_id = preview["id"]
        route = f"/api/jobs/{source_id}/refine"
        self.assertTrue(preview["freevideo_can_refine"])
        self.assertEqual((preview["width"], preview["height"]), (reviewed["width"], reviewed["height"]))
        self.assertEqual((preview["freevideo_preview_width"], preview["freevideo_preview_height"]), (576, 320))
        self.assertEqual(self.comfy.run_prompt.await_count, 1)
        preview_graph = self.comfy.run_prompt.await_args.args[0]
        self.assertEqual(set(preview_graph), {"1", "2"})
        self.assertIs(preview_graph["2"]["inputs"]["preview"], True)
        self.assertEqual(preview_graph["2"]["inputs"]["upscale_factor"], "2")
        options = await self.client.get("/api/jobs/options")
        self.assertEqual(await options.json(), [])
        for invalid in ({}, {"confirmed": False}, {"confirmed": True, "refine_from": "arbitrary.mp4"},
                        {"confirmed": True, "prompt": "different"}):
            response = await self.client.post(route, json=invalid)
            self.assertEqual(response.status, 409)
        self.assertEqual(self.comfy.run_prompt.await_count, 1)

        # The engine retains the preview's own exported assets and no longer
        # requires a live browser or the original Studio file to refine.
        path_for.side_effect = RequestError("asset removed")
        reloaded = studio.JobManager(self.jobs.assets, self.comfy)
        self.jobs.jobs = reloaded.jobs
        responses = await asyncio.gather(*(self.client.post(route, json={"confirmed": True}) for _ in range(2)))
        for response in responses:
            self.assertEqual(response.status, 202, await response.text())
        children = [await response.json() for response in responses]
        self.assertEqual(children[0]["id"], children[1]["id"])
        child = children[0]
        self.assertEqual(child["freevideo_stage"], "refinement")
        self.assertEqual(child["freevideo_source_preview_id"], source_id)
        await asyncio.wait_for(self.refine_started.wait(), 2)
        with self.assertRaises(RequestError):
            self.jobs.delete_job(source_id)
        self.refine_finish.set()
        await self.jobs.tasks[child["id"]]
        self.assertEqual(self.jobs.jobs[child["id"]]["status"], "completed")
        refine_graph = self.comfy.run_prompt.await_args.args[0]
        self.assertEqual(set(refine_graph), {"2"})
        self.assertEqual(refine_graph["2"]["inputs"], {**{key: value for key, value in preview_graph["2"]["inputs"].items()
            if key != "media"}, "preview": False, "refine_from": PREVIEW_PATH})
        self.comfy.upload_asset.assert_awaited_once()
        self.assertEqual(self.comfy.fetch_output.await_args_list[0].kwargs, {"prompt_id": "preview-prompt"})
        self.assertEqual(self.comfy.fetch_output.await_args_list[1].kwargs, {"prompt_id": "refine-prompt"})

        self.jobs.jobs = studio.JobManager(self.jobs.assets, self.comfy).jobs
        post = await self.client.post(route, json={"confirmed": True})
        self.assertEqual((await post.json())["id"], child["id"])
        result = await self.client.get(f"/api/jobs/{source_id}")
        result = await result.json()
        self.assertEqual((result["freevideo_refinement_job_id"], result["freevideo_can_refine"]), (child["id"], False))
        self.assertEqual(self.comfy.run_prompt.await_count, 2)
        options = await self.client.get("/api/jobs/options")
        self.assertEqual([job["id"] for job in await options.json()], [child["id"]])

    async def test_engine_change_or_missing_capability_stops_the_stage(self):
        self.comfy.model_inventory.return_value = {**READY, "freevideo_preview_supported": False}
        response = await self.client.post("/api/render", json=payload())
        self.assertEqual(response.status, 400)
        self.assertEqual(self.jobs.jobs, {})
        self.comfy.model_inventory.return_value = READY
        _, preview = await self.create_preview(payload())
        self.comfy.base_url = "http://127.0.0.1:8189"
        response = await self.client.post(f"/api/jobs/{preview['id']}/refine", json={"confirmed": True})
        self.assertEqual(response.status, 409)
        self.comfy.run_prompt.assert_awaited_once()

    async def test_fast_pack_loss_prevents_review_and_render(self):
        raw = payload(freevideo_quality="fast", freevideo_preview_first=False)
        response = await self.client.post("/api/compile", json=raw)
        self.assertEqual(response.status, 400, await response.text())
        self.assertIn("install-fast", (await response.json())["error"])
        self.comfy.model_inventory.return_value = {**READY, "freevideo_fast_supported": True}
        response = await self.client.post("/api/compile", json=raw)
        self.assertEqual(response.status, 200, await response.text())
        reviewed = await response.json()
        self.assertEqual(reviewed["freevideo_quality"], "fast")
        self.assertEqual(reviewed["steps"], 2)
        self.comfy.model_inventory.return_value = READY
        response = await self.client.post("/api/render", json={**reviewed["prepared_payload"],
                                                               "review_receipt": reviewed["review_receipt"]})
        self.assertEqual(response.status, 400, await response.text())
        self.assertFalse(self.jobs.jobs)
        self.comfy.run_prompt.assert_not_awaited()

    async def test_confirmed_engine_failure_keeps_preview_available(self):
        _, preview = await self.create_preview(payload(export_frames=True, retime_duration=2))
        self.assertNotIn("frame_sequence", preview)
        self.assertNotIn("retimed", preview)
        self.comfy.run_prompt.side_effect = ComfyExecutionError("The engine could not finish this refinement.")
        response = await self.client.post(f"/api/jobs/{preview['id']}/refine", json={"confirmed": True})
        child = await response.json()
        await self.jobs.tasks[child["id"]]
        self.assertEqual(self.jobs.jobs[child["id"]]["status"], "failed")
        self.assertTrue(self.jobs.public_job(self.jobs.jobs[preview["id"]])["freevideo_can_refine"])
        self.assertTrue(self.jobs.local_output_path(self.jobs.jobs[preview["id"]]).is_file())
