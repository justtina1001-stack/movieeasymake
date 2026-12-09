"""Native MiniMax H3 Image generation and ordered reference editing.

The six-step PDD grid belongs to the checkpoint and native model sampling.
The prompt goes directly to the official conditioning node; no image, prompt
enhancer, negative prompt or H3-video sampling patch is substituted silently.
"""
from __future__ import annotations

import asyncio
import math
from pathlib import Path
import re
import struct

import aiohttp
from PIL import Image

from domain import RequestError
from h3_image_models import (DIFFUSION_MODEL_FILE, ENCODER_MODEL_FILES, VAE_MODEL_FILE,
                             GENERATION_MAX_PIXELS, REFERENCE_LIMIT, REFERENCE_MAX_PIXELS,
                             LICENSE_NAME, LICENSE_URL, MIN_COMFY_VERSION, STEPS, GUIDANCE)


REFERENCE_MEMORY_NOTE = ("圖 1 是編輯主圖，其餘依順序對應 <Picture 2> 等參考。"
                         "輸出依主圖比例產生約 1MP；官方內部仍會把參考圖短邊調整到 1024～2048，"
                         "多張或長寬差距大的參考圖會增加顯存負擔，16GB 建議先從單張開始。")
PNG_EXIF_MAX_BYTES = 1024 * 1024
PNG_MAX_CHUNKS = 8192


def _png_exif(path):
    """Read a PNG's optional eXIf even after IDAT, without decoding pixels.

    Pillow's header info omits legal late eXIf chunks. Calling getexif() finds
    them by loading the image, which is expensive and also breaks verify().
    Walk bounded chunk headers instead; the caller still runs Pillow verify()
    for the original file's chunk CRCs. Never rewrite or replace the source.
    """
    with Path(path).open("rb") as source:
        size = source.seek(0, 2)
        source.seek(0)
        if source.read(8) != b"\x89PNG\r\n\x1a\n":
            raise RequestError("主圖 PNG 標頭無效，請重新儲存圖片。")
        metadata = None
        for _ in range(PNG_MAX_CHUNKS):
            position = source.tell()
            if position + 12 > size:
                raise RequestError("主圖 PNG 區塊不完整或缺少結尾，請重新儲存圖片。")
            header = source.read(8)
            if len(header) != 8:
                raise RequestError("主圖 PNG 區塊標頭不完整。")
            length, kind = struct.unpack(">I4s", header)
            end = position + 12 + length
            if length > 0x7FFFFFFF or end > size:
                raise RequestError("主圖 PNG 區塊長度超出檔案範圍，請重新儲存圖片。")
            if kind == b"eXIf":
                if metadata is not None:
                    raise RequestError("主圖 PNG 有重複的 EXIF 方向資料，請重新儲存圖片。")
                if not 0 < length <= PNG_EXIF_MAX_BYTES:
                    raise RequestError("主圖 PNG 的 EXIF 資料超過 1MiB 或為空，無法安全確認方向；請重新儲存圖片。")
                metadata = source.read(length)
            source.seek(end)  # Skip IDAT and other payloads, including CRC bytes.
            if kind == b"IEND":
                if length != 0:
                    raise RequestError("主圖 PNG 結尾格式錯誤，請重新儲存圖片。")
                return metadata
        raise RequestError("主圖 PNG 超過 8,192 個區塊，無法安全確認方向；請重新儲存圖片。")


def reference_canvas_size(image, path):
    """Match native LoadImage's upright width/height using metadata only."""
    orientation = None
    exif_bytes = _png_exif(path) if image.format == "PNG" else image.info.get("exif")
    if exif_bytes:
        if not isinstance(exif_bytes, (bytes, bytearray)) or len(exif_bytes) > PNG_EXIF_MAX_BYTES:
            raise RequestError("主圖 EXIF 資料過大或格式錯誤，請重新儲存圖片。")
        try:
            metadata = Image.Exif()
            metadata.load(exif_bytes)
            orientation = metadata.get(274)
        except (OSError, ValueError, SyntaxError, TypeError, struct.error) as error:
            raise RequestError("主圖 EXIF 資料無效，無法確認方向；請重新儲存圖片。") from error
    elif hasattr(image, "tag_v2"):
        orientation = image.tag_v2.get(274)
    if orientation is not None and (type(orientation) is not int or not 1 <= orientation <= 8):
        raise RequestError("主圖 EXIF 方向格式錯誤，請重新儲存圖片。")
    return image.size[::-1] if orientation in {5, 6, 7, 8} else image.size


def validate_request(payload):
    mode = payload.get("mode", "generate")
    if mode not in {"generate", "edit"}:
        raise RequestError("MiniMax H3 Image 模式必須是文字生圖或參考圖編輯。")
    refs = payload.get("image_asset_ids", [])
    if (not isinstance(refs, list) or len(refs) > REFERENCE_LIMIT
            or any(not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value) for value in refs)):
        raise RequestError(f"MiniMax H3 Image 最多支援 {REFERENCE_LIMIT} 張已上傳參考圖。")
    if mode == "generate" and refs:
        raise RequestError("MiniMax H3 Image 文字生圖不使用參考圖片；有主圖時請選擇參考圖編輯。")
    if mode == "edit" and not refs:
        raise RequestError("MiniMax H3 Image 編輯至少需要一張主圖。")
    if payload.get("transparent", False):
        raise RequestError("MiniMax H3 Image 不提供原生透明輸出；需要 RGBA 時請切換 Qwen 或 Anima。")
    if not isinstance(payload.get("lora_name", ""), str) or payload.get("lora_name", ""):
        raise RequestError("MiniMax H3 Image 本版不支援額外 LoRA；原 Qwen LoRA 可保留並切回使用。")
    negative = payload.get("negative_prompt", "")
    if not isinstance(negative, str) or negative.strip():
        raise RequestError("MiniMax H3 Image 固定 CFG 1，不使用負面提示詞；請將要保留或修改的內容寫入主描述。")
    if "batch_size" in payload and (type(payload["batch_size"]) is not int or payload["batch_size"] != 1):
        raise RequestError("MiniMax H3 Image 本版每次只生成一張圖片。")
    for field in ("width", "height"):
        value = payload.get(field, 1024)
        if type(value) is not int or not 256 <= value <= 2048 or value % 32:
            raise RequestError("MiniMax H3 Image 寬高必須是 256～2048 的整數，並為 32 的倍數。")
    if payload.get("width", 1024) * payload.get("height", 1024) > GENERATION_MAX_PIXELS:
        raise RequestError("MiniMax H3 Image 本版文字生圖最多 4,194,304 像素。")


def compiled_fields(payload):
    edit = payload.get("mode", "generate") == "edit"
    return dict(steps=STEPS, cfg=GUIDANCE, sampler_name="euler", scheduler="simple", batch_size=1,
                transparent=False, lora_name="", lora_strength=0, reference_resolution=1024,
                output_size_policy="reference_aspect_1mp" if edit else "requested_dimensions",
                output_format="PNG", prompt_preparation="h3_image_verbatim_v1",
                reference_max_pixels=REFERENCE_MAX_PIXELS)


def editing_dimensions(size):
    """Fit image_1 near 1MP without stretching/cropping, on the native /32 grid.

    Integer alignment can change the exact ratio by less than a grid cell. The
    source ratio is never replaced by the hidden generation form's square size.
    An extreme image cannot fit the 256..2048 bounds and is rejected explicitly.
    """
    if not isinstance(size, (tuple, list)) or len(size) != 2:
        raise RequestError("MiniMax H3 Image 無法讀取有效的主圖尺寸。")
    width, height = size
    if (type(width) is not int or type(height) is not int or min(width, height) <= 0
            or max(width, height) / min(width, height) > 8):
        raise RequestError("MiniMax H3 Image 主圖長寬比例過於極端；請先裁切至 8:1～1:8 之內，再保留主圖比例編輯。")
    scale = min(math.sqrt(REFERENCE_MAX_PIXELS / (width * height)), 2048 / width, 2048 / height)
    ideal_w, ideal_h = width * scale, height * scale
    choices = []
    for w in range(max(256, math.floor(ideal_w / 32) * 32 - 32), min(2048, math.ceil(ideal_w / 32) * 32 + 32) + 1, 32):
        for h in range(max(256, math.floor(ideal_h / 32) * 32 - 32), min(2048, math.ceil(ideal_h / 32) * 32 + 32) + 1, 32):
            if w * h <= REFERENCE_MAX_PIXELS:
                distance = ((w - ideal_w) / ideal_w) ** 2 + ((h - ideal_h) / ideal_h) ** 2
                choices.append((distance, abs(w / h - width / height), -w * h, w, h))
    if not choices:
        raise RequestError("MiniMax H3 Image 無法在本版尺寸範圍保留主圖比例；請先裁切主圖。")
    selected = min(choices)
    return selected[-2], selected[-1]


def _path_name(value):
    return value.replace("\\", "/") if isinstance(value, str) else ""


def build_workflow(compiled, uploaded, job_id):
    validate_request(compiled)
    recipe = {"steps": STEPS, "cfg": GUIDANCE, "sampler_name": "euler", "scheduler": "simple", "batch_size": 1}
    if any(compiled.get(key, value) != value for key, value in recipe.items()):
        raise RequestError("MiniMax H3 Image 配方與固定六步 PDD 設定不符，請重新建立工作。")
    if compiled["mode"] == "edit" and compiled["width"] * compiled["height"] > REFERENCE_MAX_PIXELS:
        raise RequestError("MiniMax H3 Image 編輯輸出最多約 1MP，請重新讀取主圖尺寸。")
    names = compiled.get("native_model_names") or {}
    if not isinstance(names, dict):
        raise RequestError("MiniMax H3 Image 引擎模型名稱格式錯誤。")

    def name(field, models):
        selected = names.get(field, models[0][1])
        if _path_name(selected) not in {model[1] for model in models}:
            raise RequestError("MiniMax H3 Image 引擎模型與已驗證配方不符。")
        return selected

    def node(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}

    graph = {
        "1": node("UNETLoader", unet_name=name("unet_name", (DIFFUSION_MODEL_FILE,)), weight_dtype="default"),
        "2": node("CLIPLoader", clip_name=name("clip_name", ENCODER_MODEL_FILES), type="minimax", device="default"),
        "3": node("VAELoader", vae_name=name("vae_name", (VAE_MODEL_FILE,))),
        "4": node("MiniMaxH3ImageConditioning", clip=["2", 0], vae=["3", 0], prompt=compiled["prompt"],
                  width=compiled["width"], height=compiled["height"]),
        "5": node("ConditioningZeroOut", conditioning=["4", 0]),
        "6": node("KSampler", model=["1", 0], positive=["4", 0], negative=["5", 0], latent_image=["4", 1],
                  seed=compiled["seed"], steps=STEPS, cfg=GUIDANCE, sampler_name="euler", scheduler="simple", denoise=1.0),
        "7": node("VAEDecode", samples=["6", 0], vae=["3", 0]),
        "8": node("SaveImage", images=["7", 0], filename_prefix=f"H3Studio/H3Image/{job_id}"),
    }
    for index, asset_id in enumerate(compiled["image_asset_ids"], 1):
        if asset_id not in uploaded:
            raise RequestError("MiniMax H3 Image 參考圖尚未上傳至目前引擎。")
        load = str(10 + index)
        graph[load] = node("LoadImage", image=uploaded[asset_id])
        graph["4"]["inputs"][f"images.image_{index}"] = [load, 0]
    return graph


def _input(schema, field):
    inputs = schema.get("input", {}) if isinstance(schema, dict) else {}
    if not isinstance(inputs, dict):
        return []
    for section in ("required", "optional"):
        values = inputs.get(section)
        if isinstance(values, dict) and field in values:
            value = values[field]
            return value if isinstance(value, (list, tuple)) else []
    return []


def _choices(schema, field):
    spec = _input(schema, field)
    if not spec:
        return []
    meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if meta.get("multiselect", False) is not False:
        return []
    values = spec[0] if isinstance(spec[0], (list, tuple)) else meta.get("options") if spec[0] == "COMBO" else None
    return list(values) if isinstance(values, (list, tuple)) and all(isinstance(value, str) for value in values) else []


def compatible_nodes(schemas, mode="generate"):
    if not isinstance(schemas, dict) or mode not in {"generate", "edit"}:
        return False
    contracts = {
        "UNETLoader": ({}, ["MODEL"]), "CLIPLoader": ({}, ["CLIP"]), "VAELoader": ({}, ["VAE"]),
        "MiniMaxH3ImageConditioning": ({"clip": "CLIP", "vae": "VAE", "prompt": "STRING", "width": "INT", "height": "INT"}, ["CONDITIONING", "LATENT"]),
        "ConditioningZeroOut": ({"conditioning": "CONDITIONING"}, ["CONDITIONING"]),
        "KSampler": ({"model": "MODEL", "seed": "INT", "steps": "INT", "cfg": "FLOAT", "positive": "CONDITIONING",
                      "negative": "CONDITIONING", "latent_image": "LATENT", "denoise": "FLOAT"}, ["LATENT"]),
        "VAEDecode": ({"samples": "LATENT", "vae": "VAE"}, ["IMAGE"]),
        "SaveImage": ({"images": "IMAGE", "filename_prefix": "STRING"}, []),
    }
    if mode == "edit":
        contracts["LoadImage"] = ({}, ["IMAGE", "MASK"])
    for name, (fields, outputs) in contracts.items():
        schema = schemas.get(name, {})
        if not isinstance(schema, dict):
            return False
        actual = schema.get("output")
        if (not isinstance(actual, (list, tuple)) or list(actual[:len(outputs)]) != outputs
                or not all(_input(schema, field)[:1] == [kind] for field, kind in fields.items())):
            return False
    if mode == "edit":
        images = _input(schemas["MiniMaxH3ImageConditioning"], "images")
        meta = images[1] if len(images) > 1 and isinstance(images[1], dict) else {}
        template = meta.get("template", {})
        if (not images or images[0] != "COMFY_AUTOGROW_V3" or not isinstance(template, dict)
                or template.get("prefix") != "image_" or type(template.get("max")) is not int
                or template["max"] < REFERENCE_LIMIT
                or _input({"input": template.get("input", {})}, "image")[:1] != ["IMAGE"]
                or not _input(schemas["LoadImage"], "image")):
            return False
    return ("minimax" in _choices(schemas["CLIPLoader"], "type")
            and "default" in _choices(schemas["CLIPLoader"], "device")
            and "default" in _choices(schemas["UNETLoader"], "weight_dtype")
            and "euler" in _choices(schemas["KSampler"], "sampler_name")
            and "simple" in _choices(schemas["KSampler"], "scheduler")
            and schemas["SaveImage"].get("output_node") is True)


async def capabilities(comfy):
    result = dict(id="h3_image", label="MiniMax H3 Image", ready=False, steps=STEPS, fixed_steps=STEPS,
                  cfg=GUIDANCE, sampler_name="euler", scheduler="simple", batch_size=1,
                  modes=["generate", "edit"], mode_ready={"generate": False, "edit": False}, mode_errors={},
                  generation_min_dimension=256, generation_max_dimension=2048, generation_dimension_step=32,
                  generation_max_pixels=GENERATION_MAX_PIXELS, reference_limit=REFERENCE_LIMIT,
                  reference_max_pixels=REFERENCE_MAX_PIXELS, reference_megapixels=1.0,
                  editing_size_policy="reference_aspect_1mp", reference_note=REFERENCE_MEMORY_NOTE,
                  transparent_supported=False, native_alpha=False, lora_supported=False,
                  negative_prompt_supported=False, prompt_preparation="verbatim",
                  minimum_comfyui_version=MIN_COMFY_VERSION, core_supported=False,
                  license=LICENSE_NAME, license_url=LICENSE_URL, nodes_ready=False, mode_nodes_ready={},
                  model_filename=DIFFUSION_MODEL_FILE[1], models=[], loader_names={}, error=None)
    names = ("UNETLoader", "CLIPLoader", "VAELoader", "MiniMaxH3ImageConditioning", "ConditioningZeroOut",
             "KSampler", "VAEDecode", "SaveImage", "LoadImage")
    schemas = {}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async def info(name):
                try:
                    async with session.get(f"{comfy.base_url}/object_info/{name}", headers=comfy.auth_headers()) as response:
                        response.raise_for_status()
                        payload = await response.json()
                        value = payload.get(name, {}) if isinstance(payload, dict) else {}
                        return value if isinstance(value, dict) else {}
                except (aiohttp.ClientError, TimeoutError, ValueError, TypeError):
                    return {}
            schemas.update(zip(names[:3], await asyncio.gather(*(info(name) for name in names[:3]))))
            if any(_path_name(value) == DIFFUSION_MODEL_FILE[1] for value in _choices(schemas["UNETLoader"], "unet_name")):
                schemas.update(zip(names[3:], await asyncio.gather(*(info(name) for name in names[3:]))))
            try:
                async with session.get(f"{comfy.base_url}/system_stats", headers=comfy.auth_headers()) as response:
                    response.raise_for_status()
                    stats = await response.json()
                    version = stats.get("system", {}).get("comfyui_version", "")
                    match = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:$|[-+])", version) if isinstance(version, str) else None
                    result["comfyui_version"] = version if isinstance(version, str) else None
                    minimum = tuple(int(part) for part in MIN_COMFY_VERSION.split("."))
                    result["core_supported"] = bool(match and tuple(map(int, match.groups())) >= minimum)
            except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, AttributeError):
                pass

        def installed(model, loader, field):
            native = next((value for value in _choices(schemas.get(loader, {}), field) if _path_name(value) == model[1]), None)
            found = native is not None
            if comfy.mode == "local":
                path = Path(comfy.comfy_dir) / "models" / model[0] / model[1]
                found = found and path.is_file() and path.stat().st_size == model[2]
            return bool(found), native

        encoder = next((model for model in ENCODER_MODEL_FILES if installed(model, "CLIPLoader", "clip_name")[0]), ENCODER_MODEL_FILES[0])
        for model, loader, field in ((DIFFUSION_MODEL_FILE, "UNETLoader", "unet_name"),
                                     (encoder, "CLIPLoader", "clip_name"), (VAE_MODEL_FILE, "VAELoader", "vae_name")):
            found, native = installed(model, loader, field)
            result["models"].append({"filename": model[1], "installed": found, "size": model[2]})
            if found:
                result["loader_names"][field] = native
        result["mode_nodes_ready"] = {mode: compatible_nodes(schemas, mode) for mode in ("generate", "edit")}
        result["nodes_ready"] = any(result["mode_nodes_ready"].values())
        models_ready = all(model["installed"] for model in result["models"])
        result["mode_ready"] = {mode: result["core_supported"] and models_ready and ready
                                for mode, ready in result["mode_nodes_ready"].items()}
        if not result["core_supported"]:
            result["error"] = f"MiniMax H3 Image 需要可確認的 ComfyUI {MIN_COMFY_VERSION} 以上原生核心以載入圖片 PDD 模型，請主機管理者更新並重新啟動引擎。"
        elif not models_ready:
            result["error"] = "MiniMax H3 Image 模型尚未齊全，請在 GPU 主機執行 setup_h3_image.bat；遠端使用者不需下載。"
        elif not result["nodes_ready"]:
            result["error"] = "MiniMax H3 Image 需要相容的原生圖片 Conditioning、VAE 與固定六步採樣節點，請主機管理者檢查引擎。"
        for mode, ready in result["mode_ready"].items():
            if not ready:
                result["mode_errors"][mode] = result["error"] or "MiniMax H3 Image 原生編輯節點或有序多圖輸入尚未相容，請檢查引擎。"
        result["ready"] = any(result["mode_ready"].values())
        if result["ready"]:
            result["error"] = None
    except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, OSError):
        result["error"] = "暫時無法檢查 MiniMax H3 Image；請確認 ComfyUI 已啟動或等待目前運算完成後重試。"
        result["mode_errors"] = {mode: result["error"] for mode in ("generate", "edit")}
    return result
