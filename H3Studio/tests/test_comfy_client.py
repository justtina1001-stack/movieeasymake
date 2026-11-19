import asyncio
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web

from comfy_client import ComfyClient, ComfyExecutionError
from domain import TURBO_LORA_CANDIDATES, VIDEO_VAE_FILENAMES
from settings import ConnectionSettings


class ComfyClientLocalStartupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.engine = self.root / "ComfyUI"
        self.python = self.engine / ".venv/Scripts/python.exe"
        self.python.parent.mkdir(parents=True)
        self.python.touch()
        (self.engine / "main.py").touch()
        self.client = ComfyClient(ConnectionSettings(
            mode="local", base_url="http://127.0.0.1:8188", comfy_dir=str(self.engine),
            auto_start_local=True), self.root / "data")
        self.addCleanup(lambda: self.client.log_handle.close() if self.client.log_handle else None)

    async def test_local_torch_probe_has_longer_timeout_before_single_spawn(self):
        environment = {"ready": True, "executable": str(self.python)}
        with (patch.object(self.client, "is_ready", AsyncMock(side_effect=[False] * 6 + [True])),
              patch("comfy_client.asyncio.sleep", new=AsyncMock()),
              patch("comfy_client.inspect_python_candidates", return_value=environment) as inspect,
              patch("comfy_client.subprocess.Popen", return_value=Mock()) as spawn):
            await self.client.ensure_running()
        inspect.assert_called_once_with([
            self.python, self.engine / "venv/Scripts/python.exe",
            self.engine.parent / "python_embeded/python.exe"], ("torch",), timeout=180)
        spawn.assert_called_once()

    async def test_existing_engine_ready_during_retry_skips_probe_and_spawn(self):
        with (patch.object(self.client, "is_ready", AsyncMock(side_effect=[False, False, True])),
              patch("comfy_client.asyncio.sleep", new=AsyncMock()) as sleep,
              patch("comfy_client.inspect_python_candidates") as inspect,
              patch("comfy_client.subprocess.Popen") as spawn):
            await self.client.ensure_running()
        self.assertEqual(sleep.await_count, 2)
        inspect.assert_not_called()
        spawn.assert_not_called()

    async def test_failed_probe_stops_without_spawning_and_later_call_can_retry(self):
        with (patch.object(self.client, "is_ready", AsyncMock(return_value=False)) as ready,
              patch("comfy_client.asyncio.sleep", new=AsyncMock()),
              patch("comfy_client.inspect_python_candidates", side_effect=[
                  {"ready": False, "executable": None},
                  {"ready": True, "executable": str(self.python)}]) as inspect,
              patch("comfy_client.subprocess.Popen", return_value=Mock()) as spawn):
            with self.assertRaisesRegex(RuntimeError, "匯入逾時或相依套件問題") as raised:
                await self.client.ensure_running()
            self.assertNotIn("另一台電腦", str(raised.exception))
            self.assertEqual(inspect.call_count, 1)
            spawn.assert_not_called()
            self.assertFalse(self.client.is_starting)
            ready.side_effect = [False] * 6 + [True]
            await self.client.ensure_running()
        self.assertEqual(inspect.call_count, 2)
        self.assertTrue(all(call.kwargs["timeout"] == 180 for call in inspect.call_args_list))
        spawn.assert_called_once()

    async def test_remote_and_disabled_autostart_never_probe_local_python(self):
        for mode, automatic in [("remote", True), ("local", False)]:
            with self.subTest(mode=mode, automatic=automatic):
                self.client.mode, self.client.auto_start_local = mode, automatic
                with (patch.object(self.client, "is_ready", AsyncMock(return_value=False)),
                      patch("comfy_client.inspect_python_candidates") as inspect,
                      patch("comfy_client.subprocess.Popen") as spawn):
                    with self.assertRaises(RuntimeError):
                        await self.client.ensure_running()
                inspect.assert_not_called()
                spawn.assert_not_called()


class ComfyClientRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.history_calls = 0
        self.prompt_calls = 0
        self.history_override = None
        self.history_override_after = 1
        self.websocket_error = None
        app = web.Application()
        app.router.add_post("/prompt", self.prompt)
        app.router.add_get("/ws", self.websocket)
        app.router.add_get("/history/{prompt_id}", self.history)
        app.router.add_post("/interrupt", self.interrupt)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await self.site.start()
        port = self.site._server.sockets[0].getsockname()[1]
        self.temporary = tempfile.TemporaryDirectory()
        settings = ConnectionSettings(
            mode="remote",
            base_url=f"http://127.0.0.1:{port}",
            comfy_dir=self.temporary.name,
            auto_start_local=False,
        )
        self.client = ComfyClient(settings, Path(self.temporary.name))

    async def asyncTearDown(self):
        await self.runner.cleanup()
        self.temporary.cleanup()

    async def prompt(self, _request):
        self.prompt_calls += 1
        return web.json_response({"prompt_id": "prompt-1"})

    async def websocket(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if self.websocket_error:
            await ws.send_json({"type": "execution_error", "data": self.websocket_error})
        await ws.close()
        return ws

    async def history(self, _request):
        self.history_calls += 1
        if self.history_override is not None:
            return web.json_response({"prompt-1": self.history_override}
                                     if self.history_calls >= self.history_override_after else {})
        if self.history_calls < 3:
            return web.json_response({})
        return web.json_response({
            "prompt-1": {
                "outputs": {"15": {"images": [{"filename": "done.mp4", "subfolder": "H3Studio", "type": "output"}]}},
                "status": {"status_str": "success", "completed": True, "messages": []},
            }
        })

    async def interrupt(self, _request):
        return web.json_response({})

    async def test_closed_websocket_reconnects_and_uses_history_result(self):
        events = []

        async def progress(event):
            events.append(event)

        prompt_id, history = await asyncio.wait_for(
            self.client.run_prompt({}, progress, asyncio.Event()),
            timeout=8,
        )
        self.assertEqual(prompt_id, "prompt-1")
        self.assertEqual(self.client.history_state(history), "success")
        self.assertGreaterEqual(self.history_calls, 3)
        self.assertTrue(any("自動重連" in str(event.get("current_node")) for event in events))

    def test_history_error_extracts_comfy_exception(self):
        history = {
            "status": {
                "status_str": "error",
                "completed": True,
                "messages": [["execution_error", {"exception_message": "GPU out of memory"}]],
            }
        }
        self.assertEqual(self.client.history_state(history), "error")
        self.assertEqual(self.client.history_error(history), "GPU out of memory")

    def test_error_history_is_terminal_even_when_completed_is_false(self):
        for completed in (False, True):
            with self.subTest(completed=completed):
                self.assertEqual(self.client.history_state({"status": {
                    "status_str": "error", "completed": completed,
                }}), "error")
        for history in ({}, {"status": {}}, {"status": {"status_str": "success", "completed": False}}):
            self.assertEqual(self.client.history_state(history), "running")

    async def test_error_after_lost_websocket_preserves_node_and_never_resubmits(self):
        details = {"node_id": "16", "node_type": "SamplerCustomAdvanced",
                   "exception_type": "torch.OutOfMemoryError", "exception_message": "CUDA out of memory"}
        self.history_override_after = 2
        self.history_override = {"status": {"status_str": "error", "completed": False,
                                            "messages": [["execution_error", details]]}}
        events = []

        async def progress(event):
            events.append(event)

        with self.assertRaises(ComfyExecutionError) as caught:
            await asyncio.wait_for(self.client.run_prompt({}, progress, asyncio.Event()), timeout=2)
        self.assertEqual(str(caught.exception), details["exception_message"])
        self.assertEqual(caught.exception.node_id, "16")
        self.assertEqual(caught.exception.node_type, "SamplerCustomAdvanced")
        self.assertEqual(caught.exception.exception_type, "torch.OutOfMemoryError")
        self.assertEqual(self.prompt_calls, 1)
        self.assertEqual(self.history_calls, 2)

    async def test_websocket_error_keeps_original_diagnostics(self):
        self.history_override_after = 99
        self.history_override = {}
        self.websocket_error = {"prompt_id": "prompt-1", "node_id": "9", "node_type": "VAEDecode",
                                "exception_type": "torch.OutOfMemoryError", "exception_message": "GPU out of memory"}

        async def progress(_event):
            pass

        with self.assertRaises(ComfyExecutionError) as caught:
            await asyncio.wait_for(self.client.run_prompt({}, progress, asyncio.Event()), timeout=2)
        self.assertEqual(caught.exception.node_id, "9")
        self.assertEqual(caught.exception.node_type, "VAEDecode")
        self.assertEqual(str(caught.exception), "GPU out of memory")
        self.assertEqual(self.prompt_calls, 1)

    def test_decodes_comfy_preview_binary_messages(self):
        jpeg = b"\xff\xd8preview"
        decoded = self.client.decode_preview_message((1).to_bytes(4, "big") + (1).to_bytes(4, "big") + jpeg)
        self.assertEqual(decoded, (jpeg, "image/jpeg"))

        metadata = json.dumps({"image_type": "image/png"}).encode("utf-8")
        png = b"\x89PNGpreview"
        decoded = self.client.decode_preview_message(
            (4).to_bytes(4, "big") + len(metadata).to_bytes(4, "big") + metadata + png
        )
        self.assertEqual(decoded, (png, "image/png"))


class ComfyClientInventoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stats = {"system": {"comfyui_version": "0.37.0"}}
        self.stats_status = 200
        self.stats_invalid_json = False
        self.requests = Counter()
        self.authorization = []
        self.object_status = {}
        self.object_invalid_json = set()
        self.object_disconnect = set()
        self.object_payload = {}
        self.object_gate = None
        self.object_delay = 0
        self.object_started = asyncio.Event()
        self.object_active = 0
        self.object_peak = 0
        self.schemas = {
            "UNETLoader": {"input": {"required": {"unet_name": [[
                "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
            ]]}}},
            "CLIPLoader": {"input": {"required": {"clip_name": [["qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"]]}}},
            "VAELoader": {"input": {"required": {"vae_name": [["minimax_h3_video_vae_fp16.safetensors", "minimax_h3_audio_vae_fp32.safetensors"]]}}},
            "LoraLoaderModelOnly": {"input": {"required": {"lora_name": [[candidates[0] for candidates in TURBO_LORA_CANDIDATES.values()]]}}},
            "H3MemoryOptimization": {"input": {"required": {"model": ["MODEL"]}}},
            "MiniMaxH3SigmaShift": {"input": {"required": {"model": ["MODEL"]}}},
            "BlockSparseAttention": {"input": {"required": {"selection": ["COMFY_DYNAMICCOMBO_V3", {"options": [
                {"key": "sla", "inputs": {"required": {"keep_percent": ["FLOAT", {"default": 10.0}]}}},
            ]}]}}},
        }
        app = web.Application()
        app.router.add_get("/object_info/{node}", self.object_info)
        app.router.add_get("/system_stats", self.system_stats)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await self.site.start()
        port = self.site._server.sockets[0].getsockname()[1]
        self.temporary = tempfile.TemporaryDirectory()
        settings = ConnectionSettings(mode="remote", base_url=f"http://127.0.0.1:{port}",
                                      comfy_dir=self.temporary.name, auto_start_local=False,
                                      remote_access_token="inventory-test-token")
        self.client = ComfyClient(settings, Path(self.temporary.name))

    async def asyncTearDown(self):
        if self.object_gate is not None:
            self.object_gate.set()
        await self.runner.cleanup()
        self.temporary.cleanup()

    async def object_info(self, request):
        node = request.match_info["node"]
        self.requests[node] += 1
        self.authorization.append(request.headers.get("Authorization"))
        self.object_active += 1
        self.object_peak = max(self.object_peak, self.object_active)
        self.object_started.set()
        try:
            if self.object_gate is not None:
                await self.object_gate.wait()
            if self.object_delay:
                await asyncio.sleep(self.object_delay)
            if node in self.object_disconnect:
                request.transport.close()
                return web.Response()
            if node in self.object_invalid_json:
                return web.Response(text="{", content_type="application/json")
            # Comfy returns HTTP 200 with an empty object for unknown nodes.
            payload = self.object_payload.get(node, {node: self.schemas[node]} if node in self.schemas else {})
            return web.json_response(payload, status=self.object_status.get(node, 200))
        finally:
            self.object_active -= 1

    async def system_stats(self, request):
        self.requests["system_stats"] += 1
        self.authorization.append(request.headers.get("Authorization"))
        if self.stats_invalid_json:
            return web.Response(text="{", content_type="application/json")
        return web.json_response(self.stats, status=self.stats_status)

    def set_video_vaes(self, *precisions):
        self.schemas["VAELoader"]["input"]["required"]["vae_name"][0] = [
            *(VIDEO_VAE_FILENAMES[precision] for precision in precisions),
            "minimax_h3_audio_vae_fp32.safetensors",
        ]

    async def test_fp16_only_is_ready_and_loader_schemas_are_fetched_once(self):
        inventory = await self.client.model_inventory()
        self.assertTrue(inventory["video_vae"])
        self.assertTrue(inventory["video_vae_fp16"])
        self.assertFalse(inventory["video_vae_int8"])
        self.assertTrue(inventory["video_vae_int8_supported"])
        self.assertTrue(inventory["audio_vae"])
        self.assertEqual(self.requests["VAELoader"], 1)
        self.assertEqual(self.requests["UNETLoader"], 1)
        self.assertEqual(self.requests["system_stats"], 1)
        self.assertEqual(set(self.authorization), {"Bearer inventory-test-token"})

    async def test_int8_only_is_ready_on_tested_or_newer_core(self):
        self.set_video_vaes("int8")
        for version in ("0.37.0", "v0.37.0", "0.37.0dev+g123abc", "0.37.0.dev1", "0.38.0", "1.0.0"):
            with self.subTest(version=version):
                self.stats = {"system": {"comfyui_version": version}}
                inventory = await self.client.model_inventory(refresh=True)
                self.assertTrue(inventory["video_vae"])
                self.assertTrue(inventory["video_vae_int8"])
                self.assertTrue(inventory["video_vae_int8_supported"])
                self.assertFalse(inventory["video_vae_fp16"])

    async def test_both_video_vaes_remain_visible(self):
        self.set_video_vaes("int8", "fp16")
        inventory = await self.client.model_inventory()
        self.assertTrue(inventory["video_vae"])
        self.assertTrue(inventory["video_vae_int8"])
        self.assertTrue(inventory["video_vae_fp16"])
        self.assertTrue(inventory["video_vae_int8_supported"])

    async def test_old_or_unknown_core_requires_fp16(self):
        for version in ("0.36.0", "0.36.9dev+g123abc", "unknown", "0.37", "0.37.0garbage", "", None):
            with self.subTest(version=version):
                self.stats = {"system": {"comfyui_version": version}}
                self.set_video_vaes("int8")
                inventory = await self.client.model_inventory(refresh=True)
                self.assertTrue(inventory["video_vae_int8"])
                self.assertFalse(inventory["video_vae_int8_supported"])
                self.assertFalse(inventory["video_vae"])
                self.set_video_vaes("int8", "fp16")
                inventory = await self.client.model_inventory(refresh=True)
                self.assertTrue(inventory["video_vae"])
                self.assertTrue(inventory["video_vae_fp16"])
                self.assertFalse(inventory["video_vae_int8_supported"])

    async def test_unknown_stats_shape_preserves_fp16_inventory(self):
        for stats in ({}, {"system": None}, {"system": []}, []):
            with self.subTest(stats=stats):
                self.stats = stats
                inventory = await self.client.model_inventory(refresh=True)
                self.assertTrue(inventory["video_vae"])
                self.assertTrue(inventory["video_vae_fp16"])
                self.assertFalse(inventory["video_vae_int8_supported"])

    async def test_stats_error_preserves_known_inventory(self):
        for stats_status, invalid_json in ((503, False), (503, True), (200, True)):
            with self.subTest(stats_status=stats_status, invalid_json=invalid_json):
                self.stats_status = stats_status
                self.stats_invalid_json = invalid_json
                inventory = await self.client.model_inventory(refresh=True)
                self.assertTrue(inventory["video_vae"])
                self.assertTrue(inventory["video_vae_fp16"])
                self.assertTrue(inventory["audio_vae"])
                self.assertTrue(inventory["h3_memory_optimization"])
                self.assertFalse(inventory["video_vae_int8_supported"])
                self.assertIsNone(self.client._model_cache)

    async def test_inventory_cache_is_defensive_and_refresh_updates_models_and_version(self):
        inventory = await self.client.model_inventory()
        calls = self.requests.copy()
        inventory["video_vae_fp16"] = False
        self.set_video_vaes("int8")
        self.stats = {"system": {"comfyui_version": "0.36.0"}}
        cached = await self.client.model_inventory()
        self.assertEqual(self.requests, calls)
        self.assertTrue(cached["video_vae_fp16"])
        self.assertFalse(cached["video_vae_int8"])
        self.assertTrue(cached["video_vae_int8_supported"])
        refreshed = await self.client.model_inventory(refresh=True)
        self.assertTrue(refreshed["video_vae_int8"])
        self.assertFalse(refreshed["video_vae_fp16"])
        self.assertFalse(refreshed["video_vae_int8_supported"])
        self.assertFalse(refreshed["video_vae"])
        self.assertEqual(self.requests["VAELoader"], 2)
        self.assertEqual(self.requests["system_stats"], 2)

    async def test_overlapping_refreshes_share_bounded_parallel_requests(self):
        self.object_gate = asyncio.Event()
        calls = [asyncio.create_task(self.client.model_inventory(refresh=refresh)) for refresh in (False, True, False)]
        await asyncio.wait_for(self.object_started.wait(), 1)
        # Hold actual HTTP requests open so the concurrency limit is observable.
        await asyncio.sleep(0.03)
        self.assertEqual(self.object_active, 4)
        self.object_gate.set()
        results = await asyncio.wait_for(asyncio.gather(*calls), 2)
        self.assertEqual(self.object_peak, 4)
        self.assertTrue(all(value["video_vae_fp16"] for value in results))
        self.assertTrue(all(count == 1 for count in self.requests.values()))
        self.assertEqual(self.requests["LoraLoaderModelOnly"], 1)
        results[0]["video_vae_fp16"] = False
        self.assertTrue(results[1]["video_vae_fp16"])

    async def test_cancelled_waiter_does_not_cancel_other_inventory_callers(self):
        self.object_gate = asyncio.Event()
        abandoned = asyncio.create_task(self.client.model_inventory())
        remaining = asyncio.create_task(self.client.model_inventory())
        await asyncio.wait_for(self.object_started.wait(), 1)
        abandoned.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await abandoned
        self.object_gate.set()
        inventory = await asyncio.wait_for(remaining, 2)
        self.assertTrue(inventory["video_vae_fp16"])
        self.assertEqual(self.requests["VAELoader"], 1)
        self.assertEqual(self.requests["system_stats"], 1)

    async def test_object_info_failures_never_cache_an_incomplete_snapshot(self):
        for failure in ("http", "disconnect", "json", "shape", "node_shape"):
            with self.subTest(failure=failure):
                self.client._model_cache = None
                self.object_status = {"VAELoader": 503} if failure == "http" else {}
                self.object_disconnect = {"VAELoader"} if failure == "disconnect" else set()
                self.object_invalid_json = {"VAELoader"} if failure == "json" else set()
                self.object_payload = {"VAELoader": []} if failure == "shape" else (
                    {"VAELoader": {"VAELoader": None}} if failure == "node_shape" else {})
                with self.assertRaisesRegex(RuntimeError, "暫時無法讀取引擎模型清單"):
                    await self.client.model_inventory()
                self.assertIsNone(self.client._model_cache)
        self.object_payload = {}
        recovered = await self.client.model_inventory()
        self.assertTrue(recovered["video_vae_fp16"])
        self.assertIsNotNone(self.client._model_cache)

    async def test_forced_refresh_failure_does_not_return_stale_success(self):
        await self.client.model_inventory()
        old_cache = self.client._model_cache
        self.object_status["VAELoader"] = 503
        with self.assertRaises(RuntimeError):
            await self.client.model_inventory(refresh=True)
        self.assertIs(self.client._model_cache, old_cache)
        self.client._model_cache = (0, old_cache[1])
        with self.assertRaises(RuntimeError):
            await self.client.model_inventory()
        self.object_status.clear()
        self.set_video_vaes("int8")
        recovered = await self.client.model_inventory()
        self.assertTrue(recovered["video_vae_int8"])
        self.assertFalse(recovered["video_vae_fp16"])

    async def test_inventory_deadline_covers_the_whole_probe_and_allows_retry(self):
        # Each response is healthy within its own timeout; their combined waves
        # exceed the probe budget, which must apply to the entire refresh.
        self.object_delay = 0.25
        with patch("comfy_client.MODEL_INVENTORY_TIMEOUT", 0.8):
            with self.assertRaisesRegex(RuntimeError, "暫時無法讀取引擎模型清單"):
                await asyncio.wait_for(self.client.model_inventory(), 2)
        self.assertIsNone(self.client._model_cache)
        self.assertIsNone(self.client._model_inventory_task)
        self.assertGreater(sum(self.requests.values()), 4)
        self.object_delay = 0
        recovered = await asyncio.wait_for(self.client.model_inventory(), 2)
        self.assertTrue(recovered["video_vae_fp16"])

    async def test_reconfigured_connection_cannot_publish_an_old_probe(self):
        self.object_gate = asyncio.Event()
        old = asyncio.create_task(self.client.model_inventory())
        await asyncio.wait_for(self.object_started.wait(), 1)
        self.client.configure(ConnectionSettings(
            mode="remote", base_url=self.client.base_url, comfy_dir=self.temporary.name,
            auto_start_local=False, remote_access_token="new-test-token"))
        self.object_gate.set()
        with self.assertRaisesRegex(RuntimeError, "引擎連線設定已變更"):
            await asyncio.wait_for(old, 2)
        self.assertIsNone(self.client._model_cache)
        self.assertTrue((await self.client.model_inventory())["video_vae_fp16"])

    async def test_missing_sparse_node_does_not_hide_independent_memory(self):
        inventory = await self.client.model_inventory()
        self.assertTrue(inventory["h3_memory_optimization"])
        self.assertFalse(inventory["h3_optimizations"])
        self.assertTrue(inventory["h3_sla_attention"])
        self.assertTrue(inventory["h3_sigma_shift"])
        for key in ("fl2v_768_sla", "fl2v_768_audio_v12", "ref2v_768_quality_v10"):
            self.assertTrue(inventory[f"turbo_{key}"])
            self.assertEqual(await self.client.resolve_turbo_lora(key), TURBO_LORA_CANDIDATES[key][0])

    async def test_sla_requires_correct_dynamic_schema_not_just_http_200(self):
        await self.client.model_inventory()
        self.schemas["BlockSparseAttention"] = {"input": {"required": {"selection": [["sol-attn"]]}}}
        self.assertFalse((await self.client.model_inventory(refresh=True))["h3_sla_attention"])
        del self.schemas["H3MemoryOptimization"]
        self.assertFalse((await self.client.model_inventory(refresh=True))["h3_memory_optimization"])


if __name__ == "__main__":
    unittest.main()
