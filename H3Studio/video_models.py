"""Video model identities, explicit released recipes and runtime capability checks."""
from __future__ import annotations

import re


VIDEO_MODEL_H3 = "h3"
VIDEO_MODEL_FAST = "fasth3_omni_nvfp4"
VIDEO_MODEL_PIKA = "pika_h3_flex"
VIDEO_MODEL_REF_PATCH = "h3_ref_patch"
VIDEO_MODEL_FREEVIDEO = "freevideo_vdn_h3"
VIDEO_MODEL_DMAD = "dmad_h3_8step"
VIDEO_MODELS = (VIDEO_MODEL_H3, VIDEO_MODEL_FAST, VIDEO_MODEL_PIKA, VIDEO_MODEL_REF_PATCH, VIDEO_MODEL_FREEVIDEO, VIDEO_MODEL_DMAD)
VIDEO_MODES = ("t2v", "fl2va", "r2v", "replace", "extend", "symbol_loop", "popup_panel", "mg_animation")
REFERENCE_VIDEO_MODES = ("r2v", "replace", "popup_panel", "mg_animation")
FIXED_RECIPE_MODELS = (VIDEO_MODEL_FAST, VIDEO_MODEL_PIKA, VIDEO_MODEL_REF_PATCH, VIDEO_MODEL_FREEVIDEO, VIDEO_MODEL_DMAD)
# FreeVideo tiers. Weight placement is managed by its
# isolated worker; none of the native-H3 sampling or VAE patches are layered on.
FREEVIDEO_QUALITY_RECIPES = {
    "fast": {"two_pass": False, "base_steps": 2, "refine_steps": 3, "step_cache": "none", "upscale_factor": "2", "fast_mode": "fast2"},
    "light": {"two_pass": True, "base_steps": 8, "refine_steps": 3, "step_cache": "none", "upscale_factor": "2"},
    "medium": {"two_pass": True, "base_steps": 8, "refine_steps": 3, "step_cache": "none", "upscale_factor": "1.5"},
    "high": {"two_pass": False, "base_steps": 16, "refine_steps": 3, "step_cache": "easycache-av", "upscale_factor": "2"},
    "max": {"two_pass": False, "base_steps": 20, "refine_steps": 3, "step_cache": "easycache-av", "upscale_factor": "2"},
}
FREEVIDEO_REFERENCE_WARNING = "VDN-H3 的多模態參考屬實驗功能，作者未以參考任務訓練底模；角色一致性、聲線與嘴型需檢查生成結果。"
FREEVIDEO_QUALITIES = tuple(FREEVIDEO_QUALITY_RECIPES)
FREEVIDEO_PREVIEW_MODES = ("t2v", "fl2va", "r2v")
FREEVIDEO_PREVIEW_QUALITIES = tuple(name for name, recipe in FREEVIDEO_QUALITY_RECIPES.items() if recipe["two_pass"])
FREEVIDEO_PREVIEW_UNAVAILABLE = "這個運算引擎尚未準備好 FreeVideo 預覽與精修；請確認 GPU 主機已載入相容版本。"
FREEVIDEO_FAST_UNAVAILABLE = "FreeVideo Fast 極速檔尚未就緒；請在 GPU 主機升級至 v0.6.25，並執行 setup_freevideo.bat --install-fast。"
PIKA_LORA_FILENAMES = {
    "fl2va": "pika_h3_flex_fl2va_v1_bf16.safetensors",
    "ref2va": "pika_h3_flex_ref2va_v1_bf16.safetensors",
}
PIKA_LORA_SIZE = 1956172304
PIKA_STEPS = 6
# Author's already-video-shifted Comfy schedule. Do not apply SigmaShift again.
PIKA_SIGMAS = (1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0)
PIKA_SIGMAS_TEXT = "1, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0"
REF_PATCH_FILENAME = "minimax_h3_ref_patch.safetensors"
REF_PATCH_SIZE = 147907688
FASTH3_REPO = "FastVideo/FastH3-Omni-NVFP4-QAD-Comfy"
FASTH3_REVISION = "36dbf15cd11113471114b1040c4f38646c031549"
FASTH3_FILENAME = "fasth3_omniref_qad_nvfp4_comfy.safetensors"
FASTH3_SIZE = 13773998700
FASTH3_SHA256 = "bf25ee58df65b4dfee349d612f7ac62a2fea0dddd1e68eb37e75c8ce8b166f5a"
FASTH3_LICENSE_URL = "https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE"
FASTH3_COMFY_REVISION = "b1a247c9cf9dbfda4b2c0a0c1d50950667eeaa0c"
FASTH3_MIN_COMFY_VERSION = "0.42.0"
FASTH3_STEPS = 8
DMAD_H3_LORA_FILENAME = "dmad_minimax_h3_8step_full_critic_comfyui.safetensors"
DMAD_H3_LORA_SIZE = 1956196016
DMAD_H3_LICENSE_URL = "https://huggingface.co/ZhengmingYu/DMAD/blob/main/LICENSE"
DMAD_H3_STEPS = 8
DMAD_H3_SCHEDULER = "simple"
DMAD_H3_SAMPLER = "lcm"
DMAD_H3_VIDEO_SHIFT = 12.0
DMAD_H3_AUDIO_SHIFT = 2.0
DMAD_H3_STOCK_MAX_FRAMES = 124
DMAD_H3_UNSUPPORTED_MODE = "DMAD H3 8 步版只支援文生影片，含原生聲音。需要參考素材、首尾幀或續接時，請選擇其他影片模型。"
DMAD_H3_LONG_DURATION_UNAVAILABLE = "這個運算引擎的 H3 省顯存節點未就緒。DMAD H3 請選擇 5 秒，或更新引擎的 H3-Optimizations 後再生成長片。"
H3_MEMORY_OPTIMIZATION_SETTINGS = {
    "fused_qkv": "auto",
    "mlp_memory": "auto",
    "chunk_rows": 4096,
    "preserve_precision": True,
    "precision_mode": "Auto",
    "qkv_streaming_mode": "Auto",
    "embedding_memory_mode": "Auto",
    "kitchen_v_memory_mode": "Standard",
}
VIDEO_MODEL_LORAS = frozenset((*PIKA_LORA_FILENAMES.values(), DMAD_H3_LORA_FILENAME))


def normalize_video_model(value):
    if value is None or value == "":
        return VIDEO_MODEL_H3
    if not isinstance(value, str) or value not in VIDEO_MODELS:
        raise ValueError("影片模型必須是原版 H3、FastH3、DMAD H3、Pika H3 Flex、H3 Ref Patch 或 FreeVideo／VDN-H3。")
    return value


def normalize_freevideo_quality(value):
    if value is None or value == "":
        return "medium"
    if not isinstance(value, str) or value not in FREEVIDEO_QUALITY_RECIPES:
        raise ValueError("FreeVideo 品質必須是 fast、light、medium、high 或 max。")
    return value


def blackwell_device(stats):
    devices = stats.get("devices", []) if isinstance(stats, dict) else []
    if not isinstance(devices, list):
        return False
    for device in devices:
        if not isinstance(device, dict) or device.get("type") != "cuda":
            continue
        name = device.get("name", "")
        if isinstance(name, str) and re.search(r"\b(?:RTX\s+50\d{2}|Blackwell|(?:GB|B)(?:100|200|300))\b", name, re.I):
            return True
    return False


def _input(schema, name):
    inputs = schema.get("input", {})
    for section in ("required", "optional"):
        values = inputs.get(section, {})
        if isinstance(values, dict) and name in values:
            return values[name]
    return []


def input_choices(schema, name):
    """Read both legacy list and current COMBO node declarations."""
    spec = _input(schema, name)
    if not spec:
        return []
    if isinstance(spec[0], (list, tuple)):
        return spec[0]
    return spec[1].get("options", []) if len(spec) > 1 and isinstance(spec[1], dict) else []


def fasth3_node_support(schemas, *, require_shift=True):
    """Contracts required by the two native H3 conditioning paths and guides."""
    common = {"clip": "CLIP", "prompt": "STRING", "width": "INT", "height": "INT", "length": "INT"}
    contracts = {
        "MiniMaxH3ImageToVideo": {**common, "vae": "VAE", "first_frame": "IMAGE", "last_frame": "IMAGE"},
        "MiniMaxH3ReferenceToVideo": {**common, "vae": "VAE", "audio_vae": "VAE"},
        "MiniMaxH3AddGuide": {"positive": "CONDITIONING", "latent": "LATENT", "vae": "VAE", "image": "IMAGE", "frame_idx": "INT"},
    }
    if require_shift:
        contracts["MiniMaxH3SigmaShift"] = {"model": "MODEL", "shift_video": "FLOAT", "shift_audio": "FLOAT"}
    try:
        for name, fields in contracts.items():
            schema = schemas[name]
            if not all(_input(schema, field) and _input(schema, field)[0] == kind for field, kind in fields.items()):
                return False
        if any(list(schemas[name].get("output", []))[:2] != ["CONDITIONING", "LATENT"]
               for name in ("MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo")):
            return False
        ref = schemas["MiniMaxH3ReferenceToVideo"]
        for name, prefix, maximum, kind in (("ref_images", "ref_image_", 9, "IMAGE"),
                                             ("ref_videos", "ref_video_", 3, "IMAGE"),
                                             ("ref_video_audios", "ref_video_audio_", 3, "AUDIO"),
                                             ("ref_audios", "ref_audio_", 3, "AUDIO")):
            spec = _input(ref, name)
            template = spec[1].get("template", {}) if len(spec) > 1 and isinstance(spec[1], dict) else {}
            if (not spec or spec[0] != "COMFY_AUTOGROW_V3" or template.get("prefix") != prefix
                    or template.get("max", 0) < maximum
                    or _input({"input": template.get("input", {})}, name[:-1])[:1] != [kind]):
                return False
        return (list(schemas["MiniMaxH3AddGuide"].get("output", []))[:1] == ["CONDITIONING"]
                and (not require_shift or list(schemas["MiniMaxH3SigmaShift"].get("output", []))[:1] == ["MODEL"]))
    except (KeyError, TypeError, AttributeError):
        return False


def pika_node_support(schemas):
    manual = schemas.get("ManualSigmas", {})
    return (fasth3_node_support(schemas, require_shift=False)
            and _input(manual, "sigmas")[:1] == ["STRING"]
            and list(manual.get("output", []))[:1] == ["SIGMAS"]
            and "lcm" in input_choices(schemas.get("KSamplerSelect", {}), "sampler_name"))


def dmad_h3_node_support(schemas):
    """Validate the native Comfy graph used by the released T2AV student."""
    contracts = {
        "MiniMaxH3ImageToVideo": ({"clip": "CLIP", "vae": "VAE", "prompt": "STRING",
                                  "width": "INT", "height": "INT", "length": "INT"}, ["CONDITIONING", "LATENT"]),
        "LoraLoaderModelOnly": ({"model": "MODEL", "strength_model": "FLOAT"}, ["MODEL"]),
        "MiniMaxH3SigmaShift": ({"model": "MODEL", "shift_video": "FLOAT", "shift_audio": "FLOAT"}, ["MODEL"]),
        "BasicScheduler": ({"model": "MODEL", "steps": "INT", "denoise": "FLOAT"}, ["SIGMAS"]),
        "BasicGuider": ({"model": "MODEL", "conditioning": "CONDITIONING"}, ["GUIDER"]),
        "SamplerCustomAdvanced": ({"noise": "NOISE", "guider": "GUIDER", "sampler": "SAMPLER",
                                   "sigmas": "SIGMAS", "latent_image": "LATENT"}, ["LATENT"]),
    }
    try:
        return (all(all(_input(schemas[name], field)[:1] == [kind] for field, kind in fields.items())
                    and list(schemas[name].get("output", []))[:len(outputs)] == outputs
                    for name, (fields, outputs) in contracts.items())
                and DMAD_H3_SCHEDULER in input_choices(schemas["BasicScheduler"], "scheduler")
                and DMAD_H3_SAMPLER in input_choices(schemas["KSamplerSelect"], "sampler_name"))
    except (KeyError, TypeError, AttributeError):
        return False


def dmad_h3_memory_node_support(schemas):
    memory = schemas.get("H3MemoryOptimization", {})
    try:
        return (_input(memory, "model")[:1] == ["MODEL"]
                and _input(memory, "chunk_rows")[:1] == ["INT"]
                and _input(memory, "preserve_precision")[:1] == ["BOOLEAN"]
                and list(memory.get("output", []))[:1] == ["MODEL"]
                and all(value in input_choices(memory, name) for name, value in H3_MEMORY_OPTIMIZATION_SETTINGS.items()
                        if isinstance(value, str)))
    except (TypeError, AttributeError):
        return False


def ref_patch_node_support(schemas):
    patch = schemas.get("MiniMaxH3RefPatchLoader", {})
    return (fasth3_node_support(schemas, require_shift=False)
            and _input(patch, "model")[:1] == ["MODEL"]
            and _input(patch, "ref_strength")[:1] == ["FLOAT"]
            and REF_PATCH_FILENAME in input_choices(patch, "patch_name")
            and list(patch.get("output", []))[:1] == ["MODEL"])


def freevideo_node_support(schemas):
    """Validate the file-backed media/worker interface, never generic CLIP inputs."""
    contracts = {
        "FreeVideoGenerate": {"text": "STRING", "width": "INT", "height": "INT", "seconds": "FLOAT", "seed": "INT",
                              "media": "FREEVIDEO_MEDIA", "frames": "INT", "two_pass": "BOOLEAN", "base_steps": "INT",
                              "refine_steps": "INT", "force_regenerate": "BOOLEAN", "preview": "BOOLEAN"},
        "FreeVideoMedia": {"assets": "STRING"},
        "SaveVideo": {"video": "VIDEO", "filename_prefix": "STRING"},
    }
    try:
        for name, fields in contracts.items():
            if not all(_input(schemas[name], field)[:1] == [kind] for field, kind in fields.items()):
                return False
        return (list(schemas["FreeVideoGenerate"].get("output", []))[:1] == ["VIDEO"]
                and list(schemas["FreeVideoMedia"].get("output", []))[:1] == ["FREEVIDEO_MEDIA"]
                and {"none", "easycache-av"}.issubset(input_choices(schemas["FreeVideoGenerate"], "step_cache"))
                and {"1.5", "2"}.issubset(input_choices(schemas["FreeVideoGenerate"], "upscale_factor")))
    except (KeyError, TypeError, AttributeError):
        return False


def freevideo_preview_node_support(schemas):
    generate = schemas.get("FreeVideoGenerate", {})
    try:
        return (freevideo_node_support(schemas)
                and _input(generate, "refine_from")[:1] == ["STRING"]
                and list(generate.get("output", []))[:2] == ["VIDEO", "STRING"])
    except (TypeError, AttributeError):
        return False


def freevideo_fast_node_support(schemas):
    return (freevideo_node_support(schemas)
            and "fast2" in input_choices(schemas["FreeVideoGenerate"], "fast_mode"))


def video_model_profiles(inventory):
    inventory = inventory if isinstance(inventory, dict) else {}
    shared = bool(inventory.get("text_encoder") and inventory.get("audio_vae") and inventory.get("video_vae"))
    h3_mode_ready = {mode: shared and bool(inventory.get("ref2va" if mode in {"r2v", "replace", "popup_panel", "mg_animation"} else "fl2va"))
                     for mode in VIDEO_MODES}
    fast_error = None
    if not inventory.get(VIDEO_MODEL_FAST):
        fast_error = "FastH3-Omni NVFP4 尚未安裝，請在 GPU 主機執行 setup_fasth3_omni.bat。"
    elif not shared:
        fast_error = "FastH3 需要現有 H3 的文字編碼器、影片 VAE 與聲音 VAE，請在 GPU 主機補齊。"
    elif not inventory.get("fasth3_blackwell"):
        fast_error = "FastH3 NVFP4 需要可確認的 NVIDIA Blackwell GPU；請使用 RTX 50 系列或其他相容 Blackwell 主機。"
    elif not inventory.get("fasth3_core_supported"):
        fast_error = "FastH3 完整 PDD 模型需要 ComfyUI 0.42.0 以上與對應依賴；請主機更新引擎後重啟。"
    elif not inventory.get("fasth3_nodes_ready"):
        fast_error = "FastH3 所需的 H3 條件、首尾引導或 Sigma Shift 節點尚未就緒，請更新 GPU 主機引擎後重啟。"
    dmad_error = None
    if not inventory.get(VIDEO_MODEL_DMAD):
        dmad_error = "DMAD H3 8 步權重尚未安裝，請在 GPU 主機執行 setup_dmad_h3.bat。"
    elif not all(inventory.get(name) for name in ("fl2va", "text_encoder", "audio_vae", "video_vae_fp16")):
        dmad_error = "DMAD H3 需要 H3 FL2VA 底模、文字編碼器、FP16 影片 VAE 和聲音 VAE，請在 GPU 主機補齊。"
    elif not inventory.get("dmad_h3_nodes_ready"):
        dmad_error = "DMAD H3 所需的 H3 條件、Sigma Shift 與 LCM 採樣節點尚未就緒。"
    pika_ready = {mode: shared and bool(inventory.get("ref2va" if mode in REFERENCE_VIDEO_MODES else "fl2va"))
                 and bool(inventory.get("pika_ref2va" if mode in REFERENCE_VIDEO_MODES else "pika_fl2va"))
                 and bool(inventory.get("pika_nodes_ready")) for mode in VIDEO_MODES}
    patch_ready = {mode: mode in REFERENCE_VIDEO_MODES and shared and bool(inventory.get("fl2va"))
                  and bool(inventory.get("ref_patch_nodes_ready")) for mode in VIDEO_MODES}
    freevideo_error = None
    if not inventory.get("freevideo_nodes_ready"):
        freevideo_error = "FreeVideo 所需的生成與素材節點尚未就緒，請在 GPU 主機執行 setup_freevideo.bat 並重啟引擎。"
    elif not inventory.get("freevideo_runtime_ready"):
        freevideo_error = inventory.get("freevideo_runtime_error") or "FreeVideo 的獨立執行環境或模型尚未準備完成，請在 GPU 主機執行 setup_freevideo.bat。"
    return [
        {"id": VIDEO_MODEL_H3, "label": "MiniMax H3 原版", "ready": any(h3_mode_ready.values()),
         "modes": list(VIDEO_MODES), "mode_ready": h3_mode_ready,
         "error": None if any(h3_mode_ready.values()) else "原版 H3 模型或共用元件尚未齊全。",
         "fixed_steps": None, "custom_loras_supported": True, "memory_optimization_supported": True},
        {"id": VIDEO_MODEL_FAST, "label": "FastH3-Omni NVFP4", "ready": fast_error is None,
         "modes": list(VIDEO_MODES), "mode_ready": {mode: fast_error is None for mode in VIDEO_MODES},
         "error": fast_error, "fixed_steps": FASTH3_STEPS, "custom_loras_supported": False,
         "memory_optimization_supported": False, "license_url": FASTH3_LICENSE_URL},
        {"id": VIDEO_MODEL_PIKA, "label": "Pika H3 Flex · 6 步", "ready": any(pika_ready.values()),
         "modes": list(VIDEO_MODES), "mode_ready": pika_ready,
         "error": None if any(pika_ready.values()) else "Pika H3 Flex 需要對應 H3 底模、Pika LoRA 與 LCM／ManualSigmas 節點；請安裝影片擴充套件並重啟引擎。",
         "fixed_steps": PIKA_STEPS, "fixed_scheduler": "manual", "fixed_sampler": "lcm",
         "fixed_ref_image_size": "match", "manual_sigmas": list(PIKA_SIGMAS),
         "quality_modes_supported": False, "custom_loras_supported": False, "memory_optimization_supported": False,
         "license_url": FASTH3_LICENSE_URL},
        {"id": VIDEO_MODEL_REF_PATCH, "label": "H3 FL2VA + Ref Patch · 實驗", "ready": any(patch_ready.values()),
         "modes": list(REFERENCE_VIDEO_MODES), "mode_ready": patch_ready,
         "error": None if any(patch_ready.values()) else "Ref Patch 需要 H3 FL2VA 底模、Ref Patch 權重與對應節點；請安裝影片擴充套件並重啟引擎。",
         "fixed_steps": 20, "fixed_scheduler": "simple", "fixed_sampler": "res_multistep",
         "fixed_ref_image_size": "match", "quality_modes_supported": False,
         "custom_loras_supported": False, "memory_optimization_supported": False,
         "license_url": FASTH3_LICENSE_URL},
        {"id": VIDEO_MODEL_FREEVIDEO, "label": "FreeVideo／VDN-H3", "ready": freevideo_error is None,
         "modes": list(VIDEO_MODES), "mode_ready": {mode: freevideo_error is None for mode in VIDEO_MODES},
         "error": freevideo_error, "fixed_steps": None, "freevideo_quality_supported": True,
         "freevideo_preview_supported": freevideo_error is None and inventory.get("freevideo_preview_supported") is True,
         "freevideo_fast_supported": freevideo_error is None and inventory.get("freevideo_fast_supported") is True,
         "freevideo_quality_modes": [quality for quality in FREEVIDEO_QUALITY_RECIPES
                                     if quality != "fast" or inventory.get("freevideo_fast_supported") is True],
         "quality_modes_supported": False,
         "custom_loras_supported": False, "memory_optimization_supported": False,
         "video_vae_supported": False, "storyboard_image_guides_supported": False,
         "reference_warning": FREEVIDEO_REFERENCE_WARNING, "license_url": FASTH3_LICENSE_URL},
        {"id": VIDEO_MODEL_DMAD, "label": "DMAD H3 · 8 步", "ready": dmad_error is None,
         "modes": ["t2v"], "mode_ready": {mode: mode == "t2v" and dmad_error is None for mode in VIDEO_MODES},
         "error": dmad_error, "fixed_steps": DMAD_H3_STEPS, "fixed_scheduler": DMAD_H3_SCHEDULER,
         "fixed_sampler": DMAD_H3_SAMPLER, "fixed_ref_image_size": "match",
         "dmad_h3_long_duration_supported": dmad_error is None and inventory.get("dmad_h3_memory_node_ready") is True,
         "quality_modes_supported": False, "custom_loras_supported": False, "memory_optimization_supported": False,
         "video_vae_supported": False, "storyboard_image_guides_supported": False, "license_url": DMAD_H3_LICENSE_URL},
    ]
