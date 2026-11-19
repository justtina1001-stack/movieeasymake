import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aiohttp import web

from comfy_client import ComfyClient
from domain import RequestError, VIDEO_VAE_FILENAMES, build_workflow, compile_request, resolve_video_vae, validate_runtime_inventory
from effects_spec import build_effect_generation_payload, normalize_effect_spec, validate_effect_compiled
from settings import ConnectionSettings
from shortfilm import ShortFilmError, compile_shot_payload, new_project, new_scene, new_shot
from tests.test_fasth3_video import native_schemas
from video_models import (DMAD_H3_LORA_FILENAME, H3_MEMORY_OPTIMIZATION_SETTINGS, VIDEO_MODELS, VIDEO_MODES,
                          VIDEO_MODEL_DMAD, VIDEO_MODEL_FAST, video_model_profiles)


def payload(**overrides):
    return dict({"video_model": VIDEO_MODEL_DMAD, "mode": "t2v",
                 "prompt": "At dusk, a red paper pinwheel turns slowly on a garden bench.",
                 "duration": 5, "megapixels": 0.4, "seed": 42}, **overrides)


def ready_inventory():
    return {key: True for key in (VIDEO_MODEL_DMAD, "fl2va", "text_encoder", "audio_vae",
                                   "video_vae_fp16", "dmad_h3_nodes_ready", "dmad_h3_memory_node_ready")}


def dmad_profile(inventory):
    return next(profile for profile in video_model_profiles(inventory) if profile["id"] == VIDEO_MODEL_DMAD)


class DMADH3WorkflowTests(unittest.TestCase):
    def test_released_stock_recipe_and_matched_fasth3_inputs(self):
        compiled = compile_request(payload(steps=25, scheduler="karras"))
        fast = compile_request(payload(video_model=VIDEO_MODEL_FAST))
        self.assertEqual((compiled.prompt, compiled.width, compiled.height, compiled.length, compiled.seed),
                         (fast.prompt, 864, 480, 124, fast.seed))
        self.assertEqual((compiled.steps, compiled.sampler_name, compiled.scheduler), (8, "lcm", "simple"))
        self.assertEqual((compiled.shift_video, compiled.shift_audio), (12, 2))
        graph = build_workflow(compiled, {}, "dmad")
        nodes = {node["class_type"]: (key, node["inputs"]) for key, node in graph.items()}
        self.assertNotIn("CFGGuider", nodes)
        self.assertNotIn("H3MemoryOptimization", nodes)
        self.assertEqual(nodes["UNETLoader"][1]["unet_name"], "minimax_h3_fl2va_pruned_int8_convrot.safetensors")
        self.assertEqual(nodes["LoraLoaderModelOnly"][1], {"model": [nodes["UNETLoader"][0], 0],
                         "lora_name": DMAD_H3_LORA_FILENAME, "strength_model": 1.0})
        self.assertEqual(nodes["MiniMaxH3SigmaShift"][1], {"model": [nodes["LoraLoaderModelOnly"][0], 0],
                                                          "shift_video": 12, "shift_audio": 2})
        shifted_model = [nodes["MiniMaxH3SigmaShift"][0], 0]
        self.assertEqual(nodes["BasicScheduler"][1], {"model": shifted_model, "steps": 8,
                                                        "scheduler": "simple", "denoise": 1.0})
        self.assertEqual(nodes["BasicGuider"][1]["model"], shifted_model)
        self.assertEqual(nodes["KSamplerSelect"][1]["sampler_name"], "lcm")
        conditioning = nodes["MiniMaxH3ImageToVideo"][1]
        self.assertEqual(set(conditioning), {"clip", "vae", "prompt", "width", "height", "length"})
        clip_id = conditioning["clip"][0]
        self.assertEqual(graph[clip_id]["inputs"]["clip_name"], "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors")
        self.assertEqual(graph[conditioning["vae"][0]]["inputs"]["vae_name"], VIDEO_VAE_FILENAMES["fp16"])
        self.assertEqual(graph[nodes["VAEDecodeAudio"][1]["vae"][0]]["inputs"]["vae_name"],
                         "minimax_h3_audio_vae_fp32.safetensors")
        self.assertEqual(nodes["CreateVideo"][1]["audio"], [nodes["VAEDecodeAudio"][0], 0])

    def test_rejects_media_and_incompatible_preferences_or_frozen_settings(self):
        for mode in VIDEO_MODES:
            if mode != "t2v":
                with self.subTest(mode=mode), self.assertRaisesRegex(RequestError, "只支援文生"):
                    compile_request(payload(mode=mode))
        for changes in ({"first_image_asset_id": "a" * 32}, {"last_image_asset_id": "b" * 32},
                        {"references": [{"image_asset_ids": ["c" * 32]}]}, {"continuation_merge": True},
                        {"video_vae": "int8"}, {"quality_mode": "turbo"}, {"memory_optimization": True},
                        {"custom_loras": [{"name": "custom.safetensors", "strength": 0.7}]}):
            with self.subTest(changes=changes), self.assertRaisesRegex(RequestError, "DMAD"):
                compile_request(payload(**changes))
        with self.assertRaisesRegex(RequestError, "DMAD"):
            compile_request(payload(video_model="h3", custom_loras=[{"name": DMAD_H3_LORA_FILENAME, "strength": 1.0}]))
        recipe = compile_request(payload())
        for changes in ({"steps": 4}, {"sampler_name": "euler"}, {"shift_audio": 3},
                        {"model_adapter": DMAD_H3_LORA_FILENAME.replace("8step", "4step")},
                        {"model_adapter_strength": 0.75}, {"manual_sigmas": [1, 0]},
                        {"reference_audios": ["a" * 32]}):
            with self.subTest(changes=changes), self.assertRaisesRegex(RequestError, "DMAD"):
                build_workflow(replace(recipe, **changes), {}, "tampered")

    def test_inventory_and_duration_specific_author_memory_patch(self):
        inventory = ready_inventory()
        self.assertEqual([profile["id"] for profile in video_model_profiles(inventory)], list(VIDEO_MODELS))
        profile = dmad_profile(inventory)
        self.assertEqual(profile["modes"], ["t2v"])
        self.assertTrue(profile["dmad_h3_long_duration_supported"])
        stock = compile_request(payload())
        extended = compile_request(payload(duration=15))
        self.assertEqual(resolve_video_vae(stock, {**inventory, "video_vae_int8": True, "video_vae_int8_supported": True}),
                         VIDEO_VAE_FILENAMES["fp16"])
        for item in (stock, extended):
            validate_runtime_inventory(item, inventory)
        for key in set(inventory) - {"dmad_h3_memory_node_ready"}:
            with self.subTest(key=key), self.assertRaisesRegex(RequestError, "DMAD"):
                validate_runtime_inventory(stock, {**inventory, key: False})
        inventory["dmad_h3_memory_node_ready"] = False
        self.assertFalse(dmad_profile(inventory)["dmad_h3_long_duration_supported"])
        validate_runtime_inventory(stock, inventory)
        with self.assertRaisesRegex(RequestError, "省顯存節點"):
            validate_runtime_inventory(extended, inventory)
        self.assertEqual(extended.length, 362)
        graph = build_workflow(extended, {}, "long")
        nodes = {node["class_type"]: (key, node["inputs"]) for key, node in graph.items()}
        self.assertEqual(nodes["H3MemoryOptimization"][1],
                         {"model": [nodes["MiniMaxH3SigmaShift"][0], 0], **H3_MEMORY_OPTIMIZATION_SETTINGS})
        self.assertEqual(nodes["BasicGuider"][1]["model"], [nodes["H3MemoryOptimization"][0], 0])
        self.assertEqual(nodes["BasicScheduler"][1]["model"], [nodes["H3MemoryOptimization"][0], 0])

    def test_text_only_shortfilm_and_effects_preserve_generation_intent(self):
        project = new_project("Paper windmill")
        project.update(video_model=VIDEO_MODEL_DMAD, video_vae="int8", memory_optimization=True)
        scene, shot = new_scene(), new_shot()
        shot["action"] = payload()["prompt"]
        scene["shots"].append(shot)
        project["scenes"].append(scene)
        raw, _ = compile_shot_payload(project, scene["id"], shot["id"])
        compiled = compile_request(raw)
        self.assertEqual((compiled.video_model, compiled.video_vae, compiled.mode), (VIDEO_MODEL_DMAD, "auto", "t2v"))
        self.assertFalse(compiled.memory_optimization)
        shot["storyboard_asset_id"] = "d" * 32
        with self.assertRaisesRegex(ShortFilmError, "只支援文生"):
            compile_shot_payload(project, scene["id"], shot["id"])
        effect = normalize_effect_spec({"video_model": VIDEO_MODEL_DMAD, "source_mode": "text"})
        generated = compile_request(build_effect_generation_payload(effect))
        validate_effect_compiled(generated)
        self.assertIn("overall_soundscape: N/A", generated.prompt)
        with self.assertRaisesRegex(ValueError, "只支援文生"):
            normalize_effect_spec({"video_model": VIDEO_MODEL_DMAD, "source_mode": "image", "source_asset_id": "e" * 32})
        imported = normalize_effect_spec({"video_model": VIDEO_MODEL_DMAD, "source_mode": "video", "source_asset_id": "e" * 32})
        self.assertEqual(imported["source_mode"], "video")


class DMADH3InventoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_size_and_native_node_schemas(self):
        schemas = native_schemas()

        def schema(fields, outputs):
            return {"input": {"required": {key: value if isinstance(value, list) else [value]
                                            for key, value in fields.items()}}, "output": outputs}

        schemas.update({
            "LoraLoaderModelOnly": schema({"model": "MODEL", "strength_model": "FLOAT",
                                          "lora_name": [[DMAD_H3_LORA_FILENAME]]}, ["MODEL"]),
            "BasicScheduler": schema({"model": "MODEL", "steps": "INT", "denoise": "FLOAT",
                                      "scheduler": ["COMBO", {"options": ["simple"]}]}, ["SIGMAS"]),
            "KSamplerSelect": schema({"sampler_name": [["lcm", "euler"]]}, ["SAMPLER"]),
            "BasicGuider": schema({"model": "MODEL", "conditioning": "CONDITIONING"}, ["GUIDER"]),
            "SamplerCustomAdvanced": schema({"noise": "NOISE", "guider": "GUIDER", "sampler": "SAMPLER",
                                             "sigmas": "SIGMAS", "latent_image": "LATENT"}, ["LATENT", "LATENT"]),
            "H3MemoryOptimization": schema({
                "model": "MODEL", "chunk_rows": "INT", "preserve_precision": "BOOLEAN",
                **{key: [[value]] for key, value in H3_MEMORY_OPTIMIZATION_SETTINGS.items() if isinstance(value, str)},
            }, ["MODEL"]),
        })
        async def object_info(request):
            node = request.match_info["node"]
            return web.json_response({node: schemas[node]} if node in schemas else {})

        async def system_stats(_):
            return web.json_response({"system": {"comfyui_version": "0.45.0"}})

        app = web.Application()
        app.router.add_get("/object_info/{node}", object_info)
        app.router.add_get("/system_stats", system_stats)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        with TemporaryDirectory() as directory, patch("comfy_client.DMAD_H3_LORA_SIZE", 6):
            root = Path(directory)
            url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
            client = ComfyClient(ConnectionSettings(mode="local", base_url=url, comfy_dir=directory, auto_start_local=False), root)
            adapter = root / "models/loras" / DMAD_H3_LORA_FILENAME
            adapter.parent.mkdir(parents=True)
            adapter.write_bytes(b"broken-file")
            self.assertFalse(dmad_profile(await client.model_inventory(refresh=True))["ready"])
            adapter.write_bytes(b"actual")
            self.assertTrue(dmad_profile(await client.model_inventory(refresh=True))["dmad_h3_long_duration_supported"])
            schemas["H3MemoryOptimization"]["input"]["required"].pop("qkv_streaming_mode")
            profile = dmad_profile(await client.model_inventory(refresh=True))
            self.assertTrue(profile["ready"])
            self.assertFalse(profile["dmad_h3_long_duration_supported"])
            schemas["KSamplerSelect"]["input"]["required"]["sampler_name"] = [["euler"]]
            self.assertFalse(dmad_profile(await client.model_inventory(refresh=True))["ready"])


if __name__ == "__main__":
    unittest.main()
