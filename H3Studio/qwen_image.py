"""Qwen, FLUX, Anima and H3 Image jobs on the existing local/shared engine."""
from __future__ import annotations

import asyncio
import json
import math
import re
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path

import aiohttp
from aiohttp import web
from PIL import Image

from domain import RequestError
from queue_cancel import QueueCancelError
from qwen_image_models import MODEL_FILES, LICENSE_URL, TURBO_MODEL_FILE, TURBO_SIGMAS, TURBO_STEPS
from lora_catalog import describe_loras
from image_upscale import compile_upscale, build_upscale_workflow, upscale_capabilities, MODELS as UPSCALE_MODELS
from flux3_image import build_workflow as build_flux3_workflow, capabilities as flux3_capabilities, validate_request as validate_flux3_request
from flux3_image_models import STEPS as FLUX3_STEPS
from anima_rgba import (build_workflow as build_anima_workflow, capabilities as anima_capabilities,
                        validate_request as validate_anima_request, compiled_fields as anima_compiled_fields)
from h3_image import (build_workflow as build_h3_image_workflow, capabilities as h3_image_capabilities,
                      validate_request as validate_h3_image_request, compiled_fields as h3_image_compiled_fields,
                      editing_dimensions as h3_image_editing_dimensions,
                      reference_canvas_size as h3_image_reference_canvas_size)

ACTIVE = {"queued", "preparing", "running"}
MAX_SEED = 2**53 - 1
MODEL_VARIANTS = ("standard", "turbo", "flux3", "anima_rgba", "h3_image")


def node_enum_choices(schema, name):
    """Read legacy combo lists and native V3 COMBO options without guessing."""
    inputs = schema.get("input", {})
    if not isinstance(inputs, dict):
        return []
    required, optional = inputs.get("required"), inputs.get("optional")
    required = required if isinstance(required, dict) else {}
    optional = optional if isinstance(optional, dict) else {}
    spec = required.get(name, optional.get(name, []))
    if not isinstance(spec, (list, tuple)) or not spec:
        return []
    metadata = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if metadata.get("multiselect", False) is not False:
        return []
    choices = spec[0]
    if choices == "COMBO":
        choices = metadata.get("options")
    return list(choices) if isinstance(choices, (list, tuple)) and all(isinstance(value, str) for value in choices) else []


def validate_variant_lora(variant, lora, strength):
    if variant == "turbo" and lora and strength > 0:
        raise RequestError("官方 Turbo 尚未驗證與額外 LoRA 疊加；請關閉 LoRA，或改用標準模型。")


def is_image_lora(name):
    """Only expose the engine's explicitly separated 2.1 adapter collection."""
    if not isinstance(name, str):
        return False
    parts = name.replace("\\", "/").split("/")
    return (len(parts) >= 2 and parts[0] == "qwen_image_2_1"
            and all(p and p not in (".", "..") and ":" not in p for p in parts)
            and name.lower().endswith(".safetensors"))


def now():
    return datetime.now(timezone.utc).isoformat()


def compile_image_request(payload):
    if not isinstance(payload, dict):
        raise RequestError("圖片設定格式錯誤。")
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        raise RequestError("請填寫圖片描述，最多 8,000 字元。")
    mode = payload.get("mode", "generate")
    if mode not in ("generate", "edit"):
        raise RequestError("圖片模式必須是文字生圖或參考圖編輯。")
    variant = payload.get("model_variant", "standard")
    if variant not in MODEL_VARIANTS:
        raise RequestError("圖片模型必須是 Qwen 標準、官方 Turbo、FLUX 3、Anima RGBA 或 MiniMax H3 Image。")
    refs = payload.get("image_asset_ids", [])
    if not isinstance(refs, list) or len(refs) > 10 or any(not isinstance(x, str) or not re.fullmatch(r"[a-f0-9]{32}", x) for x in refs):
        raise RequestError("參考圖片最多 10 張，且必須先上傳。")
    if variant == "flux3":
        validate_flux3_request(payload)
    elif variant == "anima_rgba":
        validate_anima_request(payload)
    elif variant == "h3_image":
        validate_h3_image_request(payload)
    if mode == "edit" and not refs:
        raise RequestError("圖片編輯至少需要一張參考圖片。")
    if mode == "generate" and refs:
        raise RequestError("使用參考圖片時，請選擇參考圖編輯模式。")
    def integer(key, default, lower, upper):
        value = payload.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not lower <= value <= upper:
            raise RequestError(f"{key} 必須是 {lower}～{upper} 的整數。")
        return value
    width, height = integer("width", 1024, 256, 2048), integer("height", 1024, 256, 2048)
    if width % 32 or height % 32:
        raise RequestError("圖片寬高必須是 32 的倍數。")
    steps = integer("steps", 25, 1, 50)
    if variant == "turbo":
        steps = TURBO_STEPS
    elif variant == "flux3":
        steps = FLUX3_STEPS
    resolution = integer("reference_resolution", 1024, 256, 2048)
    if resolution % 32:
        raise RequestError("參考圖處理解析度必須是 32 的倍數。")
    for flag in ("seed_auto", "transparent"):
        if flag in payload and not isinstance(payload[flag], bool):
            raise RequestError(f"{flag} 必須為布林值。")
    seed = secrets.randbelow(MAX_SEED + 1) if payload.get("seed_auto", True) else integer("seed", 42, 0, MAX_SEED)
    default_name = (("H3 Image 改圖" if mode == "edit" else "H3 Image 生圖") if variant == "h3_image" else
                    "Anima 透明動漫圖" if variant == "anima_rgba" else
                    ("FLUX 3 改圖" if mode == "edit" else "FLUX 3 生圖") if variant == "flux3" else "Qwen 圖片")
    name = str(payload.get("name") or default_name).strip()
    if len(name) > 80:
        raise RequestError("圖片名稱最多 80 字。")
    text = prompt.strip()
    lora = payload.get("lora_name", "")
    if not isinstance(lora, str) or (lora and not is_image_lora(lora)):
        raise RequestError("請選擇 Qwen-Image-2.1 專用資料夾中的 LoRA。")
    strength = payload.get("lora_strength", 1.0)
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not math.isfinite(strength) or not 0 <= strength <= 1.5:
        raise RequestError("LoRA 強度必須介於 0～1.5。")
    validate_variant_lora(variant, lora, strength)
    if payload.get("transparent", False) and variant != "anima_rgba":
        text = f"This is an RGBA format image with transparency. {text}\nThe image has an alpha channel and a transparent background."
    result = dict(name=name, prompt=text, original_prompt=prompt, mode=mode, model_variant=variant, image_asset_ids=refs,
                width=width, height=height, steps=steps, seed=seed,
                transparent=payload.get("transparent", False), reference_resolution=resolution,
                lora_name=lora, lora_strength=strength)
    if variant == "flux3":
        result.update(reference_resolution=1024, lora_strength=0,
                      output_size_policy="reference_aspect_1mp" if mode == "edit" else "requested_dimensions")
        if mode == "edit":
            result["reference_megapixels"] = 1.0
    elif variant == "anima_rgba":
        result.update(anima_compiled_fields(payload))
    elif variant == "h3_image":
        result.update(h3_image_compiled_fields(payload))
    return result


def build_image_workflow(compiled, uploaded, job_id):
    variant = compiled.get("model_variant", "standard")
    if variant not in MODEL_VARIANTS:
        raise RequestError("圖片模型必須是 Qwen 標準、官方 Turbo、FLUX 3、Anima RGBA 或 MiniMax H3 Image。")
    if variant == "flux3":
        return build_flux3_workflow(compiled, uploaded, job_id)
    if variant == "anima_rgba":
        return build_anima_workflow(compiled, uploaded, job_id)
    if variant == "h3_image":
        return build_h3_image_workflow(compiled, uploaded, job_id)
    validate_variant_lora(variant, compiled.get("lora_name"), compiled.get("lora_strength", 1))
    def node(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}
    workflow = {
        "1": node("UNETLoader", unet_name=(TURBO_MODEL_FILE if variant == "turbo" else MODEL_FILES[0])[1], weight_dtype="default"),
        "2": node("CLIPLoader", clip_name=MODEL_FILES[1][1], type="qwen_image", device="default"),
        "3": node("VAELoader", vae_name=MODEL_FILES[2][1]),
        "4": node("TextEncodeQwenImage21", clip=["2", 0], vae=["3", 0], prompt=compiled["prompt"],
                  negative_prompt="", resolution=compiled["reference_resolution"]),
        "5": node("EmptyLatentImage", width=compiled["width"], height=compiled["height"], batch_size=1),
        "6": node("KSampler", model=["1", 0], positive=["4", 0], negative=["4", 1],
                  latent_image=["4", 2] if compiled["mode"] == "edit" else ["5", 0],
                  seed=compiled["seed"], steps=compiled["steps"], cfg=1.0,
                  sampler_name="euler", scheduler="simple", denoise=1.0),
        "7": node("VAEDecode", samples=["6", 0], vae=["3", 0]),
        "8": node("SaveImage", images=["7", 0], filename_prefix=f"H3Studio/QwenImage21/{job_id}"),
    }
    if variant == "turbo":
        workflow["40"] = node("ManualSigmas", sigmas=", ".join(str(sigma) for sigma in TURBO_SIGMAS))
        workflow["41"] = node("KSamplerSelect", sampler_name="euler")
        # SamplerCustom applies the same native empty-latent correction as
        # KSampler: EmptyLatentImage's 4 channels /8 become Qwen's 64 channels /16.
        # Editing already supplies the correctly sized latent at encoder output 2.
        workflow["6"] = node("SamplerCustom", model=["1", 0], positive=["4", 0], negative=["4", 1],
                             latent_image=["4", 2] if compiled["mode"] == "edit" else ["5", 0],
                             add_noise=True, noise_seed=compiled["seed"], cfg=1.0,
                             sampler=["41", 0], sigmas=["40", 0])
    if compiled.get("lora_name") and compiled.get("lora_strength", 1) > 0:
        workflow["9"] = node("LoraLoaderModelOnly", model=["1", 0],
                             lora_name=compiled["lora_name"], strength_model=compiled["lora_strength"])
        workflow["6"]["inputs"]["model"] = ["9", 0]
    for index, asset_id in enumerate(compiled["image_asset_ids"], 1):
        load, alpha = str(10 + index * 2), str(11 + index * 2)
        workflow[load] = node("LoadImage", image=uploaded[asset_id])
        workflow[alpha] = node("JoinImageWithAlpha", image=[load, 0], alpha=[load, 1])
        workflow["4"]["inputs"][f"images.image_{index}"] = [alpha, 0]
    return workflow


async def _qwen_capabilities(comfy):
    result = {"ready": False, "nodes_ready": False, "models": [], "license_url": LICENSE_URL,
              "mode": comfy.mode, "error": None, "lora_supported": False, "loras": [], "lora_items": [],
              "model_variant_supported": True,
              "variants": [
                  {"id": "standard", "label": "標準模型", "ready": False, "steps": 25,
                   "model_filename": MODEL_FILES[0][1], "error": None},
                  {"id": "turbo", "label": "官方 Turbo", "ready": False, "steps": TURBO_STEPS,
                   "model_filename": TURBO_MODEL_FILE[1], "error": None},
              ]}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async def info(name):
                async with session.get(f"{comfy.base_url}/object_info/{name}", headers=comfy.auth_headers()) as response:
                    response.raise_for_status()
                    payload = await response.json()
                    schema = payload.get(name, {}) if isinstance(payload, dict) else {}
                    return schema if isinstance(schema, dict) else {}
            async def optional_info(name):
                try:
                    return await info(name)
                except (aiohttp.ClientError, TimeoutError, ValueError, TypeError):
                    return {}
            encode, unet, clip, vae = await asyncio.gather(*(info(n) for n in (
                "TextEncodeQwenImage21", "UNETLoader", "CLIPLoader", "VAELoader")))
            result["nodes_ready"] = bool(encode)
            for model, schema, field in zip(MODEL_FILES, (unet, clip, vae), ("unet_name", "clip_name", "vae_name")):
                choices = node_enum_choices(schema, field)
                found = model[1] in choices
                if comfy.mode == "local":
                    path = comfy.comfy_dir / "models" / model[0] / model[1]
                    found = found and path.is_file() and path.stat().st_size == model[2]
                result["models"].append({"filename": model[1], "installed": found, "size": model[2]})
            standard, turbo = result["variants"]
            standard["ready"] = result["nodes_ready"] and all(m["installed"] for m in result["models"])
            if not result["nodes_ready"]:
                standard["error"] = "引擎尚未載入 Qwen-Image-2.1 節點，請主機管理者更新至支援此模型的 ComfyUI（本版驗證 v0.37.0）並重啟。"
            elif not standard["ready"]:
                standard["error"] = "標準模型尚未齊全，請在 GPU 主機執行 setup_qwen_image.bat。遠端使用者不需下載模型。"
            choices = node_enum_choices(unet, "unet_name")
            turbo_found = TURBO_MODEL_FILE[1] in choices
            if comfy.mode == "local":
                path = comfy.comfy_dir / "models" / TURBO_MODEL_FILE[0] / TURBO_MODEL_FILE[1]
                turbo_found = turbo_found and path.is_file() and path.stat().st_size == TURBO_MODEL_FILE[2]
            turbo["model_installed"] = turbo_found
            manual, custom, select = ({}, {}, {})
            if turbo_found:
                manual, custom, select = await asyncio.gather(*(optional_info(n) for n in (
                    "ManualSigmas", "SamplerCustom", "KSamplerSelect")))

            def input_type(schema, name):
                inputs = schema.get("input", {})
                if not isinstance(inputs, dict):
                    return None
                required, optional = inputs.get("required"), inputs.get("optional")
                required = required if isinstance(required, dict) else {}
                optional = optional if isinstance(optional, dict) else {}
                spec = required.get(name, optional.get(name, []))
                return spec[0] if isinstance(spec, (list, tuple)) and spec else None

            def outputs_match(schema, expected):
                outputs = schema.get("output")
                return isinstance(outputs, (list, tuple)) and list(outputs[:len(expected)]) == expected

            # These schemas protect the final sigma list and LATENT output index;
            # a similarly named node with another contract must not enable Turbo.
            custom_inputs = {"model": "MODEL", "add_noise": "BOOLEAN", "noise_seed": "INT", "cfg": "FLOAT",
                             "positive": "CONDITIONING", "negative": "CONDITIONING", "sampler": "SAMPLER",
                             "sigmas": "SIGMAS", "latent_image": "LATENT"}
            euler_choices = node_enum_choices(select, "sampler_name")
            turbo_nodes_ready = (
                outputs_match(encode, ["CONDITIONING", "CONDITIONING", "LATENT"])
                and input_type(manual, "sigmas") == "STRING" and outputs_match(manual, ["SIGMAS"])
                and all(input_type(custom, name) == kind for name, kind in custom_inputs.items())
                and outputs_match(custom, ["LATENT"])
                and isinstance(euler_choices, (list, tuple)) and "euler" in euler_choices
                and outputs_match(select, ["SAMPLER"])
                and outputs_match(unet, ["MODEL"])
                and outputs_match(clip, ["CLIP"]) and outputs_match(vae, ["VAE"])
            )
            shared_ready = all(model["installed"] for model in result["models"][1:])
            turbo["ready"] = bool(turbo_nodes_ready and turbo_found and shared_ready)
            if not turbo_found or not shared_ready:
                turbo["error"] = "官方 Turbo 模型或共用編碼器／VAE 尚未齊全，請在 GPU 主機安裝後重新檢查。"
            elif not turbo_nodes_ready:
                turbo["error"] = "官方 Turbo 需要相容的 Qwen 編碼、ManualSigmas、SamplerCustom 與 KSamplerSelect（Euler）節點；請主機管理者檢查引擎。"
            result["ready"] = any(profile["ready"] for profile in result["variants"])
            result["error"] = None if result["ready"] else standard["error"] or turbo["error"]
            # Optional adapters must never prevent base-model generation.
            try:
                lora = await info("LoraLoaderModelOnly")
                result["lora_supported"] = bool(lora)
                choices = node_enum_choices(lora, "lora_name")
                result["loras"] = sorted(n for n in choices if is_image_lora(n))
                result["lora_items"] = describe_loras(result["loras"], image=True)
            except (aiohttp.ClientError, TimeoutError, ValueError, TypeError):
                pass
    except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, OSError):
        result["error"] = "暫時無法檢查引擎；請確認 ComfyUI 已啟動或等待目前運算完成後重試。"
        for profile in result["variants"]:
            profile.update(ready=False, error=result["error"])
        result["ready"] = False
    return result


async def image_capabilities(comfy):
    # Independent probes keep either family usable when the other is absent.
    qwen, flux, anima, h3_image = await asyncio.gather(_qwen_capabilities(comfy), flux3_capabilities(comfy),
                                                     anima_capabilities(comfy), h3_image_capabilities(comfy))
    for profile in qwen["variants"]:
        profile.update(modes=["generate", "edit"], reference_limit=10, transparent_supported=True,
                       lora_supported=profile["id"] == "standard", license_url=LICENSE_URL)
        profile["models"] = ([dict(item) for item in qwen["models"]] if profile["id"] == "standard" else
                             [{"filename": TURBO_MODEL_FILE[1], "size": TURBO_MODEL_FILE[2],
                               "installed": profile.get("model_installed", False)}] + [dict(item) for item in qwen["models"][1:]])
    qwen["variants"].append(flux)
    qwen["variants"].append(anima)
    qwen["variants"].append(h3_image)
    qwen["anima_rgba"] = anima
    qwen["h3_image"] = h3_image
    qwen["ready"] = any(profile["ready"] for profile in qwen["variants"])
    if qwen["ready"]:
        qwen["error"] = None
    return qwen


class ImageJobManager:
    def __init__(self, comfy, data_dir, gpu_lock, assets):
        self.comfy, self.gpu_lock, self.assets = comfy, gpu_lock, assets
        self.job_dir, self.output_dir = data_dir / "image_jobs", data_dir / "image_outputs"
        self.job_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.jobs, self.tasks, self.cancel_events = {}, {}, {}
        self.file_lock = asyncio.Lock()
        for path in self.job_dir.glob("*.json"):
            if path.name.endswith(".workflow.json"):
                continue
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
                if not re.fullmatch(r"[a-f0-9]{32}", job["id"]):
                    continue
                if job.get("status") in ACTIVE and not job.get("prompt_id"):
                    job.update(status="interrupted", error="Studio 重啟前尚未送出；可依原設定重新生成。")
                if job.get("mode") != "upscale":
                    job.setdefault("model_variant", "standard")
                self.jobs[job["id"]] = job
            except (OSError, ValueError, KeyError, TypeError):
                continue

    def update(self, job_id, **changes):
        job = self.jobs[job_id]
        job.update(changes, updated_at=now())
        path = self.job_dir / f"{job_id}.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)

    def create(self, payload):
        compiled = compile_image_request(payload)
        return self._create_job(compiled)

    async def create_upscale(self, source_id, payload):
        async with self.file_lock:
            path = self.output_path(source_id)
            source = self.jobs[source_id]
            with Image.open(path) as image:
                compiled = compile_upscale(payload, image.size)
                source_transparent = "A" in image.getbands() and image.getchannel("A").getextrema()[0] < 255
            status = await upscale_capabilities(self.comfy)
            if not status["ready"]:
                raise RequestError(status["error"])
            if not any(m["id"] == compiled["upscale_model"] and m["installed"] for m in status["models"]):
                raise RequestError("所選放大模型尚未安裝在目前引擎。")
            def save_source():
                with Image.open(path) as image:
                    return self.assets.save_image(image, "upscale-source.png", "qwen-image-reference")
            asset = await asyncio.to_thread(save_source)
            description = f"{UPSCALE_MODELS[compiled['upscale_model']]['label']} · {compiled['scale']} 倍增強放大"
            compiled.update(mode="upscale", name=f"{source['name'][:65]} · {compiled['scale']} 倍放大",
                            prompt=description, original_prompt=description, source_job_id=source_id,
                            image_asset_ids=[asset["id"]], steps=None, seed=None, transparent=source_transparent,
                            reference_resolution=1024, lora_name="", lora_strength=0,
                            source_model_variant=source.get("model_variant", source.get("source_model_variant", "standard")))
            return self._create_job(compiled)

    def _create_job(self, compiled):
        first_image_size = None
        for asset_id in compiled["image_asset_ids"]:
            path = self.assets.path_for(asset_id)
            try:
                with Image.open(path) as image:
                    if image.width * image.height > 40_000_000:
                        raise RequestError("參考圖過大，請先縮小到 4,000 萬畫素以內。")
                    if first_image_size is None:
                        first_image_size = image.size
                        # LoadImage applies EXIF orientation. Match its upright
                        # canvas using metadata only, without decoding a large
                        # reference on the event loop or modifying the source.
                        if compiled.get("model_variant") == "h3_image" and compiled["mode"] == "edit":
                            first_image_size = h3_image_reference_canvas_size(image, path)
                    image.verify()
            except RequestError:
                raise
            except (OSError, ValueError, SyntaxError) as error:
                raise RequestError("參考素材必須是有效圖片。") from error
        if compiled.get("model_variant") == "h3_image" and compiled["mode"] == "edit":
            width, height = h3_image_editing_dimensions(first_image_size)
            compiled = {**compiled, "width": width, "height": height,
                        "source_image_size": list(first_image_size), "output_size_policy": "reference_aspect_1mp"}
        job_id = uuid.uuid4().hex
        self.jobs[job_id] = {**compiled, "id": job_id, "type": "qwen_image", "status": "queued",
                             "progress": 0, "prompt_id": None, "error": None, "created_at": now()}
        self.update(job_id)
        self.cancel_events[job_id] = asyncio.Event()
        self.tasks[job_id] = asyncio.create_task(self._run(job_id))
        return self.jobs[job_id]

    async def _complete(self, job_id, history):
        # Accept only the final SaveImage node, never previews or input references.
        candidates = history.get("outputs", {}).get("8", {}).get("images", [])
        output = next((o for o in candidates if o.get("type") == "output" and str(o.get("filename", "")).lower().endswith(".png")), None)
        if not output:
            raise RequestError("引擎完成但未回傳最終 PNG。")
        self.update(job_id, status="preparing", current_node="下載完成圖片", output=output)
        content, _ = await self.comfy.fetch_output(output)
        path = self.output_dir / f"{job_id}.png"
        temporary = path.with_suffix(".tmp")
        await asyncio.to_thread(temporary.write_bytes, content)
        with Image.open(temporary) as image:
            width, height = image.size
            job = self.jobs[job_id]
            if job["mode"] == "upscale" and (width, height) != (job["width"], job["height"]):
                raise RequestError("放大結果尺寸與要求不符。")
            if job.get("model_variant") == "flux3" and job["mode"] == "generate" and (width, height) != (job["width"], job["height"]):
                raise RequestError("FLUX 3 生圖結果尺寸與要求不符，請檢查目前引擎。")
            if job.get("model_variant") == "h3_image":
                if (width, height) != (job["width"], job["height"]):
                    raise RequestError("MiniMax H3 Image 結果尺寸與已確認的輸出規則不符，請檢查目前引擎。")
                if image.format != "PNG":
                    raise RequestError("MiniMax H3 Image 未回傳有效的最終 PNG。")
            rgba = image.mode == "RGBA"
            if job.get("model_variant") == "anima_rgba":
                if (width, height) != (job["width"], job["height"]):
                    raise RequestError("Anima RGBA 生圖結果尺寸與要求不符，請檢查目前引擎。")
                if not rgba:
                    raise RequestError("Anima RGBA 未輸出真正的 RGBA PNG，請檢查專用 VAE 與引擎版本。")
            image.verify()
        changes = {}
        if self.jobs[job_id].get("model_variant") == "anima_rgba":
            with Image.open(temporary) as image:
                alpha = image.getchannel("A")
                extrema, histogram = alpha.getextrema(), alpha.histogram()
                transparent_count = sum(histogram[:255])
                meaningful_fraction = sum(histogram[:128]) / (width * height)
                alpha_warning = None
                if extrema[0] == 255:
                    alpha_warning = "本張 Alpha 全部不透明，請調整構圖或提高 transparent background 的提示詞權重後再比較。"
                elif meaningful_fraction < 0.05:
                    alpha_warning = "本張背景近乎不透明，實際透明背景不到 5%；請調整構圖或提高 transparent background 的提示詞權重後再比較。"
                changes.update(alpha_extrema=list(extrema), alpha_transparent_pixels=transparent_count,
                               alpha_transparent_fraction=transparent_count / (width * height),
                               alpha_meaningful_fraction=meaningful_fraction, alpha_warning=alpha_warning)
        temporary.replace(path)
        if self.jobs[job_id].get("model_variant") == "flux3":
            captions = history.get("outputs", {}).get("48", {}).get("text", [])
            if isinstance(captions, str):
                captions = [captions]
            if isinstance(captions, list) and all(isinstance(value, str) for value in captions):
                expanded = "\n".join(captions).strip()
                if expanded:
                    changes["expanded_prompt"] = expanded
        self.update(job_id, status="completed", progress=100, current_node=None, error=None,
                    local_output=path.name, width=width, height=height, rgba=rgba, finished_at=now(), **changes)

    async def _run(self, job_id):
        job = self.jobs[job_id]
        event = self.cancel_events[job_id]
        try:
            async with self.gpu_lock:
                if event.is_set():
                    raise asyncio.CancelledError
                is_upscale = job["mode"] == "upscale"
                self.update(job_id, status="preparing", current_node="檢查放大模型" if is_upscale else "檢查圖片模型")
                await self.comfy.ensure_running()
                status = await upscale_capabilities(self.comfy) if is_upscale else await image_capabilities(self.comfy)
                if is_upscale:
                    if not status["ready"]:
                        raise RequestError(status["error"])
                else:
                    variant = job.get("model_variant", "standard")
                    if variant not in MODEL_VARIANTS:
                        raise RequestError("圖片模型必須是 Qwen 標準、官方 Turbo、FLUX 3、Anima RGBA 或 MiniMax H3 Image。")
                    profiles = status.get("variants")
                    profile = next((item for item in profiles or [] if item.get("id") == variant), None)
                    # Older standard-job consumers can still supply legacy status;
                    # Turbo always requires its own positive readiness result.
                    ready = profile.get("ready", False) if profile else variant == "standard" and profiles is None and status.get("ready", False)
                    if variant in {"flux3", "anima_rgba", "h3_image"} and profile:
                        mode_ready = profile.get("mode_ready")
                        ready = (ready and mode_ready.get(job["mode"]) is True) if isinstance(mode_ready, dict) else \
                            (ready and job["mode"] in profile.get("modes", ["edit"]))
                    if not ready:
                        mode_error = (profile or {}).get("mode_errors", {}).get(job["mode"]) if variant in {"flux3", "anima_rgba", "h3_image"} else None
                        if variant == "flux3" and profile and job["mode"] == "generate" and "generate" not in profile.get("modes", []):
                            mode_error = "FLUX 3 文字生圖需要新版 Studio，請更新並重新啟動 Studio。"
                        raise RequestError(mode_error or (profile or {}).get("error") or status.get("error") or "所選圖片模型尚未在目前引擎就緒，請重新檢查模型。")
                    validate_variant_lora(variant, job.get("lora_name"), job.get("lora_strength", 1))
                    if variant == "flux3":
                        validate_flux3_request(job)
                    elif variant == "anima_rgba":
                        validate_anima_request(job)
                    elif variant == "h3_image":
                        validate_h3_image_request(job)
                if is_upscale and not any(m["id"] == job["upscale_model"] and m["installed"] for m in status["models"]):
                    raise RequestError("所選放大模型已不在目前引擎中。")
                if job.get("lora_name") and job.get("lora_strength", 1) > 0:
                    if not status.get("lora_supported") or job["lora_name"] not in status.get("loras", []):
                        raise RequestError("所選 LoRA 未在目前引擎提供；請重新檢查模型，或選擇不使用 LoRA。")
                uploaded = {}
                for asset_id in job["image_asset_ids"]:
                    uploaded[asset_id] = await self.comfy.upload_asset(self.assets.path_for(asset_id), f"h3studio/{job_id}")
                if event.is_set():
                    raise asyncio.CancelledError
                workflow_job = ({**job, "native_model_names": profile.get("loader_names", {})}
                                if not is_upscale and variant in {"anima_rgba", "h3_image"} else job)
                workflow = (build_upscale_workflow if is_upscale else build_image_workflow)(workflow_job, uploaded, job_id)
                (self.job_dir / f"{job_id}.workflow.json").write_text(json.dumps(workflow, ensure_ascii=False), encoding="utf-8")
                self.update(job_id, status="running", current_node="送出圖片工作", generation_started_at=now())
                async def callback(update):
                    # Binary previews cannot be stored as job JSON.
                    changes = {k: v for k, v in update.items() if k in {"prompt_id", "progress", "status", "current_node"}}
                    if changes:
                        self.update(job_id, **changes)
                _, history = await self.comfy.run_prompt(workflow, callback, event)
                if event.is_set():
                    raise asyncio.CancelledError
                await self._complete(job_id, history)
        except asyncio.CancelledError:
            self.update(job_id, status="cancelled" if event.is_set() else "interrupted", current_node=None)
        except Exception as error:
            self.update(job_id, status="failed", current_node=None, error=str(error))

    async def recover(self, job_id):
        # Recover the existing engine prompt; never submit a duplicate after restart.
        job = self.jobs[job_id]
        misses = 0
        try:
            async with self.gpu_lock:
                self.update(job_id, status="running", current_node="重新連線既有圖片工作")
                while True:
                    history = await self.comfy.get_history(job["prompt_id"])
                    state = self.comfy.history_state(history)
                    if state == "success":
                        await self._complete(job_id, history)
                        return
                    if state == "error":
                        raise RequestError(self.comfy.history_error(history))
                    queue = await self.comfy.queue_status()
                    if queue["available"]:
                        found = any(row["prompt_id"] == job["prompt_id"] for row in queue["running"] + queue["pending"])
                        misses = 0 if found else misses + 1
                        if misses >= 3:
                            self.update(job_id, status="interrupted", error="引擎已無此圖片工作或歷史，可依原設定重新生成。")
                            return
                    await asyncio.sleep(5)
        except asyncio.CancelledError:
            if job["status"] != "cancelled":
                self.update(job_id, status="interrupted")
        except Exception as error:
            self.update(job_id, status="failed", error=str(error))

    async def cancel(self, job_id):
        job = self.jobs[job_id]
        if job["status"] not in ACTIVE:
            return job
        if job.get("prompt_id"):
            cancelled = await self.comfy.interrupt(job["prompt_id"])
            if not cancelled:
                raise RequestError("工作可能已完成，請重新整理確認結果。")
        self.cancel_events.setdefault(job_id, asyncio.Event()).set()
        if job.get("prompt_id") or job["status"] == "queued":
            task = self.tasks.get(job_id)
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.update(job_id, status="cancelled", current_node=None)
        return job

    async def delete(self, job_id):
        async with self.file_lock:
            if not re.fullmatch(r"[a-f0-9]{32}", job_id):
                raise RequestError("圖片工作編號格式錯誤。")
            job = self.jobs[job_id]
            task = self.tasks.get(job_id)
            if job["status"] not in {"completed", "failed", "cancelled", "interrupted"} or (task and not task.done()):
                raise RequestError("圖片工作仍在執行，請等待完成，或取消並等待狀態更新後再刪除。")
            # References are independent AssetStore copies. Only delete this job's
            # fixed local paths; never follow filenames returned by a remote engine.
            paths = [(self.output_dir, f"{job_id}{suffix}") for suffix in (".png", ".tmp")]
            paths += [(self.job_dir, f"{job_id}{suffix}") for suffix in (".workflow.json", ".tmp", ".json")]
            for root, name in paths:
                if (root / name).resolve().parent != root.resolve():
                    raise RequestError("圖片檔案路徑不在工作資料夾內，已停止刪除。")
            for root, name in paths:
                (root / name).unlink(missing_ok=True)
            self.jobs.pop(job_id)
            self.tasks.pop(job_id, None)
            self.cancel_events.pop(job_id, None)
            return {"deleted": True, "job_id": job_id, "comfy_output_preserved": True, "references_preserved": True}

    def output_path(self, job_id):
        if job_id not in self.jobs or self.jobs[job_id]["status"] != "completed":
            raise RequestError("圖片尚未完成。")
        path = self.output_dir / f"{job_id}.png"
        if not path.is_file():
            raise RequestError("找不到圖片檔案。")
        return path


def register_image_routes(app, static_dir, data_dir):
    manager = ImageJobManager(app["comfy"], data_dir, app["jobs"].gpu_lock, app["assets"])
    app["image_jobs"] = manager

    @web.middleware
    async def errors(request, handler):
        if not request.path.startswith("/api/images/"):
            return await handler(request)
        try:
            return await handler(request)
        except QueueCancelError as error:
            return web.json_response({"error": str(error)}, status=error.status)
        except (RequestError, ValueError, OSError, TypeError) as error:
            return web.json_response({"error": str(error)}, status=400)
        except KeyError:
            return web.json_response({"error": "找不到圖片工作。"}, status=404)
    app.middlewares.append(errors)

    async def page(request):
        return web.FileResponse(static_dir / "images.html")
    async def status(request):
        return web.json_response(await image_capabilities(manager.comfy), headers={"Cache-Control": "no-store"})
    async def upscale_status(request):
        return web.json_response(await upscale_capabilities(manager.comfy), headers={"Cache-Control": "no-store"})
    async def upscale(request):
        return web.json_response(await manager.create_upscale(request.match_info["job_id"], await request.json()), status=202)
    async def create(request):
        payload = await request.json()
        return web.json_response(manager.create(payload), status=202)
    async def listing(request):
        page_number = max(1, int(request.query.get("page", 1)))
        records = sorted(manager.jobs.values(), key=lambda j: j["created_at"], reverse=True)
        focus = request.query.get("focus", "")
        if focus:
            focus_index = next((index for index, item in enumerate(records) if item.get("id") == focus), None)
            if focus_index is not None:
                page_number = focus_index // 12 + 1
        pages = max(1, math.ceil(len(records) / 12))
        page_number = min(page_number, pages)
        return web.json_response({"items": records[(page_number - 1)*12:page_number*12], "page": page_number,
                                  "total_pages": pages, "total": len(records)}, headers={"Cache-Control": "no-store"})
    async def cancel(request):
        return web.json_response(await manager.cancel(request.match_info["job_id"]))
    async def delete(request):
        return web.json_response(await manager.delete(request.match_info["job_id"]))
    async def output(request):
        path = manager.output_path(request.match_info["job_id"])
        headers = {"Content-Disposition": f'attachment; filename="{path.name}"'} if request.query.get("download") == "1" else {}
        return web.FileResponse(path, headers=headers)
    async def use_reference(request):
        async with manager.file_lock:
            path = manager.output_path(request.match_info["job_id"])
            def save():
                with Image.open(path) as image:
                    return manager.assets.save_image(image, "image-reference.png", "qwen-image-reference")
            asset = await asyncio.to_thread(save)
        return web.json_response({**asset, "url": f"/api/assets/{asset['id']}"})
    async def startup(_):
        for job_id, job in manager.jobs.items():
            if job.get("prompt_id") and job["status"] in ACTIVE | {"interrupted"}:
                manager.tasks[job_id] = asyncio.create_task(manager.recover(job_id))
    async def shutdown(_):
        tasks = [t for t in manager.tasks.values() if not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    app.router.add_get("/images", page)
    app.router.add_get("/api/images/status", status)
    app.router.add_get("/api/images/upscale/status", upscale_status)
    app.router.add_get("/api/images/jobs", listing)
    app.router.add_post("/api/images/jobs", create)
    app.router.add_delete("/api/images/jobs/{job_id}", delete)
    app.router.add_post("/api/images/jobs/{job_id}/cancel", cancel)
    app.router.add_get("/api/images/jobs/{job_id}/image", output)
    app.router.add_post("/api/images/jobs/{job_id}/reference", use_reference)
    app.router.add_post("/api/images/jobs/{job_id}/upscale", upscale)
    app.on_startup.append(startup)
    app.on_cleanup.append(shutdown)
    return manager
