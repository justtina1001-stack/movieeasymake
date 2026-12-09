import asyncio
import copy
import io
import json
import struct
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import zlib
from unittest.mock import AsyncMock, patch

from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

import app as studio
from domain import RequestError
from h3_image import capabilities, compatible_nodes, editing_dimensions, _png_exif
from h3_image_models import (DIFFUSION_MODEL_FILE, ENCODER_MODEL_FILES, VAE_MODEL_FILE,
                             GENERATION_MAX_PIXELS, REFERENCE_MAX_PIXELS, REFERENCE_LIMIT, STEPS)
from qwen_image import compile_image_request, build_image_workflow, image_capabilities, ImageJobManager
from qwen_image_models import MODEL_FILES as QWEN_FILES, TURBO_MODEL_FILE
from tests.test_qwen_image import variant_schemas


IMAGE_ID = "a" * 32


def payload(**changes):
    return {"prompt": "  白色陶杯與窗邊晨光。  ", "model_variant": "h3_image", "mode": "generate",
            "image_asset_ids": [], "seed_auto": False, "seed": 42, **changes}


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png_reference(orientation=None, late=False, metadata=None):
    image = Image.new("RGB", (1600, 900), "white")
    output = io.BytesIO()
    exif = image.getexif()
    if orientation is not None:
        exif[274] = orientation
    image.save(output, format="PNG", **({"exif": exif} if orientation is not None else {}))
    data, rows, position = output.getvalue(), [], 8
    while position < len(data):
        length, kind = struct.unpack(">I4s", data[position:position + 8])
        end = position + length + 12
        rows.append((kind, data[position:end]))
        position = end
    existing = next((value for kind, value in rows if kind == b"eXIf"), None)
    if metadata is not None:
        existing = png_chunk(b"eXIf", metadata)
    if late or metadata is not None:
        rows = [(kind, value) for kind, value in rows if kind != b"eXIf"]
        if existing is not None:
            rows.insert(len(rows) - 1, (b"eXIf", existing))
    return data[:8] + b"".join(value for _, value in rows)


def schemas(qwen=False, encoder=0):
    def node(fields, outputs, optional=None, **extra):
        return {"input": {"required": fields, "optional": optional or {}}, "output": outputs, **extra}
    def fields(**values):
        return {key: [value] for key, value in values.items()}
    result = variant_schemas() if qwen else {}
    result.update({
        "UNETLoader": node({"unet_name": [[DIFFUSION_MODEL_FILE[1]] + ([QWEN_FILES[0][1], TURBO_MODEL_FILE[1]] if qwen else [])],
                            "weight_dtype": [["default"]]}, ["MODEL"]),
        "CLIPLoader": node({"clip_name": [[ENCODER_MODEL_FILES[encoder][1]] + ([QWEN_FILES[1][1]] if qwen else [])],
                            "type": [["minimax", "qwen_image"]], "device": [["default", "cpu"]]}, ["CLIP"]),
        "VAELoader": node({"vae_name": [[VAE_MODEL_FILE[1]] + ([QWEN_FILES[2][1]] if qwen else [])]}, ["VAE"]),
        "MiniMaxH3ImageConditioning": node(fields(clip="CLIP", prompt="STRING", width="INT", height="INT"),
            ["CONDITIONING", "LATENT"], {**fields(vae="VAE"), "images": ["COMFY_AUTOGROW_V3", {"template": {
                "prefix": "image_", "min": 0, "max": 100, "input": {"optional": fields(image="IMAGE")}}}]}),
        "ConditioningZeroOut": node(fields(conditioning="CONDITIONING"), ["CONDITIONING"]),
        "KSampler": node({**fields(model="MODEL", seed="INT", steps="INT", cfg="FLOAT", positive="CONDITIONING",
                                    negative="CONDITIONING", latent_image="LATENT", denoise="FLOAT"),
                           "sampler_name": [["euler"]], "scheduler": [["simple"]]}, ["LATENT"]),
        "VAEDecode": node(fields(samples="LATENT", vae="VAE"), ["IMAGE"]),
        "SaveImage": node(fields(images="IMAGE", filename_prefix="STRING"), [], output_node=True),
        "LoadImage": node({"image": [["main.png"]]}, ["IMAGE", "MASK"]),
    })
    return result


class H3ImageCompileTests(unittest.TestCase):
    def test_fixed_pdd_recipe_preserves_original_prompt_and_seed_without_upsampling_text(self):
        request = payload(steps=25, cfg=8, reference_resolution=2048)
        compiled = compile_image_request(request)
        self.assertEqual(compiled["model_variant"], "h3_image")
        self.assertEqual((compiled["steps"], compiled["cfg"], compiled["sampler_name"], compiled["scheduler"]),
                         (6, 1, "euler", "simple"))
        self.assertEqual((compiled["width"], compiled["height"], compiled["seed"]), (1024, 1024, 42))
        self.assertEqual(compiled["prompt"], request["prompt"].strip())
        self.assertEqual(compiled["original_prompt"], request["prompt"])
        self.assertEqual(compiled["name"], "H3 Image 生圖")
        self.assertEqual(compiled["reference_resolution"], 1024)
        self.assertFalse(compiled["transparent"])
        self.assertEqual(compiled["output_size_policy"], "requested_dimensions")
        self.assertEqual(compiled["prompt_preparation"], "h3_image_verbatim_v1")

    def test_unsupported_requests_fail_before_a_job_is_created(self):
        for changes in ({"transparent": True}, {"negative_prompt": "blur"}, {"negative_prompt": []},
                        {"lora_name": "qwen_image_2_1/test.safetensors", "lora_strength": 0},
                        {"batch_size": 2}, {"batch_size": True}, {"width": 255}, {"height": 2080},
                        {"width": True}, {"height": 1000}, {"mode": "edit"},
                        {"image_asset_ids": [IMAGE_ID]}, {"mode": "edit", "image_asset_ids": [IMAGE_ID] * 11}):
            with self.subTest(changes=changes), self.assertRaises(RequestError):
                compile_image_request(payload(**changes))
        self.assertEqual(compile_image_request(payload(negative_prompt="  "))["steps"], STEPS)

    def test_generation_dimensions_follow_existing_bounds_up_to_four_megapixels(self):
        for width, height in ((256, 256), (1344, 768), (2048, 2048)):
            compiled = compile_image_request(payload(width=width, height=height))
            self.assertEqual((compiled["width"], compiled["height"]), (width, height))
            self.assertLessEqual(width * height, GENERATION_MAX_PIXELS)

    def test_native_graph_uses_image_latent_output_one_and_zero_negative(self):
        compiled = compile_image_request(payload())
        graph = build_image_workflow(compiled, {}, "generated")
        self.assertEqual(graph["1"]["inputs"]["unet_name"], DIFFUSION_MODEL_FILE[1])
        self.assertEqual(graph["2"]["inputs"], {"clip_name": ENCODER_MODEL_FILES[0][1], "type": "minimax", "device": "default"})
        self.assertEqual(graph["4"], {"class_type": "MiniMaxH3ImageConditioning", "inputs": {
            "clip": ["2", 0], "vae": ["3", 0], "prompt": compiled["prompt"], "width": 1024, "height": 1024}})
        self.assertEqual(graph["5"], {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}})
        self.assertEqual(graph["6"]["inputs"]["latent_image"], ["4", 1])
        self.assertEqual(graph["6"]["inputs"]["positive"], ["4", 0])
        self.assertEqual(graph["6"]["inputs"]["negative"], ["5", 0])
        self.assertEqual((graph["6"]["inputs"]["steps"], graph["6"]["inputs"]["cfg"]), (6, 1))
        self.assertEqual(graph["8"], {"class_type": "SaveImage", "inputs": {
            "images": ["7", 0], "filename_prefix": "H3Studio/H3Image/generated"}})
        self.assertFalse({"TextGenerate", "TextGenerateV2", "ModelSamplingMiniMaxH3", "ManualSigmas", "EmptyLatentImage"}
                         & {value["class_type"] for value in graph.values()})

    def test_reference_order_connects_to_the_official_underscore_slots_and_vae(self):
        ids = ["b" * 32, IMAGE_ID, "c" * 32]
        compiled = compile_image_request(payload(mode="edit", image_asset_ids=ids))
        graph = build_image_workflow(compiled, dict(zip(ids, ("main.png", "style.png", "detail.png"))), "edit")
        for index, filename in enumerate(("main.png", "style.png", "detail.png"), 1):
            loader = graph["4"]["inputs"][f"images.image_{index}"][0]
            self.assertEqual(graph[loader], {"class_type": "LoadImage", "inputs": {"image": filename}})
        self.assertEqual(graph["4"]["inputs"]["vae"], ["3", 0])
        self.assertEqual(graph["3"]["inputs"]["vae_name"], VAE_MODEL_FILE[1])
        with self.assertRaisesRegex(RequestError, "尚未上傳"):
            build_image_workflow(compiled, {ids[0]: "main.png"}, "missing")

    def test_verified_alternate_encoder_can_be_selected_without_changing_other_models(self):
        compiled = compile_image_request(payload())
        compiled["native_model_names"] = {"clip_name": ENCODER_MODEL_FILES[1][1]}
        self.assertEqual(build_image_workflow(compiled, {}, "old-host")["2"]["inputs"]["clip_name"], ENCODER_MODEL_FILES[1][1])
        for field in ("unet_name", "clip_name", "vae_name"):
            with self.subTest(field=field), self.assertRaises(RequestError):
                build_image_workflow({**compiled, "native_model_names": {field: "unverified.safetensors"}}, {}, "bad")

    def test_saved_or_tampered_recipe_cannot_change_the_fixed_sampler_or_alpha_contract(self):
        compiled = compile_image_request(payload())
        for changes in ({"steps": 20}, {"cfg": 4.5}, {"sampler_name": "heun"}, {"scheduler": "beta"},
                        {"transparent": True}, {"batch_size": 2}, {"negative_prompt": "bad"},
                        {"lora_name": "qwen_image_2_1/style.safetensors"}):
            with self.subTest(changes=changes), self.assertRaises(RequestError):
                build_image_workflow({**compiled, **changes}, {}, "tampered")

    def test_editing_dimensions_preserve_portrait_and_landscape_within_budget(self):
        for source in ((1200, 1800), (1800, 1200), (1600, 900), (900, 1600), (64, 64), (8000, 1000)):
            width, height = editing_dimensions(source)
            with self.subTest(source=source):
                self.assertTrue(256 <= width <= 2048 and 256 <= height <= 2048)
                self.assertEqual((width % 32, height % 32), (0, 0))
                self.assertLessEqual(width * height, REFERENCE_MAX_PIXELS)
                self.assertLess(abs(width / height / (source[0] / source[1]) - 1), .04)
        self.assertEqual(editing_dimensions((1024, 1024)), (1024, 1024))
        for source in ((100, 1000), (1000, 100), (0, 100), (True, 100), None, (512,)):
            with self.subTest(source=source), self.assertRaises(RequestError):
                editing_dimensions(source)


class H3ImageCapabilityTests(unittest.IsolatedAsyncioTestCase):
    async def engine(self, values, version="0.45.0"):
        seen = []
        async def info(request):
            seen.append(request.headers.get("Authorization"))
            name = request.match_info["name"]
            if name not in values:
                raise web.HTTPNotFound()
            return web.json_response({name: values[name]})
        async def stats(request):
            seen.append(request.headers.get("Authorization"))
            return web.json_response({"system": {"comfyui_version": version}})
        app = web.Application()
        app.router.add_get("/object_info/{name}", info)
        app.router.add_get("/system_stats", stats)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        return SimpleNamespace(base_url=str(server.make_url("/")).rstrip("/"), mode="remote",
                               auth_headers=lambda: {"Authorization": "Bearer image-test"}), seen

    async def test_h3_is_independent_when_qwen_and_other_image_models_are_missing(self):
        comfy, seen = await self.engine(schemas())
        result = await image_capabilities(comfy)
        self.assertEqual([row["id"] for row in result["variants"]], ["standard", "turbo", "flux3", "anima_rgba", "h3_image"])
        self.assertTrue(result["ready"])
        self.assertFalse(any(row["ready"] for row in result["variants"][:4]))
        profile = result["variants"][4]
        self.assertTrue(profile["ready"])
        self.assertEqual(profile["mode_ready"], {"generate": True, "edit": True})
        self.assertEqual(profile["reference_limit"], REFERENCE_LIMIT)
        self.assertEqual(profile["editing_size_policy"], "reference_aspect_1mp")
        self.assertEqual(profile["reference_max_pixels"], REFERENCE_MAX_PIXELS)
        self.assertIn("1024～2048", profile["reference_note"])
        self.assertTrue(all(auth == "Bearer image-test" for auth in seen))
        self.assertEqual(result["models"], [])  # Preserve the legacy missing-Qwen response.

    async def test_missing_h3_file_does_not_disable_existing_qwen_profiles(self):
        values = schemas(qwen=True)
        values["VAELoader"]["input"]["required"]["vae_name"][0].remove(VAE_MODEL_FILE[1])
        comfy, _ = await self.engine(values)
        result = await image_capabilities(comfy)
        self.assertTrue(result["ready"])
        self.assertTrue(result["variants"][0]["ready"])
        self.assertEqual([row["filename"] for row in result["models"]], [model[1] for model in QWEN_FILES])
        self.assertFalse(result["variants"][4]["ready"])
        self.assertIn("setup_h3_image.bat", result["variants"][4]["error"])

    async def test_old_or_unverifiable_core_cannot_advertise_pdd_readiness(self):
        for version in ("0.42.0", "unknown", None, "0.44.9"):
            comfy, _ = await self.engine(schemas(), version=version)
            with self.subTest(version=version):
                result = await capabilities(comfy)
                self.assertFalse(result["ready"])
                self.assertFalse(result["core_supported"])
                self.assertIn("0.45.0", result["error"])

    async def test_wrong_conditioning_latent_output_or_missing_vae_contract_blocks_submission(self):
        values = schemas()
        comfy, _ = await self.engine(values)
        for field in ("output", "vae", "prompt", "width"):
            original = copy.deepcopy(values["MiniMaxH3ImageConditioning"])
            if field == "output":
                values["MiniMaxH3ImageConditioning"][field] = ["CONDITIONING", "CONDITIONING", "LATENT"]
            else:
                section = "optional" if field == "vae" else "required"
                values["MiniMaxH3ImageConditioning"]["input"][section][field] = ["FLOAT"]
            with self.subTest(field=field):
                result = await capabilities(comfy)
                self.assertFalse(result["ready"])
                self.assertFalse(result["nodes_ready"])
            values["MiniMaxH3ImageConditioning"] = original

    async def test_missing_or_wrong_reference_slots_only_disable_editing(self):
        for change in ("prefix", "max", "image_type", "load_image"):
            values = schemas()
            template = values["MiniMaxH3ImageConditioning"]["input"]["optional"]["images"][1]["template"]
            if change == "prefix": template["prefix"] = "image"
            elif change == "max": template["max"] = 1
            elif change == "image_type": template["input"]["optional"]["image"] = ["STRING"]
            else: del values["LoadImage"]
            comfy, _ = await self.engine(values)
            with self.subTest(change=change):
                result = await capabilities(comfy)
                self.assertTrue(result["mode_ready"]["generate"])
                self.assertFalse(result["mode_ready"]["edit"])
                self.assertIn("編輯", result["mode_errors"]["edit"])

    async def test_native_v3_combos_and_alternate_encoder_inventory_are_supported(self):
        values = schemas(encoder=1)
        for name, field in (("UNETLoader", "unet_name"), ("CLIPLoader", "clip_name"), ("CLIPLoader", "type"),
                            ("CLIPLoader", "device"), ("VAELoader", "vae_name"), ("KSampler", "sampler_name"),
                            ("KSampler", "scheduler"), ("UNETLoader", "weight_dtype")):
            spec = values[name]["input"]["required"][field]
            values[name]["input"]["required"][field] = ["COMBO", {"options": spec[0], "multiselect": False}]
        comfy, _ = await self.engine(values)
        result = await capabilities(comfy)
        self.assertTrue(result["ready"])
        self.assertEqual(result["loader_names"]["clip_name"], ENCODER_MODEL_FILES[1][1])
        self.assertEqual(result["models"][1]["filename"], ENCODER_MODEL_FILES[1][1])

    async def test_partial_local_file_does_not_enable_model(self):
        comfy, _ = await self.engine(schemas())
        comfy.mode, comfy.comfy_dir = "local", Path("h3-image-host")
        sizes = {model[1]: model[2] for model in (DIFFUSION_MODEL_FILE, ENCODER_MODEL_FILES[0], VAE_MODEL_FILE)}
        sizes[VAE_MODEL_FILE[1]] -= 1
        original_stat, original_is_file = Path.stat, Path.is_file
        def stat(path, *args, **kwargs):
            return SimpleNamespace(st_size=sizes[path.name]) if path.name in sizes else original_stat(path, *args, **kwargs)
        def is_file(path):
            return path.name in sizes or original_is_file(path)
        with patch.object(Path, "stat", stat), patch.object(Path, "is_file", is_file):
            result = await capabilities(comfy)
        self.assertFalse(result["ready"])
        self.assertFalse(result["models"][2]["installed"])

    def test_sampler_and_output_schema_changes_are_rejected(self):
        self.assertTrue(compatible_nodes(schemas(), "edit"))
        for node, field in (("KSampler", "cfg"), ("VAEDecode", "vae"), ("SaveImage", "filename_prefix")):
            values = schemas()
            values[node]["input"]["required"][field] = ["FLOAT" if field == "filename_prefix" else "STRING"]
            with self.subTest(node=node, field=field):
                self.assertFalse(compatible_nodes(values))
        values = schemas()
        values["SaveImage"]["output_node"] = False
        self.assertFalse(compatible_nodes(values))


class H3ImagePngMetadataTests(unittest.TestCase):
    def test_bounds_chunk_budget_metadata_budget_and_missing_iend_are_explicit_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "main.png"
            path.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I4s", 0x7FFFFFFF, b"IDAT") + b"\0" * 4)
            with self.assertRaisesRegex(RequestError, "長度"):
                _png_exif(path)
            path.write_bytes(png_reference())
            with patch("h3_image.PNG_MAX_CHUNKS", 1), self.assertRaisesRegex(RequestError, "區塊"):
                _png_exif(path)
            path.write_bytes(png_reference(6, late=True))
            with patch("h3_image.PNG_EXIF_MAX_BYTES", 4), self.assertRaisesRegex(RequestError, "EXIF"):
                _png_exif(path)
            path.write_bytes(png_reference()[:-12])
            with self.assertRaisesRegex(RequestError, "結尾"):
                _png_exif(path)
            content = png_reference(6, late=True)
            offset = content.index(b"eXIf") - 4
            length = struct.unpack(">I", content[offset:offset + 4])[0]
            duplicate = content[offset:offset + 12 + length]
            path.write_bytes(content[:-12] + duplicate + content[-12:])
            with self.assertRaisesRegex(RequestError, "重複"):
                _png_exif(path)


class H3ImageAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.enterContext(patch.multiple(studio, DATA_DIR=self.root, ASSET_DIR=self.root / "assets",
            JOB_DIR=self.root / "jobs", OUTPUT_DIR=self.root / "outputs", CONFIG_PATH=self.root / "config.json"))
        self.app = studio.create_app()
        self.app.on_startup.clear()
        self.client = TestClient(TestServer(self.app))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()
        self.manager = self.app["image_jobs"]

    def reference(self, size=(1200, 1800), color="white"):
        return self.app["assets"].save_image(Image.new("RGB", size, color), "main.png", "qwen-image-reference")

    async def test_create_uses_first_reference_ratio_before_shared_queue_and_preserves_reference_order(self):
        first, second = self.reference(), self.reference((1600, 900), "blue")
        await self.manager.gpu_lock.acquire()
        try:
            response = await self.client.post("/api/images/jobs", json=payload(mode="edit", steps=25,
                image_asset_ids=[first["id"], second["id"]], width=1024, height=1024))
            self.assertEqual(response.status, 202)
            job = await response.json()
            self.assertLess(job["width"], job["height"])
            self.assertEqual((job["width"], job["height"]), editing_dimensions((1200, 1800)))
            self.assertLessEqual(job["width"] * job["height"], REFERENCE_MAX_PIXELS)
            self.assertEqual(job["source_image_size"], [1200, 1800])
            self.assertEqual(job["image_asset_ids"], [first["id"], second["id"]])
            self.assertEqual(job["steps"], 6)
            self.assertEqual(job["output_size_policy"], "reference_aspect_1mp")
            saved = json.loads((self.manager.job_dir / (job["id"] + ".json")).read_text(encoding="utf-8"))
            restored = ImageJobManager(self.manager.comfy, self.root, self.manager.gpu_lock, self.app["assets"])
            self.assertEqual(restored.jobs[job["id"]]["model_variant"], "h3_image")
            self.assertEqual(restored.jobs[job["id"]]["steps"], 6)
            self.assertEqual(json.loads((self.manager.job_dir / (job["id"] + ".json")).read_text(encoding="utf-8")), saved)
            await self.client.post(f"/api/images/jobs/{job['id']}/cancel")
        finally:
            self.manager.gpu_lock.release()

    async def test_extreme_primary_ratio_is_rejected_without_a_job_or_crop(self):
        first = self.reference((100, 1000))
        response = await self.client.post("/api/images/jobs", json=payload(mode="edit", image_asset_ids=[first["id"]]))
        self.assertEqual(response.status, 400)
        self.assertIn("比例", (await response.json())["error"])
        self.assertFalse(self.manager.jobs)
        self.assertTrue(self.app["assets"].path_for(first["id"]).is_file())

    async def test_exif_rotated_primary_uses_upright_canvas_without_rewriting_the_upload(self):
        for orientation in (1, 6, 8):
            with self.subTest(orientation=orientation):
                image = Image.new("RGB", (1600, 900), "white")
                exif = image.getexif()
                exif[274] = orientation
                encoded = io.BytesIO()
                image.save(encoded, format="JPEG", exif=exif)
                form = FormData()
                form.add_field("kind", "qwen-image-reference")
                form.add_field("file", encoded.getvalue(), filename="rotated.jpg", content_type="image/jpeg")
                response = await self.client.post("/api/assets", data=form)
                self.assertEqual(response.status, 200)
                asset = await response.json()
                path = self.app["assets"].path_for(asset["id"])
                before = path.read_bytes()
                await self.manager.gpu_lock.acquire()
                try:
                    response = await self.client.post("/api/images/jobs", json=payload(mode="edit", image_asset_ids=[asset["id"]]))
                    self.assertEqual(response.status, 202)
                    job = await response.json()
                    upright = (900, 1600) if orientation in {6, 8} else (1600, 900)
                    self.assertEqual(job["source_image_size"], list(upright))
                    self.assertEqual((job["width"], job["height"]), editing_dimensions(upright))
                    self.assertEqual(job["width"] < job["height"], orientation in {6, 8})
                    await self.client.post(f"/api/images/jobs/{job['id']}/cancel")
                finally:
                    self.manager.gpu_lock.release()
                self.assertEqual(path.read_bytes(), before)
                with Image.open(path) as retained:
                    self.assertEqual(retained.size, (1600, 900))
                    self.assertEqual(retained.getexif().get(274), orientation)

    async def test_plain_and_early_or_late_exif_png_use_upright_canvas_without_pixel_decode(self):
        cases = [(None, False)] + [(orientation, late) for orientation in (1, 6, 8) for late in (False, True)]
        for orientation, late in cases:
            with self.subTest(orientation=orientation, late=late):
                content = png_reference(orientation, late)
                form = FormData()
                form.add_field("kind", "qwen-image-reference")
                form.add_field("file", content, filename="main.png", content_type="image/png")
                response = await self.client.post("/api/assets", data=form)
                self.assertEqual(response.status, 200)
                asset = await response.json()
                path = self.app["assets"].path_for(asset["id"])
                before = path.read_bytes()
                await self.manager.gpu_lock.acquire()
                try:
                    with patch.object(Image.Image, "load", side_effect=AssertionError("Pixel decode must not run")), \
                         patch.object(Image.Image, "getexif", side_effect=AssertionError("Pillow getexif must not run")):
                        response = await self.client.post("/api/images/jobs", json=payload(mode="edit", image_asset_ids=[asset["id"]]))
                    self.assertEqual(response.status, 202)
                    job = await response.json()
                    upright = (900, 1600) if orientation in {6, 8} else (1600, 900)
                    self.assertEqual(job["source_image_size"], list(upright))
                    self.assertEqual((job["width"], job["height"]), editing_dimensions(upright))
                    await self.client.post(f"/api/images/jobs/{job['id']}/cancel")
                finally:
                    self.manager.gpu_lock.release()
                self.assertEqual(path.read_bytes(), before)

    async def test_malformed_png_exif_or_bad_crc_is_rejected_as_400_without_source_changes(self):
        bad_crc = bytearray(png_reference(6, late=True))
        exif_offset = bad_crc.index(b"eXIf") - 4
        length = struct.unpack(">I", bad_crc[exif_offset:exif_offset + 4])[0]
        bad_crc[exif_offset + 12 + length - 1] ^= 1
        wrong_type = (b"II" + struct.pack("<HIH", 42, 8, 1)
                      + struct.pack("<HHI4s", 274, 2, 4, b"bad\0") + struct.pack("<I", 0))
        cases = [png_reference(metadata=b"not a TIFF header"), png_reference(metadata=wrong_type), bytes(bad_crc)]
        for content in cases:
            with self.subTest(kind="bad_crc" if content == bytes(bad_crc) else "malformed_exif"):
                asset = self.reference((1600, 900))
                path = self.app["assets"].path_for(asset["id"])
                path.write_bytes(content)  # Invalid fixture only; the API must leave it unchanged.
                response = await self.client.post("/api/images/jobs", json=payload(mode="edit", image_asset_ids=[asset["id"]]))
                self.assertEqual(response.status, 400)
                self.assertFalse(self.manager.jobs)
                self.assertEqual(path.read_bytes(), content)

    async def test_missing_mode_cannot_fall_back_to_a_ready_qwen_or_h3_generate_profile(self):
        first = self.reference((512, 512))
        status = {"ready": True, "variants": [{"id": "standard", "ready": True},
                  {"id": "h3_image", "ready": True, "mode_ready": {"generate": True, "edit": False},
                   "mode_errors": {"edit": "Ordered H3 editing unavailable"}}]}
        with patch("qwen_image.image_capabilities", new=AsyncMock(return_value=status)), \
             patch.object(self.manager.comfy, "ensure_running", new=AsyncMock()), \
             patch.object(self.manager.comfy, "upload_asset", new=AsyncMock()) as upload, \
             patch.object(self.manager.comfy, "run_prompt", new=AsyncMock()) as run:
            job = self.manager.create(payload(mode="edit", image_asset_ids=[first["id"]]))
            await self.manager.tasks[job["id"]]
        self.assertEqual((job["status"], job["error"]), ("failed", "Ordered H3 editing unavailable"))
        upload.assert_not_called()
        run.assert_not_called()

    async def test_legacy_ready_flag_cannot_authorize_h3_image(self):
        with patch("qwen_image.image_capabilities", new=AsyncMock(return_value={"ready": True})), \
             patch.object(self.manager.comfy, "ensure_running", new=AsyncMock()), \
             patch.object(self.manager.comfy, "run_prompt", new=AsyncMock()) as run:
            job = self.manager.create(payload())
            await self.manager.tasks[job["id"]]
        self.assertEqual(job["status"], "failed")
        run.assert_not_called()

    async def test_actual_png_completion_download_and_reuse_preserve_h3_recipe(self):
        content = io.BytesIO()
        Image.new("RGB", (512, 512), "blue").save(content, format="PNG")
        selected = {"id": "h3_image", "ready": True, "mode_ready": {"generate": True, "edit": True},
                    "loader_names": {"clip_name": ENCODER_MODEL_FILES[1][1]}}
        async def run(graph, callback, event):
            self.assertEqual(graph["2"]["inputs"]["clip_name"], ENCODER_MODEL_FILES[1][1])
            self.assertEqual(graph["4"]["inputs"]["prompt"], payload()["prompt"].strip())
            self.assertEqual(graph["6"]["inputs"]["latent_image"], ["4", 1])
            await callback({"prompt_id": "owned-h3", "status": "running"})
            return "owned-h3", {"outputs": {"8": {"images": [{"filename": "final.png", "type": "output"}]}}}
        with patch("qwen_image.image_capabilities", new=AsyncMock(return_value={"ready": True, "variants": [selected]})), \
             patch.object(self.manager.comfy, "ensure_running", new=AsyncMock()), \
             patch.object(self.manager.comfy, "run_prompt", side_effect=run), \
             patch.object(self.manager.comfy, "fetch_output", new=AsyncMock(return_value=(content.getvalue(), "image/png"))):
            response = await self.client.post("/api/images/jobs", json=payload(width=512, height=512))
            self.assertEqual(response.status, 202)
            job = await response.json()
            await self.manager.tasks[job["id"]]
        result = self.manager.jobs[job["id"]]
        self.assertEqual(result["status"], "completed", result.get("error"))
        self.assertEqual((result["width"], result["height"]), (512, 512))
        self.assertEqual((result["model_variant"], result["steps"]), ("h3_image", 6))
        self.assertFalse(result["rgba"])
        response = await self.client.get(f"/api/images/jobs/{job['id']}/image?download=1")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.read(), content.getvalue())
        response = await self.client.post(f"/api/images/jobs/{job['id']}/reference")
        reference = await response.json()
        self.assertTrue(self.app["assets"].path_for(reference["id"]).is_file())
        replay = compile_image_request({**result, "prompt": result["original_prompt"]})
        self.assertEqual((replay["model_variant"], replay["steps"], replay["prompt"]), ("h3_image", 6, result["prompt"]))

    async def test_wrong_size_or_non_png_output_is_not_published(self):
        job_id = "f" * 32
        self.manager.jobs[job_id] = {**compile_image_request(payload(width=512, height=512)), "id": job_id}
        history = {"outputs": {"8": {"images": [{"filename": "bad.png", "type": "output"}]}}}
        for size, kind in (((256, 512), "PNG"), ((512, 512), "JPEG")):
            content = io.BytesIO()
            Image.new("RGB", size, "white").save(content, format=kind)
            with self.subTest(size=size, kind=kind), \
                 patch.object(self.manager.comfy, "fetch_output", new=AsyncMock(return_value=(content.getvalue(), "image/png"))), \
                 self.assertRaises(RequestError):
                await self.manager._complete(job_id, history)
            self.assertFalse((self.manager.output_dir / (job_id + ".png")).exists())

    async def test_invalid_unsupported_api_features_never_create_a_job(self):
        for changes in ({"negative_prompt": "blur"}, {"transparent": True}, {"batch_size": 2},
                        {"lora_name": "qwen_image_2_1/style.safetensors"}):
            with self.subTest(changes=changes):
                response = await self.client.post("/api/images/jobs", json=payload(**changes))
                self.assertEqual(response.status, 400)
        self.assertFalse(self.manager.jobs)


if __name__ == "__main__":
    unittest.main()
