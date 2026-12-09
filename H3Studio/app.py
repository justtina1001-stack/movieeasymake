from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import io
import json
import math
import mimetypes
import os
from fractions import Fraction
import re
import threading
import uuid
import webbrowser
import zipfile
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp
import av
import numpy as np
from aiohttp import web
from PIL import Image, ImageOps

from comfy_client import ComfyClient, ComfyExecutionError, ComfyJobMissingError
from engine_prompt_presence import EnginePromptPresenceGuard
from video_generation_errors import video_generation_error_fields
from domain import CompiledRequest, RequestError, build_workflow, compile_request, compute_dimensions, required_asset_ids, TURBO_LORA_CANDIDATES, IMAGE_ONLY_LORA_FILENAMES, validate_runtime_inventory, resolve_video_vae
from video_models import (DMAD_H3_UNSUPPORTED_MODE, FREEVIDEO_PREVIEW_UNAVAILABLE, FREEVIDEO_FAST_UNAVAILABLE,
                          VIDEO_MODEL_DMAD, VIDEO_MODEL_FREEVIDEO, VIDEO_MODEL_H3, VIDEO_MODEL_LORAS, video_model_profiles)
from freevideo_preview_output import freevideo_staged_output, freevideo_staged_path
from h3_media import prepare_media_payload, normalized_reference_video, reference_video_ids
from h3_prompt_translation import H3PromptTranslator, original_h3_payload, prepare_h3_payload
from shortfilm_batch import ShortFilmBatchManager, ShortFilmBatchError, generation_source
from custom_loras import active_loras
from lora_catalog import describe_loras, builtin_lora_items, recommended_lora_items
from engine_installer import EngineInstaller, InstallerError, installer_preflight, resolve_install_target
from model_updates import ModelUpdateError, ModelUpdateManager
from music3 import (
    Music3Error,
    Music3Installer,
    MusicJobManager,
    clean_name as clean_music_name,
    filename_stem as music_filename_stem,
)
from voice import (
    VoiceError,
    VoiceInstaller,
    VoiceJobManager,
    clean_name as clean_voice_name,
    filename_stem as voice_filename_stem,
)
from shared_gateway import GatewayError, SharedComfyGateway
from sound_effects import SoundEffectJobManager, register_sound_effect_routes
from effects import register_effect_routes
from queue_presentation import build_queue_view
from queue_cancel import QueueCancelError
from face_repair import repair_capabilities, repair_options
from qwen_image import register_image_routes
from scriptwriting import register_scriptwriting_routes
from script_video_renderer import ScriptVideoRenderer
from generation_review import GenerationReviewStore, GenerationReviewError, compiled_from_review, prompt_review_item, review_digest
from setup_scriptwriting import start_managed_server as start_scriptwriting_server
from video_editor import register_editor_routes
from editor_media_io import register_editor_media_io
from editor_project_files import register_editor_project_files
from editor_overlays import register_editor_overlays
from editor_captions import register_editor_captions
from editor_media_library import register_editor_media_library
from job_thumbnails import register_job_thumbnails
from shortfilm import (
    ShortFilmError,
    ShortFilmConflictError,
    ShortFilmStore,
    append_continuous_scene,
    changed_reference_aliases,
    compile_shot_payload,
    flatten_shots,
    new_project,
    project_job_records,
    project_warnings,
    validate_shot_references,
)
from settings import ConnectionSettings, SettingsError, SettingsStore
from studio_startup import _read_local_http, plan_startup, probe_studio
from studio_runtime_identity import current_studio_identity, studio_data_directory, studio_source_fingerprint


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
INSTALLATION_DATA_DIR = APP_DIR / "data"
DATA_DIR = studio_data_directory(APP_DIR)
ASSET_DIR = DATA_DIR / "assets"
JOB_DIR = DATA_DIR / "jobs"
OUTPUT_DIR = DATA_DIR / "outputs"
CONFIG_PATH = (APP_DIR if DATA_DIR == INSTALLATION_DATA_DIR else DATA_DIR) / "config.json"
SAFE_ID = re.compile(r"^[a-f0-9]{32}$")
MAX_JOB_NAME_LENGTH = 80
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
ALLOWED_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".webp", ".bmp",
    ".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".mp4", ".mov", ".webm", ".mkv", ".avi",
}
TRANSPARENCY_EXTENSIONS = {".png", ".webp", ".bmp"}
VIDEO_FPS = 24
RECOVERY_POLL_INTERVAL = 10.0
REPLACEMENT_MAX_INPUT_FRAMES = 15 * VIDEO_FPS
REPLACEMENT_MAX_CORE_FRAMES = 14 * VIDEO_FPS
REPLACEMENT_MIN_CORE_FRAMES = 5 * VIDEO_FPS
REPLACEMENT_OVERLAP_FRAMES = VIDEO_FPS // 2
MIN_RETIME_DURATION = 0.5
MAX_RETIME_DURATION = 60.0


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Freeze this at import: old handlers continue running even when source and
# static files on disk have been updated. Rehashing inside the endpoint would
# incorrectly claim that the old process had loaded the new implementation.
STUDIO_RUNTIME_VERSION = {
    **current_studio_identity(APP_DIR, DATA_DIR),
    "started_at": utc_now(),
    "pid": os.getpid(),
    "supervised_recovery": os.environ.get("H3_STUDIO_SUPERVISED_RECOVERY") == "1",
}


def verify_running_studio(port: int) -> None:
    """Reuse only a process loaded from this workspace's current source."""
    body = _read_local_http(port, "/api/studio/version", 1.5,
                            max_bytes=4097, accept="application/json")
    version = None
    if body is not None and len(body) <= 4096:
        try:
            version = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            pass
    if not isinstance(version, dict) or any(
            version.get(key) != STUDIO_RUNTIME_VERSION[key]
            for key in ("studio", "source_fingerprint", "workspace_fingerprint")):
        raise RuntimeError(
            f"Studio 仍在 http://127.0.0.1:{port} 執行，但尚未載入目前工作區的程式版本。"
            "請先儲存各工作區的專案並等待正在執行的工作完成，"
            "關閉原本的 Studio 啟動視窗，確認服務已停止後重新執行啟動檔。"
            "再次執行啟動檔只會嘗試重用原有服務，無法讓舊程式自動更新。")


def output_timestamp(value: datetime | None = None) -> str:
    moment = value or datetime.now().astimezone()
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.strftime("%Y-%m-%d_%H-%M-%S_%f")


def output_filename_stem(job_name: Any, value: datetime | None = None) -> str:
    stem = INVALID_FILENAME_CHARS.sub("_", clean_job_name(job_name)).rstrip(". ")
    if not stem:
        return output_timestamp(value)
    if stem.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"
    return stem


def clean_job_name(value: Any) -> str:
    name = " ".join(str(value or "").split())
    if len(name) > MAX_JOB_NAME_LENGTH:
        raise RequestError(f"任務名稱最多 {MAX_JOB_NAME_LENGTH} 個字。")
    return name


def normalize_retime_duration(value: Any) -> float | None:
    if value is None or value == "" or value is False:
        return None
    try:
        duration = float(value)
    except (TypeError, ValueError) as error:
        raise RequestError("節奏預覽秒數格式錯誤。") from error
    if not math.isfinite(duration) or not MIN_RETIME_DURATION <= duration <= MAX_RETIME_DURATION:
        raise RequestError(
            f"節奏預覽秒數請設定在 {MIN_RETIME_DURATION:g} 到 {MAX_RETIME_DURATION:g} 秒之間。"
        )
    return round(duration, 3)


def paginate_job_records(records: list[dict[str, Any]], page: int, page_size: int, query: str = "") -> dict[str, Any]:
    needle = query.strip().casefold()
    if needle:
        records = [
            job for job in records
            if needle in str(job.get("name") or "").casefold()
            or needle in str(job.get("id") or "").casefold()
            or needle in str(job.get("mode") or "").casefold()
        ]
    total = len(records)
    total_pages = max(1, math.ceil(total / page_size))
    page = min(max(1, page), total_pages)
    start = (page - 1) * page_size
    return {
        "items": records[start:start + page_size],
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
    }


def sort_job_records(records: Any) -> list[dict[str, Any]]:
    return sorted(
        records,
        key=lambda job: (bool(job.get("favorite")), str(job.get("created_at") or "")),
        reverse=True,
    )


def history_execution_timing(history: dict[str, Any]) -> dict[str, Any]:
    status = history.get("status") if isinstance(history, dict) else None
    messages = status.get("messages") if isinstance(status, dict) else None
    if not isinstance(messages, list):
        return {}
    started_ms: float | None = None
    finished_ms: float | None = None
    for message in messages:
        if not isinstance(message, list) or len(message) < 2 or not isinstance(message[1], dict):
            continue
        event, data = message[0], message[1]
        timestamp = data.get("timestamp")
        if type(timestamp) not in (int, float) or not math.isfinite(timestamp):
            continue
        if event == "execution_start":
            started_ms = float(timestamp)
        elif event in {"execution_success", "execution_error", "execution_interrupted"}:
            finished_ms = float(timestamp)
    if started_ms is None or finished_ms is None or finished_ms < started_ms:
        return {}
    try:
        return {
            "generation_started_at": datetime.fromtimestamp(started_ms / 1000, timezone.utc).isoformat(),
            "finished_at": datetime.fromtimestamp(finished_ms / 1000, timezone.utc).isoformat(),
            "execution_seconds": round((finished_ms - started_ms) / 1000, 3),
            "execution_timing_source": "engine",
        }
    except (OverflowError, OSError, ValueError):
        return {}


def probe_video(path: Path) -> dict[str, Any]:
    """Read stable source metadata without changing the uploaded video."""
    try:
        with av.open(str(path)) as container:
            if not container.streams.video:
                raise RequestError("選擇的檔案沒有影片軌。")
            stream = container.streams.video[0]
            rate = float(stream.average_rate or stream.base_rate or VIDEO_FPS)
            duration = float(stream.duration * stream.time_base) if stream.duration else 0.0
            if duration <= 0 and container.duration:
                duration = float(container.duration / av.time_base)
            if duration <= 0:
                last_time = 0.0
                decoded = 0
                for frame in container.decode(video=0):
                    last_time = float(frame.time) if frame.time is not None else decoded / rate
                    decoded += 1
                duration = last_time + (1 / rate if decoded else 0)
            if duration <= 0:
                raise RequestError("無法讀取影片時長。")
            return {
                "width": int(stream.width),
                "height": int(stream.height),
                "fps": round(rate, 3),
                "duration": round(duration, 3),
                "duration_exact": duration,
                "target_frames": max(1, round(duration * VIDEO_FPS)),
                "has_audio": bool(container.streams.audio),
            }
    except RequestError:
        raise
    except (av.error.FFmpegError, OSError, ValueError) as error:
        raise RequestError(f"無法分析影片：{error}") from error


def analyze_video_cut_scores(path: Path, sample_frames: int = 6) -> list[tuple[int, float]]:
    """Return inexpensive frame-difference scores at 24 fps timeline positions."""
    scores: list[tuple[int, float]] = []
    try:
        with av.open(str(path)) as container:
            if not container.streams.video:
                return scores
            stream = container.streams.video[0]
            source_rate = float(stream.average_rate or stream.base_rate or VIDEO_FPS)
            previous: np.ndarray | None = None
            previous_sample = -sample_frames
            decoded = 0
            for frame in container.decode(video=0):
                seconds = float(frame.time) if frame.time is not None else decoded / source_rate
                decoded += 1
                target_frame = max(0, round(seconds * VIDEO_FPS))
                if target_frame - previous_sample < sample_frames:
                    continue
                gray = frame.reformat(width=64, height=36, format="gray").to_ndarray().astype(np.int16)
                if previous is not None:
                    scores.append((target_frame, float(np.abs(gray - previous).mean())))
                previous = gray
                previous_sample = target_frame
    except (av.error.FFmpegError, OSError, ValueError):
        return []
    return scores


def replacement_segment_plan(
    duration: float,
    cut_scores: list[tuple[int, float]] | None = None,
    smart: bool = True,
) -> list[dict[str, Any]]:
    """Plan 5-15 second Ref2VA inputs with half-second continuity overlaps."""
    total_frames = max(1, round(float(duration) * VIDEO_FPS))
    if total_frames <= REPLACEMENT_MAX_INPUT_FRAMES:
        return [{
            "index": 1,
            "core_start_frame": 0,
            "core_end_frame": total_frames,
            "input_start_frame": 0,
            "input_end_frame": total_frames,
            "core_start": 0.0,
            "core_end": round(total_frames / VIDEO_FPS, 3),
            "input_start": 0.0,
            "input_end": round(total_frames / VIDEO_FPS, 3),
            "input_duration": round(total_frames / VIDEO_FPS, 3),
            "cut_reason": "single",
        }]

    segment_count = max(2, math.ceil(total_frames / REPLACEMENT_MAX_CORE_FRAMES))
    scores = cut_scores or []
    boundaries = [0]
    reasons: list[str] = []
    for boundary_index in range(1, segment_count):
        previous = boundaries[-1]
        remaining = segment_count - boundary_index
        nominal = round(total_frames * boundary_index / segment_count)
        allowed_min = max(
            previous + REPLACEMENT_MIN_CORE_FRAMES,
            total_frames - remaining * REPLACEMENT_MAX_CORE_FRAMES,
        )
        allowed_max = min(
            previous + REPLACEMENT_MAX_CORE_FRAMES,
            total_frames - remaining * REPLACEMENT_MIN_CORE_FRAMES,
        )
        chosen = min(max(nominal, allowed_min), allowed_max)
        reason = "balanced"
        if smart and scores:
            window = [
                (frame, score) for frame, score in scores
                if allowed_min <= frame <= allowed_max and abs(frame - nominal) <= 36
            ]
            if window:
                values = np.asarray([score for _, score in window], dtype=np.float32)
                median = float(np.median(values))
                high_frame, high_score = max(window, key=lambda item: item[1])
                if high_score >= max(18.0, median * 3.5):
                    chosen, reason = high_frame, "scene_cut"
                else:
                    chosen, _ = min(window, key=lambda item: (item[1], abs(item[0] - nominal)))
                    reason = "low_motion"
        boundaries.append(int(chosen))
        reasons.append(reason)
    boundaries.append(total_frames)

    segments: list[dict[str, Any]] = []
    for index, (core_start, core_end) in enumerate(zip(boundaries, boundaries[1:]), start=1):
        input_start = max(0, core_start - REPLACEMENT_OVERLAP_FRAMES)
        input_end = min(total_frames, core_end + REPLACEMENT_OVERLAP_FRAMES)
        if input_end - input_start > REPLACEMENT_MAX_INPUT_FRAMES:
            overflow = input_end - input_start - REPLACEMENT_MAX_INPUT_FRAMES
            trim_left = min(core_start - input_start, math.ceil(overflow / 2))
            input_start += trim_left
            input_end -= overflow - trim_left
        segments.append({
            "index": index,
            "core_start_frame": core_start,
            "core_end_frame": core_end,
            "input_start_frame": input_start,
            "input_end_frame": input_end,
            "core_start": round(core_start / VIDEO_FPS, 3),
            "core_end": round(core_end / VIDEO_FPS, 3),
            "input_start": round(input_start / VIDEO_FPS, 3),
            "input_end": round(input_end / VIDEO_FPS, 3),
            "input_duration": round((input_end - input_start) / VIDEO_FPS, 3),
            "cut_reason": "start" if index == 1 else reasons[index - 2],
        })
    return segments


def request_asset_ids(value: Any, key: str = "") -> set[str]:
    found: set[str] = set()
    if key.endswith("_asset_id") and isinstance(value, str) and SAFE_ID.fullmatch(value):
        found.add(value)
    elif key.endswith("_asset_ids") and isinstance(value, list):
        found.update(item for item in value if isinstance(item, str) and SAFE_ID.fullmatch(item))
    elif isinstance(value, dict):
        for child_key, child in value.items():
            found.update(request_asset_ids(child, str(child_key)))
    elif isinstance(value, list):
        for child in value:
            found.update(request_asset_ids(child, key))
    return found


def replacement_source_asset_id(payload: dict[str, Any]) -> str:
    references = payload.get("references") or []
    if len(references) != 1:
        raise RequestError("角色替換模式需要一支原始表演影片。")
    reference = references[0]
    asset_id = str(reference.get("video_asset_id") or "").strip()
    if not asset_id:
        values = reference.get("video_asset_ids") or []
        asset_id = str(values[0] if values else "").strip()
    if not SAFE_ID.fullmatch(asset_id):
        raise RequestError("角色替換模式需要一支原始表演影片。")
    return asset_id


def flatten_transparent_image(path: Path) -> bool:
    if path.suffix.lower() not in TRANSPARENCY_EXTENSIONS:
        return False
    with Image.open(path) as opened:
        source = ImageOps.exif_transpose(opened).convert("RGBA")
    if source.getchannel("A").getextrema()[0] == 255:
        return False
    background = Image.new("RGBA", source.size, (0, 255, 0, 255))
    background.alpha_composite(source)
    flattened = background.convert("RGB")
    image_format = {".png": "PNG", ".webp": "WEBP", ".bmp": "BMP"}[path.suffix.lower()]
    save_options = {"lossless": True, "quality": 100} if image_format == "WEBP" else {}
    flattened.save(path, format=image_format, **save_options)
    return True


def choose_symbol_canvas(source_width: int, source_height: int) -> dict[str, Any]:
    if source_width <= 0 or source_height <= 0:
        raise RequestError("圖片尺寸無效。")
    source_ratio = source_width / source_height
    candidates: list[dict[str, Any]] = []
    for aspect_ratio in ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9"):
        for megapixels in (0.4, 0.7, 0.9, 0.98):
            width, height = compute_dimensions(aspect_ratio, megapixels)
            scale = min(1.0, width / source_width, height / source_height)
            contains_original = width >= source_width and height >= source_height
            aspect_error = abs(math.log((width / height) / source_ratio))
            padding_ratio = 1 - min(1.0, (source_width * source_height) / (width * height))
            if contains_original:
                score = (0, aspect_error, padding_ratio, width * height)
            else:
                score = (1, -scale, aspect_error, -(width * height))
            candidates.append({
                "aspect_ratio": aspect_ratio,
                "megapixels": megapixels,
                "width": width,
                "height": height,
                "scale": scale,
                "contains_original": contains_original,
                "score": score,
            })
    return min(candidates, key=lambda candidate: candidate["score"])


def prepare_symbol_canvas(path: Path, assets: "AssetStore") -> dict[str, Any]:
    with Image.open(path) as opened:
        source = ImageOps.exif_transpose(opened).convert("RGBA")
    transparency_filled = source.getchannel("A").getextrema()[0] < 255
    if transparency_filled:
        background = Image.new("RGBA", source.size, (0, 255, 0, 255))
        background.alpha_composite(source)
        source = background
    source_width, source_height = source.size
    choice = choose_symbol_canvas(source_width, source_height)
    scale = choice["scale"]
    if scale < 1:
        content_width = max(1, round(source_width * scale))
        content_height = max(1, round(source_height * scale))
        content = source.resize((content_width, content_height), Image.Resampling.LANCZOS)
    else:
        content = source
        content_width, content_height = source_width, source_height

    pixels = np.asarray(content)
    border = np.concatenate((pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]), axis=0)
    if float(np.median(border[:, 3])) < 16:
        fill = (0, 0, 0, 0)
    else:
        color = np.median(border[:, :3], axis=0).astype(np.uint8)
        fill = (int(color[0]), int(color[1]), int(color[2]), 255)
    canvas = Image.new("RGBA", (choice["width"], choice["height"]), fill)
    left = (choice["width"] - content_width) // 2
    top = (choice["height"] - content_height) // 2
    canvas.alpha_composite(content, (left, top))
    metadata = assets.save_image(canvas, f"{path.stem}_symbol_canvas.png", "symbol-loop-canvas")
    metadata["url"] = f"/api/assets/{metadata['id']}"
    return {
        "prepared_asset": metadata,
        "source_width": source_width,
        "source_height": source_height,
        "content_width": content_width,
        "content_height": content_height,
        "canvas_width": choice["width"],
        "canvas_height": choice["height"],
        "aspect_ratio": choice["aspect_ratio"],
        "megapixels": choice["megapixels"],
        "scale": round(scale, 6),
        "pixel_size_preserved": scale == 1.0,
        "padding": {
            "left": left,
            "top": top,
            "right": choice["width"] - content_width - left,
            "bottom": choice["height"] - content_height - top,
        },
        "fill_rgba": fill,
        "transparency_filled": transparency_filled,
    }


def prepare_keyframe_canvas(
    path: Path,
    assets: "AssetStore",
    width: int,
    height: int,
    fit_mode: str = "contain",
) -> dict[str, Any]:
    if fit_mode not in {"contain", "cover", "stretch"}:
        raise RequestError("不支援的首尾圖片適配方式。")
    with Image.open(path) as opened:
        source = ImageOps.exif_transpose(opened).convert("RGBA")
    transparency_filled = source.getchannel("A").getextrema()[0] < 255
    if transparency_filled:
        background = Image.new("RGBA", source.size, (0, 255, 0, 255))
        background.alpha_composite(source)
        source = background
    source_width, source_height = source.size

    if fit_mode == "stretch":
        canvas = source.resize((width, height), Image.Resampling.LANCZOS)
        content_width, content_height = width, height
        padding = {"left": 0, "top": 0, "right": 0, "bottom": 0}
    elif fit_mode == "cover":
        canvas = ImageOps.fit(source, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        scale = max(width / source_width, height / source_height)
        content_width = round(source_width * scale)
        content_height = round(source_height * scale)
        padding = {"left": 0, "top": 0, "right": 0, "bottom": 0}
    else:
        content = ImageOps.contain(source, (width, height), method=Image.Resampling.LANCZOS)
        content_width, content_height = content.size
        pixels = np.asarray(source)
        border = np.concatenate((pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]), axis=0)
        opaque_border = border[border[:, 3] >= 16]
        if not len(opaque_border):
            opaque_border = pixels.reshape(-1, 4)[pixels.reshape(-1, 4)[:, 3] >= 16]
        if len(opaque_border):
            color = np.median(opaque_border[:, :3], axis=0).astype(np.uint8)
            fill = (int(color[0]), int(color[1]), int(color[2]), 255)
        else:
            fill = (0, 0, 0, 255)
        canvas = Image.new("RGBA", (width, height), fill)
        left = (width - content_width) // 2
        top = (height - content_height) // 2
        canvas.alpha_composite(content, (left, top))
        padding = {
            "left": left,
            "top": top,
            "right": width - content_width - left,
            "bottom": height - content_height - top,
        }

    metadata = assets.save_image(canvas, f"{path.stem}_{fit_mode}_{width}x{height}.png", "keyframe-canvas")
    metadata.update({
        "url": f"/api/assets/{metadata['id']}",
        "source_width": source_width,
        "source_height": source_height,
        "width": width,
        "height": height,
        "fit_mode": fit_mode,
        "transparency_filled": transparency_filled,
        "background_mode": "chroma_green",
    })
    return {
        "prepared_asset": metadata,
        "source_width": source_width,
        "source_height": source_height,
        "width": width,
        "height": height,
        "fit_mode": fit_mode,
        "transparency_filled": transparency_filled,
        "background_mode": "chroma_green",
        "content_width": content_width,
        "content_height": content_height,
        "padding": padding,
    }


def _encode_video_frame(output: Any, stream: Any, frame: Any, frame_index: int) -> None:
    frame = frame.reformat(width=stream.width, height=stream.height, format="yuv420p")
    frame.pts = frame_index
    frame.time_base = Fraction(1, 24)
    for packet in stream.encode(frame):
        output.mux(packet)


def _append_video(output: Any, stream: Any, path: Path, skip_frames: int = 0, start_frame: int = 0) -> int:
    written = 0
    produced = 0
    with av.open(str(path)) as source:
        video_stream = source.streams.video[0]
        source_rate = float(video_stream.average_rate or 24)
        previous = None
        previous_time = 0.0
        decoded = 0
        for frame in source.decode(video=0):
            frame_time = float(frame.time) if frame.time is not None else decoded / source_rate
            decoded += 1
            if previous is not None:
                while produced / 24 < frame_time:
                    if produced >= skip_frames:
                        _encode_video_frame(output, stream, previous, start_frame + written)
                        written += 1
                    produced += 1
            previous = frame
            previous_time = frame_time
        if previous is None:
            raise RuntimeError(f"影片沒有可解碼的畫面：{path.name}")
        duration = float(video_stream.duration * video_stream.time_base) if video_stream.duration else previous_time + 1 / source_rate
        while produced / 24 < duration:
            if produced >= skip_frames:
                _encode_video_frame(output, stream, previous, start_frame + written)
                written += 1
            produced += 1
    return written


def _append_video_range(
    output: Any,
    stream: Any,
    path: Path,
    range_start_frame: int,
    range_end_frame: int,
    start_frame: int = 0,
    pad_last_frame: bool = False,
) -> int:
    """Append an exact 24 fps timeline range, resampling the source when needed."""
    range_start_frame = max(0, int(range_start_frame))
    range_end_frame = max(range_start_frame, int(range_end_frame))
    written = 0
    produced = 0
    with av.open(str(path)) as source:
        if not source.streams.video:
            raise RuntimeError(f"影片沒有可解碼的畫面：{path.name}")
        video_stream = source.streams.video[0]
        source_rate = float(video_stream.average_rate or video_stream.base_rate or VIDEO_FPS)
        previous = None
        previous_time = 0.0
        timeline_origin = None
        decoded = 0

        def emit(frame: Any) -> None:
            nonlocal written
            if range_start_frame <= produced < range_end_frame:
                _encode_video_frame(output, stream, frame, start_frame + written)
                written += 1

        for frame in source.decode(video=0):
            raw_time = float(frame.time) if frame.time is not None else decoded / source_rate
            if timeline_origin is None:
                timeline_origin = raw_time
            frame_time = max(0.0, raw_time - timeline_origin)
            decoded += 1
            if previous is not None:
                while produced / VIDEO_FPS < frame_time and produced < range_end_frame:
                    emit(previous)
                    produced += 1
            previous = frame
            previous_time = frame_time
            if produced >= range_end_frame:
                break
        if previous is None:
            raise RuntimeError(f"影片沒有可解碼的畫面：{path.name}")
        duration = float(video_stream.duration * video_stream.time_base) if video_stream.duration else previous_time + 1 / source_rate
        while produced < range_end_frame and (pad_last_frame or produced / VIDEO_FPS < duration):
            emit(previous)
            produced += 1
    return written


def normalize_h3_reference_video(source_path: Path, output_path: Path, frames: int) -> None:
    """Resample by source timestamps and pad the final pose to H3's frame grid."""
    info = probe_video(source_path)
    with av.open(str(output_path), mode="w") as output:
        video = output.add_stream("libx264", rate=VIDEO_FPS)
        video.width = max(2, int(info["width"]) // 2 * 2)
        video.height = max(2, int(info["height"]) // 2 * 2)
        video.pix_fmt = "yuv420p"
        video.options = {"crf": "18", "preset": "fast"}
        # PCM avoids AAC decoder padding becoming extra reference-audio tokens.
        audio = output.add_stream("pcm_s16le", rate=48000) if info["has_audio"] else None
        if audio is not None:
            audio.layout = "stereo"
        written = _append_video_range(output, video, source_path, 0, frames, pad_last_frame=True)
        for packet in video.encode():
            output.mux(packet)
        if audio is not None:
            samples = written * 2000
            _write_audio_values(output, audio, _audio_arrays(source_path, 0, samples), samples)
            for packet in audio.encode():
                output.mux(packet)


def _audio_arrays(path: Path, skip_samples: int, target_samples: int):
    remaining = target_samples
    skipped = 0
    with av.open(str(path)) as source:
        if not source.streams.audio:
            return
        audio_stream = source.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
        for frame in source.decode(audio=0):
            for converted in resampler.resample(frame):
                values = converted.to_ndarray()
                if skipped < skip_samples:
                    remove = min(skip_samples - skipped, values.shape[1])
                    values = values[:, remove:]
                    skipped += remove
                if remaining <= 0:
                    return
                if not values.shape[1]:
                    continue
                values = values[:, :remaining]
                remaining -= values.shape[1]
                yield values
        for converted in resampler.resample(None):
            values = converted.to_ndarray()
            if skipped < skip_samples:
                remove = min(skip_samples - skipped, values.shape[1])
                values = values[:, remove:]
                skipped += remove
            if values.shape[1] and remaining > 0:
                values = values[:, :remaining]
                remaining -= values.shape[1]
                yield values


def _path_has_audio(path: Path) -> bool:
    try:
        with av.open(str(path)) as source:
            return bool(source.streams.audio)
    except (av.error.FFmpegError, OSError, ValueError):
        return False


def _atempo_factors(speed: float) -> list[float]:
    """Split a tempo ratio into high-quality FFmpeg atempo stages."""
    factors: list[float] = []
    remaining = float(speed)
    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5
    if not math.isclose(remaining, 1.0, rel_tol=1e-6, abs_tol=1e-6) or not factors:
        factors.append(remaining)
    return factors


def _retimed_audio_arrays(path: Path, speed: float):
    """Yield pitch-preserving, stereo 48 kHz audio after tempo adjustment."""
    with av.open(str(path)) as source:
        if not source.streams.audio:
            return
        input_stream = source.streams.audio[0]
        graph = av.filter.Graph()
        source_node = graph.add_abuffer(template=input_stream)
        current = source_node
        for factor in _atempo_factors(speed):
            tempo = graph.add("atempo", f"{factor:.8f}")
            current.link_to(tempo)
            current = tempo
        sink = graph.add("abuffersink")
        current.link_to(sink)
        graph.configure()
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=48000)

        def drain():
            while True:
                try:
                    filtered = sink.pull()
                except (BlockingIOError, EOFError):
                    return
                for converted in resampler.resample(filtered):
                    values = converted.to_ndarray()
                    if values.shape[1]:
                        yield values

        for frame in source.decode(audio=0):
            source_node.push(frame)
            yield from drain()
        source_node.push(None)
        yield from drain()
        for converted in resampler.resample(None):
            values = converted.to_ndarray()
            if values.shape[1]:
                yield values


def retime_video(source_path: Path, output_path: Path, target_duration: float) -> float:
    """Retime a complete clip to an exact 24 fps preview duration without altering the source."""
    target_duration = normalize_retime_duration(target_duration)
    if target_duration is None:
        raise RequestError("尚未設定節奏預覽秒數。")
    info = probe_video(source_path)
    source_duration = float(info["duration"])
    target_frames = max(1, round(target_duration * VIDEO_FPS))
    actual_duration = target_frames / VIDEO_FPS
    speed = source_duration / actual_duration
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with av.open(str(output_path), mode="w") as output:
        video = output.add_stream("libx264", rate=VIDEO_FPS)
        video.width = int(info["width"])
        video.height = int(info["height"])
        video.pix_fmt = "yuv420p"
        video.options = {"crf": "20", "preset": "fast"}
        audio = None
        if info["has_audio"]:
            audio = output.add_stream("aac", rate=48000)
            audio.layout = "stereo"
            audio.bit_rate = 192000

        source_last_time = max(0.0, source_duration - 1 / max(float(info["fps"]), 1.0))
        desired_times = [
            (index / (target_frames - 1) * source_last_time) if target_frames > 1 else 0.0
            for index in range(target_frames)
        ]
        target_index = 0
        previous = None
        previous_time = 0.0
        decoded = 0
        with av.open(str(source_path)) as source:
            input_stream = source.streams.video[0]
            source_rate = float(input_stream.average_rate or input_stream.base_rate or VIDEO_FPS)
            for frame in source.decode(video=0):
                frame_time = float(frame.time) if frame.time is not None else decoded / source_rate
                decoded += 1
                while target_index < target_frames and desired_times[target_index] <= frame_time:
                    selected = frame
                    if previous is not None and abs(desired_times[target_index] - previous_time) <= abs(frame_time - desired_times[target_index]):
                        selected = previous
                    _encode_video_frame(output, video, selected, target_index)
                    target_index += 1
                previous = frame
                previous_time = frame_time
            if previous is None:
                raise RequestError("影片沒有可調整節奏的畫面。")
            while target_index < target_frames:
                _encode_video_frame(output, video, previous, target_index)
                target_index += 1
        for packet in video.encode():
            output.mux(packet)

        if audio is not None:
            target_samples = round(actual_duration * 48000)
            _write_audio_values(
                output,
                audio,
                _retimed_audio_arrays(source_path, speed),
                target_samples,
            )
            for packet in audio.encode():
                output.mux(packet)
    return round(actual_duration, 3)


def _padded_audio_arrays(path: Path, skip_samples: int, target_samples: int):
    written = 0
    for values in _audio_arrays(path, skip_samples, target_samples):
        values = values[:, :target_samples - written]
        if values.shape[1]:
            written += values.shape[1]
            yield values
        if written >= target_samples:
            return
    while written < target_samples:
        size = min(4096, target_samples - written)
        written += size
        yield np.zeros((2, size), dtype=np.float32)


def _write_audio_values(output: Any, audio: Any, chunks: Any, target_samples: int) -> None:
    cursor = 0
    written = 0

    def write(values: np.ndarray) -> None:
        nonlocal cursor, written
        frame = av.AudioFrame.from_ndarray(values.astype(np.float32, copy=False), format="fltp", layout="stereo")
        frame.sample_rate = 48000
        frame.pts = cursor
        frame.time_base = Fraction(1, 48000)
        cursor += frame.samples
        written += frame.samples
        for packet in audio.encode(frame):
            output.mux(packet)

    for values in chunks:
        if written >= target_samples:
            break
        values = values[:, :target_samples - written]
        if values.shape[1]:
            write(values)
    while written < target_samples:
        size = min(4096, target_samples - written)
        write(np.zeros((2, size), dtype=np.float32))


def extract_replacement_segment(
    source_path: Path,
    output_path: Path,
    start_frame: int,
    end_frame: int,
    include_audio: bool,
) -> float:
    """Create an exact 24 fps reference segment for one H3 replacement child job."""
    info = probe_video(source_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(output_path), mode="w") as output:
        video = output.add_stream("libx264", rate=VIDEO_FPS)
        video.width = info["width"]
        video.height = info["height"]
        video.pix_fmt = "yuv420p"
        video.options = {"crf": "18", "preset": "fast"}
        audio = None
        if include_audio and info["has_audio"]:
            audio = output.add_stream("aac", rate=48000)
            audio.layout = "stereo"
            audio.bit_rate = 192000
        written = _append_video_range(output, video, source_path, start_frame, end_frame)
        for packet in video.encode():
            output.mux(packet)
        if audio is not None:
            skip_samples = start_frame * 2000
            target_samples = written * 2000
            _write_audio_values(
                output,
                audio,
                _audio_arrays(source_path, skip_samples, target_samples),
                target_samples,
            )
            for packet in audio.encode():
                output.mux(packet)
    return written / VIDEO_FPS


def merge_replacement_segments(
    source_path: Path,
    segment_paths: list[Path],
    segments: list[dict[str, Any]],
    output_path: Path,
    width: int,
    height: int,
    audio_mode: str,
) -> float:
    """Trim overlap/padding, concatenate children, and restore the requested soundtrack."""
    if len(segment_paths) != len(segments) or not segments:
        raise RuntimeError("角色替換片段不完整，無法合併。")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(output_path), mode="w") as output:
        video = output.add_stream("libx264", rate=VIDEO_FPS)
        video.width = width
        video.height = height
        video.pix_fmt = "yuv420p"
        video.options = {"crf": "20", "preset": "fast"}
        has_original_audio = audio_mode == "original" and _path_has_audio(source_path)
        has_generated_audio = audio_mode == "generated" and any(_path_has_audio(path) for path in segment_paths)
        audio = None
        if has_original_audio or has_generated_audio:
            audio = output.add_stream("aac", rate=48000)
            audio.layout = "stereo"
            audio.bit_rate = 192000

        total_frames = 0
        for path, segment in zip(segment_paths, segments):
            trim_start = int(segment["core_start_frame"]) - int(segment["input_start_frame"])
            core_frames = int(segment["core_end_frame"]) - int(segment["core_start_frame"])
            total_frames += _append_video_range(
                output,
                video,
                path,
                trim_start,
                trim_start + core_frames,
                total_frames,
            )
        for packet in video.encode():
            output.mux(packet)

        if audio is not None and has_original_audio:
            target_samples = total_frames * 2000
            _write_audio_values(output, audio, _audio_arrays(source_path, 0, target_samples), target_samples)
        elif audio is not None and has_generated_audio:
            def generated_chunks():
                for path, segment in zip(segment_paths, segments):
                    trim_start = int(segment["core_start_frame"]) - int(segment["input_start_frame"])
                    core_frames = int(segment["core_end_frame"]) - int(segment["core_start_frame"])
                    yield from _padded_audio_arrays(path, trim_start * 2000, core_frames * 2000)

            _write_audio_values(output, audio, generated_chunks(), total_frames * 2000)
        if audio is not None:
            for packet in audio.encode():
                output.mux(packet)
    return total_frames / VIDEO_FPS


def merge_continuation(source_path: Path, continuation_path: Path, output_path: Path, width: int, height: int, audio_mode: str) -> float:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(output_path), mode="w") as output:
        video = output.add_stream("libx264", rate=24)
        video.width = width
        video.height = height
        video.pix_fmt = "yuv420p"
        video.options = {"crf": "20", "preset": "fast"}
        audio = None
        if audio_mode != "mute":
            audio = output.add_stream("aac", rate=48000)
            audio.layout = "stereo"
            audio.bit_rate = 192000
        source_frames = _append_video(output, video, source_path)
        continuation_frames = _append_video(output, video, continuation_path, skip_frames=1, start_frame=source_frames)
        for packet in video.encode():
            output.mux(packet)

        if audio is not None:
            cursor = 0

            def write(values: np.ndarray) -> None:
                nonlocal cursor
                frame = av.AudioFrame.from_ndarray(values.astype(np.float32, copy=False), format="fltp", layout="stereo")
                frame.sample_rate = 48000
                frame.pts = cursor
                frame.time_base = Fraction(1, 48000)
                cursor += frame.samples
                for packet in audio.encode(frame):
                    output.mux(packet)

            segments = [
                (source_path, 0, source_frames * 2000, audio_mode == "both"),
                (continuation_path, 2000, continuation_frames * 2000, True),
            ]
            for path, skip, samples, keep in segments:
                written = 0
                if keep:
                    for values in _audio_arrays(path, skip, samples):
                        write(values)
                        written += values.shape[1]
                while written < samples:
                    size = min(4096, samples - written)
                    write(np.zeros((2, size), dtype=np.float32))
                    written += size
            for packet in audio.encode():
                output.mux(packet)
    return (source_frames + continuation_frames) / 24


class AssetStore:
    def __init__(self, directory: Path):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.media_lock = threading.RLock()

    def path_for(self, asset_id: str) -> Path:
        if not SAFE_ID.fullmatch(asset_id):
            raise RequestError("素材識別碼格式錯誤。")
        matches = [path for path in self.directory.glob(f"{asset_id}.*")
                   if path.stem == asset_id and path.suffix in ALLOWED_EXTENSIONS and path.is_file()]
        if not matches:
            raise RequestError(f"找不到素材：{asset_id}")
        return matches[0]

    def metadata(self, asset_id: str) -> dict[str, Any]:
        metadata_path = self.directory / f"{asset_id}.json"
        if not metadata_path.exists():
            path = self.path_for(asset_id)
            return {"id": asset_id, "name": path.name, "kind": "unknown", "size": path.stat().st_size}
        return json.loads(metadata_path.read_text(encoding="utf-8"))

    def _write_metadata(self, asset_id: str, metadata: dict[str, Any]) -> None:
        metadata_path = self.directory / f"{asset_id}.json"
        temporary = self.directory / f"{asset_id}.{uuid.uuid4().hex}.json.tmp"
        try:
            temporary.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(metadata_path)
        finally:
            temporary.unlink(missing_ok=True)

    def update_metadata(self, asset_id: str, **changes: Any) -> dict[str, Any]:
        metadata = self.metadata(asset_id)
        metadata.update(changes)
        self._write_metadata(asset_id, metadata)
        return metadata

    def save_image(self, image: Any, name: str, kind: str) -> dict[str, Any]:
        asset_id = uuid.uuid4().hex
        path = self.directory / f"{asset_id}.png"
        image.save(path, format="PNG")
        metadata = {
            "id": asset_id,
            "name": name,
            "kind": kind,
            "extension": ".png",
            "size": path.stat().st_size,
            "created_at": utc_now(),
        }
        self._write_metadata(asset_id, metadata)
        return metadata

    def register_derived_video(
        self,
        asset_id: str,
        name: str,
        kind: str,
        extra: dict[str, Any] | None = None,
        *,
        extension: str = ".mp4",
    ) -> dict[str, Any]:
        path = self.directory / f"{asset_id}{extension}"
        if extension not in {".mp4", ".mov"} or not SAFE_ID.fullmatch(asset_id) or not path.exists():
            raise RequestError("衍生影片素材不存在。")
        metadata = {
            "id": asset_id,
            "name": Path(name).name,
            "kind": kind,
            "extension": extension,
            "size": path.stat().st_size,
            "created_at": utc_now(),
            **(extra or {}),
        }
        self._write_metadata(asset_id, metadata)
        return metadata

    async def save_upload(self, request: web.Request) -> dict[str, Any]:
        reader = await request.multipart()
        kind = "reference"
        original_name = ""
        asset_id = uuid.uuid4().hex
        temp_path = self.directory / f"{asset_id}.upload"
        received_file = False
        with temp_path.open("wb") as handle:
            async for part in reader:
                if part.name == "kind":
                    kind = (await part.text()).strip() or "reference"
                elif part.name == "file":
                    original_name = Path(part.filename or "asset").name
                    extension = Path(original_name).suffix.lower()
                    if extension not in ALLOWED_EXTENSIONS:
                        raise RequestError(f"不支援的素材格式：{extension or '無副檔名'}")
                    received_file = True
                    while chunk := await part.read_chunk(size=1024 * 1024):
                        handle.write(chunk)
        if not received_file:
            temp_path.unlink(missing_ok=True)
            raise RequestError("沒有收到素材檔案。")
        extension = Path(original_name).suffix.lower()
        final_path = self.directory / f"{asset_id}{extension}"
        temp_path.replace(final_path)
        transparency_filled = False if kind in {"qwen-image-reference", "effects-source"} else flatten_transparent_image(final_path)
        metadata = {
            "id": asset_id,
            "name": original_name,
            "kind": kind,
            "extension": extension,
            "size": final_path.stat().st_size,
            "created_at": utc_now(),
            "transparency_filled": transparency_filled,
        }
        self._write_metadata(asset_id, metadata)
        return metadata


def extract_continuation_frame(path: Path, assets: AssetStore) -> dict[str, Any]:
    with av.open(str(path)) as container:
        if not container.streams.video:
            raise RequestError("選擇的檔案沒有影片軌。")
        stream = container.streams.video[0]
        rate = float(stream.average_rate or 24)
        last_frame = None
        frame_count = 0
        last_time = 0.0
        for frame in container.decode(video=0):
            last_frame = frame
            frame_count += 1
            if frame.time is not None:
                last_time = float(frame.time)
        if last_frame is None:
            raise RequestError("影片沒有可擷取的畫面。")
        width, height = last_frame.width, last_frame.height
        duration = float(stream.duration * stream.time_base) if stream.duration else last_time + 1 / rate
        image = last_frame.to_image()
    metadata = assets.save_image(image, f"{path.stem}_last_frame.png", "continuation-frame")
    metadata.update({
        "url": f"/api/assets/{metadata['id']}",
        "width": width,
        "height": height,
        "fps": round(rate, 3),
        "duration": round(duration, 3),
        "frames": frame_count,
    })
    return metadata


def export_png_sequence(source_path: Path, archive_path: Path, name_prefix: str) -> dict[str, Any]:
    """Decode every video frame into a portable PNG sequence ZIP."""
    info = probe_video(source_path)
    safe_prefix = output_filename_stem(name_prefix) or "frame"
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    frame_count = 0
    with zipfile.ZipFile(archive_path, mode="w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        with av.open(str(source_path)) as source:
            if not source.streams.video:
                raise RequestError("影片沒有可匯出的畫面。")
            for frame_count, frame in enumerate(source.decode(video=0), start=1):
                buffer = io.BytesIO()
                frame.to_image().save(buffer, format="PNG", compress_level=3)
                archive.writestr(
                    f"{safe_prefix}/{safe_prefix}_{frame_count:06d}.png",
                    buffer.getvalue(),
                )
        if not frame_count:
            raise RequestError("影片沒有可匯出的畫面。")
        manifest = {
            "format": "PNG",
            "frame_count": frame_count,
            "fps": round(float(info["fps"]), 3),
            "width": int(info["width"]),
            "height": int(info["height"]),
            "duration": round(float(info["duration"]), 3),
            "filename_pattern": f"{safe_prefix}_%06d.png",
        }
        archive.writestr(
            f"{safe_prefix}/sequence.json",
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        )
    return {
        **manifest,
        "filename": archive_path.name,
        "size": archive_path.stat().st_size,
    }


class JobManager:
    def __init__(self, assets: AssetStore, comfy: ComfyClient):
        self.assets = assets
        self.comfy = comfy
        self.jobs: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self.cancel_events: dict[str, asyncio.Event] = {}
        self.gpu_lock = asyncio.Lock()
        JOB_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        self._load_jobs()

    def _load_jobs(self) -> None:
        for path in JOB_DIR.glob("*.json"):
            if path.name.endswith((".workflow.json", ".request.json", ".compiled.json")):
                continue
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if job.get("status") in {"queued", "preparing", "running"}:
                job["status"] = "interrupted"
                job["error"] = "工具上次關閉時工作尚未完成。"
                if job.get("require_prompt_review"):
                    job["approved_review_id"] = None
            job.setdefault("name", "")
            job.setdefault("video_model", VIDEO_MODEL_H3)
            job.setdefault("favorite", False)
            job.setdefault("hidden", False)
            if "workspace" not in job:
                job["workspace"] = "shortfilm" if job.get("shortfilm_project_id") else "quick"
                request_path = JOB_DIR / f"{job.get('id')}.request.json"
                if request_path.exists():
                    try:
                        old_request = json.loads(request_path.read_text(encoding="utf-8"))
                        if old_request.get("prompt_profile") == "shortfilm":
                            job["workspace"] = "shortfilm"
                    except (OSError, json.JSONDecodeError):
                        pass
            self.jobs[job["id"]] = job

    def _persist(self, job: dict[str, Any]) -> None:
        target = JOB_DIR / f"{job['id']}.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)

    def update(self, job_id: str, **changes: Any) -> None:
        job = self.jobs[job_id]
        job.update(changes)
        job["updated_at"] = utc_now()
        self._persist(job)

    def create(
        self,
        compiled: CompiledRequest,
        raw_request: dict[str, Any],
        *,
        hidden: bool = False,
        parent_job_id: str | None = None,
        segment_index: int | None = None,
        refinement_source: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        media = raw_request.get("media_preflight") or {}
        replacement_source = media.get("replacement_source_asset_id")
        if compiled.mode == "replace" and not replacement_source:
            replacement_source = replacement_source_asset_id(raw_request)
        job = {
            "id": job_id,
            "name": clean_job_name(raw_request.get("job_name")),
            "favorite": False,
            "hidden": hidden,
            "parent_job_id": parent_job_id,
            "segment_index": segment_index,
            "mode": compiled.mode,
            "video_model": compiled.video_model,
            "freevideo_quality": compiled.freevideo_quality,
            "face_repair": compiled.face_repair,
            "quality_mode": compiled.quality_mode,
            "memory_optimization": compiled.memory_optimization,
            "video_vae": compiled.video_vae,
            "status": "queued",
            "progress": 0,
            "current_node": None,
            "error": None,
            "error_code": None,
            "error_detail": None,
            "error_node": None,
            "prompt_id": None,
            "output": None,
            "preview_version": None,
            "preview_mime": None,
            "width": compiled.width,
            "height": compiled.height,
            "duration": compiled.actual_duration,
            "replacement_audio_mode": raw_request.get("replacement_audio_mode") or "original",
            "replacement_source_asset_id": replacement_source,
            "replacement_source_duration": (media.get("videos", {}).get(replacement_source) or {}).get("duration"),
            "preparation_warnings": list(dict.fromkeys([*compiled.warnings,
                                                        *(raw_request.get("h3_preparation_warnings") or [])])),
            "retime_target_duration": normalize_retime_duration(raw_request.get("retime_duration")),
            "export_frames": raw_request.get("export_frames") is True,
            "continuation_source_job": compiled.continuation_source_job,
            "continuation_merge": compiled.continuation_merge,
            "workspace": "shortfilm" if raw_request.get("prompt_profile") == "shortfilm" else "quick",
            "shortfilm_project_id": str(raw_request.get("shortfilm_project_id") or "") or None,
            "shortfilm_scene_id": str(raw_request.get("shortfilm_scene_id") or "") or None,
            "shortfilm_shot_id": str(raw_request.get("shortfilm_shot_id") or "") or None,
            "shortfilm_scene_title": str(raw_request.get("shortfilm_scene_title") or "") or None,
            "shortfilm_shot_title": str(raw_request.get("shortfilm_shot_title") or "") or None,
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        if refinement_source is not None:
            job.update(freevideo_stage="refinement", freevideo_source_preview_id=refinement_source["id"],
                       freevideo_engine_identity=refinement_source["freevideo_engine_identity"])
        elif compiled.freevideo_preview_first:
            job.update(freevideo_stage="preview", freevideo_engine_identity=self._freevideo_engine_identity())
        (JOB_DIR / f"{job_id}.request.json").write_text(json.dumps(raw_request, ensure_ascii=False, indent=2), encoding="utf-8")
        if job.get("freevideo_stage"):
            # The second pass and restart recovery use the same confirmed recipe,
            # even if the editor or the prompt compiler has changed since then.
            (JOB_DIR / f"{job_id}.compiled.json").write_text(
                json.dumps(asdict(compiled), ensure_ascii=False, indent=2), encoding="utf-8",
            )
        self._persist(job)
        self.jobs[job_id] = job
        self.cancel_events[job_id] = asyncio.Event()
        self.tasks[job_id] = asyncio.create_task(self._run(job_id, compiled))
        return job

    def _freevideo_engine_identity(self) -> str:
        location = str(self.comfy.comfy_dir) if self.comfy.mode == "local" else ""
        return review_digest([self.comfy.mode, self.comfy.base_url, location])

    def _latest_refinement(self, preview_id: str) -> dict[str, Any] | None:
        return max((record for record in self.jobs.values() if record.get("freevideo_source_preview_id") == preview_id),
                   key=lambda record: (record["created_at"], record["id"]), default=None)

    def _refinement_retryable(self, child: dict[str, Any]) -> bool:
        task = self.tasks.get(child["id"])
        return (not task or task.done()) and child.get("status") in {"failed", "cancelled", "interrupted"} and (
            not child.get("freevideo_submission_started") or child.get("freevideo_refinement_retryable") is True
        )

    def public_job(self, job: dict[str, Any]) -> dict[str, Any]:
        if job.get("freevideo_stage") != "preview":
            return job
        child = self._latest_refinement(job["id"])
        same_engine = job.get("freevideo_engine_identity") == self._freevideo_engine_identity()
        refine_error = None
        if not same_engine and job.get("status") == "completed":
            refine_error = "請切回產生這份預覽的 GPU 引擎，再接續精修。"
        elif child and child.get("status") in {"failed", "interrupted"} and not self._refinement_retryable(child):
            refine_error = "這次精修的引擎結果尚未確認，請查看該筆精修工作。"
        return {**job, "freevideo_refinement_job_id": child["id"] if child else None,
                "freevideo_refinement_status": child["status"] if child else None,
                "freevideo_refine_error": refine_error,
                "freevideo_can_refine": (job.get("status") == "completed" and bool(job.get("output"))
                    and bool(job.get("prompt_id")) and same_engine
                    and (child is None or self._refinement_retryable(child)))}

    def _load_compiled(self, job: dict[str, Any], request: dict[str, Any]) -> CompiledRequest:
        if job.get("freevideo_stage"):
            snapshot = json.loads((JOB_DIR / f"{job['id']}.compiled.json").read_text(encoding="utf-8"))
            return compiled_from_review(snapshot)
        return compile_request(request)

    def create_freevideo_refinement(self, source_id: str) -> dict[str, Any]:
        source = self.jobs.get(source_id)
        if (not SAFE_ID.fullmatch(source_id) or not source or source.get("hidden")
                or source.get("freevideo_stage") != "preview" or source.get("status") != "completed"
                or not source.get("output") or not source.get("prompt_id")):
            raise RequestError("請選擇已完成的 FreeVideo 預覽再接續精修。")
        child = self._latest_refinement(source_id)
        if child and not self._refinement_retryable(child):
            return child
        if source.get("freevideo_engine_identity") != self._freevideo_engine_identity():
            raise RequestError("請切回產生這份預覽的 GPU 引擎，再接續精修。")
        if self.comfy.mode == "local":
            self._validate_local_freevideo_preview_files(source)
        raw = json.loads((JOB_DIR / f"{source_id}.request.json").read_text(encoding="utf-8"))
        compiled = self._load_compiled(source, raw)
        raw["job_name"] = clean_job_name(source.get("name") or "FreeVideo")[:60] + " · 精修"
        return self.create(compiled, raw, refinement_source=source)

    def _validate_local_freevideo_preview_files(self, source: dict[str, Any]) -> None:
        descriptor = source.get("output")
        if not freevideo_staged_path(descriptor):
            raise RequestError("找不到這份預覽的引擎原檔，請重新生成預覽。")
        try:
            video = self.comfy.output_path(descriptor)
        except RuntimeError:
            # A manually started ComfyUI can use an output-directory override.
            # Only its FreeVideo node knows that directory; it verifies the
            # original MP4 and its saved tensors again before starting pass two.
            return
        artifacts = video.with_suffix(".artifacts")
        required = [video.parent / "comfy-request.json", video.with_suffix(".request.json"),
                    artifacts / "first-pass.pt", artifacts / "conditioning.pt"]
        requests = (("first-pass.engine.json", "video.json"), ("first-pass.json", "engine-request.json"))
        if (not all(path.is_file() for path in required)
                or not any(all((artifacts / name).is_file() for name in pair) for pair in requests)):
            raise RequestError("預覽的採樣資料已移除，請重新生成預覽後再精修。")

    def _freevideo_refinement_reused(self, output: dict[str, str]) -> bool | None:
        if self.comfy.mode != "local":
            return None
        try:
            path = self.comfy.output_path(output).with_suffix(".request.json")
            if path.stat().st_size > 2 * 1024**2:
                return None
            report = json.loads(path.read_text(encoding="utf-8"))
            reused = (report.get("upscaled_preview") or {}).get("first_pass_reused")
            return reused if type(reused) is bool else None
        except (OSError, RuntimeError, ValueError, AttributeError):
            return None

    def _refinement_workflow(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        source_id = job["freevideo_source_preview_id"]
        source = self.jobs.get(source_id)
        path = freevideo_staged_path(source.get("output")) if source else None
        if not path or source.get("status") != "completed" or not source.get("prompt_id"):
            raise RequestError("找不到這份預覽的引擎原檔，請重新生成預覽。")
        saved = json.loads((JOB_DIR / f"{source_id}.workflow.json").read_text(encoding="utf-8"))
        node = saved.get("2") or {}
        frozen = node.get("inputs") or {}
        if node.get("class_type") != "FreeVideoGenerate" or frozen.get("preview") is not True:
            raise RequestError("找不到這份預覽的原始設定，請重新生成預覽。")
        inputs = {key: value for key, value in frozen.items() if key != "media"}
        inputs.update(preview=False, refine_from=path)
        # FreeVideo restores the exported media and first-pass tensors from its
        # own preview package. Reopening graph loaders would depend on assets
        # that the user may already have moved or removed.
        return {"2": {"class_type": "FreeVideoGenerate", "inputs": inputs,
                      "_meta": {"title": "FreeVideo · 接續預覽精修"}}}, str(source["prompt_id"])

    @staticmethod
    def _find_job_output(job: dict[str, Any], history: dict[str, Any]) -> dict[str, str] | None:
        stage = job.get("freevideo_stage")
        if stage:
            return freevideo_staged_output(history, stage="refine" if stage == "refinement" else stage)
        return find_video_output(history)

    def create_replacement_batch(
        self,
        compiled: CompiledRequest,
        raw_request: dict[str, Any],
        source_info: dict[str, Any],
        segments: list[dict[str, Any]],
        *, require_prompt_review: bool = False,
    ) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        job = {
            "id": job_id,
            "name": clean_job_name(raw_request.get("job_name")),
            "favorite": False,
            "hidden": False,
            "mode": "replace",
            "video_model": compiled.video_model,
            "freevideo_quality": compiled.freevideo_quality,
            "quality_mode": compiled.quality_mode,
            "memory_optimization": compiled.memory_optimization,
            "video_vae": compiled.video_vae,
            "workspace": "quick",
            "batch_type": "replace_long",
            "status": "queued",
            "progress": 0,
            "current_node": "等待切割長影片",
            "error": None,
            "error_code": None,
            "error_detail": None,
            "error_node": None,
            "prompt_id": None,
            "output": None,
            "width": compiled.width,
            "height": compiled.height,
            "duration": source_info["duration"],
            "retime_target_duration": normalize_retime_duration(raw_request.get("retime_duration")),
            "export_frames": raw_request.get("export_frames") is True,
            "source_info": source_info,
            "segments": [{**segment, "status": "waiting", "child_job_id": None} for segment in segments],
            "active_child_id": None,
            "require_prompt_review": require_prompt_review,
            "pending_review": None, "review": None, "approved_review_id": None,
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        self.jobs[job_id] = job
        self.cancel_events[job_id] = asyncio.Event()
        self._persist(job)
        (JOB_DIR / f"{job_id}.request.json").write_text(json.dumps(raw_request, ensure_ascii=False, indent=2), encoding="utf-8")
        self.tasks[job_id] = asyncio.create_task(self._run_replacement_batch(job_id, raw_request))
        return job

    def local_output_path(self, job: dict[str, Any], field: str = "local_output") -> Path | None:
        value = str(job.get(field) or "").strip()
        if not value:
            return None
        output_root = OUTPUT_DIR.resolve()
        path = (output_root / value).resolve()
        if output_root not in path.parents or not path.exists():
            return None
        return path

    async def apply_retime(
        self,
        job_id: str,
        source_path: Path,
        output_stem: str,
        source_duration: float | None = None,
    ) -> dict[str, Any]:
        target = normalize_retime_duration(self.jobs[job_id].get("retime_target_duration"))
        if target is None:
            return {}
        self.update(job_id, status="preparing", progress=99, current_node=f"調整影片節奏至 {target:g} 秒")
        retimed_path = OUTPUT_DIR / f"{job_id}_retimed.mp4"
        temporary = OUTPUT_DIR / f"{job_id}_retimed.part.mp4"
        temporary.unlink(missing_ok=True)
        try:
            actual = await asyncio.to_thread(retime_video, source_path, temporary, target)
            temporary.replace(retimed_path)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        original_duration = source_duration
        if original_duration is None:
            original_duration = float((await asyncio.to_thread(probe_video, source_path))["duration"])
        target_label = f"{target:g}".replace(".", "_")
        return {
            "original_local_output": source_path.name,
            "original_duration": round(float(original_duration), 3),
            "local_output": retimed_path.name,
            "download_name": f"{output_stem}_節奏{target_label}秒.mp4",
            "duration": actual,
            "retimed": True,
        }

    async def apply_frame_export(self, job_id: str, source_path: Path, output_stem: str) -> dict[str, Any]:
        self.update(job_id, status="preparing", progress=99, current_node="匯出 PNG 連續圖")
        archive_path = OUTPUT_DIR / f"{job_id}_frames.zip"
        temporary = OUTPUT_DIR / f"{job_id}_frames.part.zip"
        temporary.unlink(missing_ok=True)
        try:
            metadata = await asyncio.to_thread(
                export_png_sequence,
                source_path,
                temporary,
                output_stem,
            )
            temporary.replace(archive_path)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        metadata["filename"] = archive_path.name
        return {"frame_sequence": metadata}

    async def cache_output(self, job_id: str, output: dict[str, str], suffix: str | None = None,
                           *, prompt_id: str | None = None) -> Path:
        if prompt_id is None:
            content, _ = await self.comfy.fetch_output(output)
        else:
            content, _ = await self.comfy.fetch_output(output, prompt_id=prompt_id)
        extension = suffix or Path(output["filename"]).suffix or ".mp4"
        path = OUTPUT_DIR / f"{job_id}{extension}"
        await asyncio.to_thread(path.write_bytes, content)
        self.update(job_id, local_output=path.name)
        return path

    async def complete_job(
        self,
        job_id: str,
        compiled: CompiledRequest,
        prompt_id: str,
        output: dict[str, str],
        history: dict[str, Any] | None = None,
    ) -> None:
        job = self.jobs[job_id]
        stage = job.get("freevideo_stage")
        if stage:
            if self._find_job_output(job, history) != output:
                raise RequestError("引擎未回傳與這筆工作一致的 FreeVideo 成品資料。")
            continuation_path = await self.cache_output(job_id, output, prompt_id=prompt_id)
        else:
            continuation_path = await self.cache_output(job_id, output)
        output_stem = str(job.get("output_stem") or output_filename_stem(job.get("name")))
        final_path = continuation_path
        final_duration: float | None = compiled.actual_duration
        updates: dict[str, Any] = {
            "status": "completed",
            "progress": 100,
            "progress_is_stale": False,
            "recovery_state": None,
            "current_node": None,
            "error": None,
            "error_code": None,
            "error_detail": None,
            "error_node": None,
            "prompt_id": prompt_id,
            "output": output,
            **(history_execution_timing(history or {}) or self.finish_timing(job_id)),
        }
        if stage == "preview":
            summary = history["outputs"]["2"]["freevideo_summary"][0]
            geometry = summary.get("preview_geometry")
            geometry = geometry if isinstance(geometry, dict) else {}
            width, height = geometry.get("width"), geometry.get("height")
            if type(width) is not int or type(height) is not int or min(width, height) < 1:
                measured = await asyncio.to_thread(probe_video, continuation_path)
                width, height = measured["width"], measured["height"]
            self.update(job_id, **updates, freevideo_preview_width=width, freevideo_preview_height=height)
            return
        if stage == "refinement":
            reused = self._freevideo_refinement_reused(output)
            if reused is not None:
                updates["freevideo_first_pass_reused"] = reused
        if compiled.mode == "replace" and not job.get("parent_job_id"):
            self.update(job_id, progress=99, current_node="整理角色替換影片與完成聲音")
            source_id = job.get("replacement_source_asset_id") or (compiled.reference_videos[0] if compiled.reference_videos else None)
            if not source_id:
                raise RequestError("找不到角色替換原始影片，無法整理完成聲音。")
            source_path = self.assets.path_for(source_id)
            source_duration = job.get("replacement_source_duration")
            if source_duration is None:
                source_duration = float((await asyncio.to_thread(probe_video, source_path))["duration"])
            generated_info = await asyncio.to_thread(probe_video, continuation_path)
            frames = max(1, min(round(float(source_duration) * VIDEO_FPS),
                                round(float(generated_info["duration"]) * VIDEO_FPS)))
            final_path = OUTPUT_DIR / f"{job_id}_replaced.mp4"
            segment = {"core_start_frame": 0, "core_end_frame": frames, "input_start_frame": 0}
            final_duration = await asyncio.to_thread(
                merge_replacement_segments, source_path, [continuation_path], [segment], final_path,
                compiled.width, compiled.height, str(job.get("replacement_audio_mode") or "original"),
            )
            updates.update(segment_output=output, local_output=final_path.name,
                           download_name=f"{output_stem}_角色替換.mp4", duration=final_duration)
        if compiled.mode == "extend" and compiled.continuation_merge:
            self.update(job_id, progress=99, current_node="串接上一段影片")
            try:
                source_path = await self.continuation_source_path(compiled)
                merged_name = f"{output_stem}_extended.mp4"
                merged_path = OUTPUT_DIR / f"{job_id}_extended.mp4"
                merged_duration = await asyncio.to_thread(
                    merge_continuation,
                    source_path,
                    continuation_path,
                    merged_path,
                    compiled.width,
                    compiled.height,
                    compiled.continuation_audio,
                )
                updates["segment_output"] = output
                updates["local_output"] = merged_path.name
                updates["download_name"] = merged_name
                updates["duration"] = merged_duration
                final_path = merged_path
                final_duration = merged_duration
            except Exception as merge_error:
                updates["merge_error"] = f"續集片段已完成，但自動串接失敗：{merge_error}"
        if job.get("retime_target_duration") is not None:
            try:
                updates.update(await self.apply_retime(job_id, final_path, output_stem, final_duration))
            except Exception as retime_error:
                updates["retime_error"] = f"原始影片已完成，但節奏版處理失敗：{retime_error}"
        if job.get("export_frames"):
            try:
                playback_path = OUTPUT_DIR / str(updates.get("local_output") or final_path.name)
                updates.update(await self.apply_frame_export(job_id, playback_path, output_stem))
            except Exception as frame_error:
                updates["frame_export_error"] = f"影片已完成，但連續圖匯出失敗：{frame_error}"
        self.update(job_id, **updates)

    def finish_timing(self, job_id: str) -> dict[str, Any]:
        finished = datetime.now(timezone.utc)
        job = self.jobs[job_id]
        updates: dict[str, Any] = {"finished_at": finished.isoformat(), "execution_seconds": None,
                                  "execution_timing_source": "unknown"}
        # A workflow can spend days waiting for an engine that no longer knows
        # its prompt. Wall time is diagnostic context, never engine execution.
        started_value = job.get("created_at") or job.get("generation_started_at")
        try:
            started = datetime.fromisoformat(str(started_value))
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            updates["wall_elapsed_seconds"] = round(max(0.0, (finished - started).total_seconds()), 3)
        except (ValueError, TypeError, OverflowError):
            pass
        seconds = job.get("execution_seconds")
        if type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0:
            if job.get("execution_timing_source") in {"engine", "observed"}:
                updates.update(execution_seconds=seconds, execution_timing_source=job["execution_timing_source"])
            elif job.get("unverified_execution_seconds") is None:
                updates["unverified_execution_seconds"] = seconds
        return updates

    async def backfill_completed_timings(self) -> None:
        candidates = [
            job for job in self.jobs.values()
            if job.get("status") == "completed" and job.get("prompt_id") and job.get("execution_timing_source") != "engine"
        ]
        semaphore = asyncio.Semaphore(8)

        async def backfill(job: dict[str, Any]) -> None:
            async with semaphore:
                history = await self.comfy.get_history(str(job["prompt_id"]))
            timing = history_execution_timing(history)
            if timing:
                self.update(str(job["id"]), **timing)

        await asyncio.gather(*(backfill(job) for job in candidates), return_exceptions=True)

    async def reconcile_job(self, job_id: str, wait: bool = False) -> bool:
        job = self.jobs.get(job_id)
        if (not job or not job.get("prompt_id") or job.get("status") in {"completed", "cancelled"}
                or job.get("error_code") == "engine_job_missing"):
            return False
        if job.get("freevideo_stage") and job.get("freevideo_engine_identity") != self._freevideo_engine_identity():
            return False
        prompt_id = str(job["prompt_id"])
        self.cancel_events.setdefault(job_id, asyncio.Event())
        presence = EnginePromptPresenceGuard(prompt_id)
        if wait:
            self.update(job_id, recovery_started_at=job.get("recovery_started_at") or utc_now(),
                        recovery_state="monitoring", progress_is_stale=True)
        while not self.cancel_events[job_id].is_set():
            snapshot_method = getattr(self.comfy, "get_history_snapshot", None)
            try:
                if callable(snapshot_method):
                    snapshot = await snapshot_method(prompt_id)
                else:
                    # Legacy adapters cannot prove that an empty result was a
                    # successful query. Preserve terminal history compatibility.
                    legacy = await self.comfy.get_history(prompt_id)
                    snapshot = {"available": bool(legacy), "history": legacy if isinstance(legacy, dict) else {}}
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
                snapshot = {"available": False, "history": {}}
            history = snapshot.get("history") if isinstance(snapshot, dict) else None
            history = history if isinstance(history, dict) else {}
            state = self.comfy.history_state(history)
            if state == "success":
                output = self._find_job_output(job, history)
                if not output:
                    self.update(job_id, status="failed", current_node=None, error="ComfyUI 已完成，但沒有回傳影片檔案。")
                    return False
                try:
                    raw_request = json.loads((JOB_DIR / f"{job_id}.request.json").read_text(encoding="utf-8"))
                    compiled = self._load_compiled(job, raw_request)
                    if job.get("face_repair"):
                        compiled = replace(compiled, face_repair=job["face_repair"],
                            width=job["width"], height=job["height"], length=job["face_repair"]["frames"],
                            actual_duration=job["duration"], requested_duration=job["duration"])
                    await self.complete_job(job_id, compiled, prompt_id, output, history)
                    self.update(job_id, engine_last_seen_at=utc_now())
                    return True
                except Exception as error:
                    self.update(job_id, status="failed", current_node=None, error=f"影片已生成，但匯入操作面板失敗：{error}")
                    return False
            if state == "error":
                timing = history_execution_timing(history) or self.finish_timing(job_id)
                failure = video_generation_error_fields(
                    ComfyClient.history_exception(history), current_node=job.get("current_node"),
                )
                retry = {"freevideo_refinement_retryable": True} if job.get("freevideo_stage") == "refinement" else {}
                self.update(job_id, status="failed", current_node=None, **failure, **timing, **retry)
                return False
            if not wait:
                return False
            queue = None
            if isinstance(snapshot, dict) and snapshot.get("available") is True and not history:
                queue_method = getattr(self.comfy, "queue_status", None)
                if callable(queue_method):
                    try:
                        queue = await queue_method()
                    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
                        pass
            presence.observe(snapshot, queue)
            fields = presence.fields()
            if presence.state == "engine_missing":
                self.update(job_id, status="interrupted", current_node=None,
                            error=str(ComfyJobMissingError(presence.missing_checks, presence.missing_seconds)),
                            error_code="engine_job_missing", error_detail=None, error_node=None,
                            **self.finish_timing(job_id), **fields)
                return False
            message = ("已確認原工作仍在引擎執行或排隊，持續監看結果" if presence.state == "present" else
                       "正在確認引擎是否仍保留原工作" if presence.state == "monitoring" else
                       "暫時無法確認引擎工作狀態，正在恢復連線")
            self.update(job_id, status="running", current_node=message, error=None, error_code=None, **fields)
            await asyncio.sleep(RECOVERY_POLL_INTERVAL)
        return False

    def resume_recoverable_jobs(self, *, existing_prompts_only: bool = False) -> None:
        for job_id, job in self.jobs.items():
            error = str(job.get("error") or "")
            recoverable = job.get("status") == "interrupted" or "進度連線中斷" in error
            if not recoverable or not job.get("prompt_id") or job.get("error_code") == "engine_job_missing":
                continue
            task = self.tasks.get(job_id)
            if task and not task.done():
                continue
            self.cancel_events.setdefault(job_id, asyncio.Event())
            self.tasks[job_id] = asyncio.create_task(self._recover(job_id))
        if existing_prompts_only:
            # A service-only recovery may monitor accepted prompt IDs, but it
            # must not submit the remaining segments of a replacement batch.
            return
        for job_id, job in self.jobs.items():
            if (job.get("batch_type") != "replace_long" or job.get("status") != "interrupted"
                    or job.get("error_code") == "engine_job_missing"):
                continue
            task = self.tasks.get(job_id)
            if task and not task.done():
                continue
            request_path = JOB_DIR / f"{job_id}.request.json"
            if not request_path.exists():
                self.update(job_id, status="failed", error="找不到長片角色替換的原始設定，無法接續。")
                continue
            try:
                raw_request = json.loads(request_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                self.update(job_id, status="failed", error=f"無法讀取長片角色替換設定：{error}")
                continue
            self.cancel_events[job_id] = asyncio.Event()
            self.tasks[job_id] = asyncio.create_task(self._run_replacement_batch(job_id, raw_request))

    async def _recover(self, job_id: str) -> None:
        try:
            # Recovery only watches an already-submitted ComfyUI prompt and
            # imports its output. Holding the submission lock here lets one
            # stale prompt block every newer job from being reconciled.
            await self.reconcile_job(job_id, wait=True)
        except asyncio.CancelledError:
            if self.jobs[job_id].get("status") not in {"completed", "failed", "cancelled"}:
                if self.cancel_events.get(job_id) is not None and self.cancel_events[job_id].is_set():
                    self.update(job_id, status="cancelled", current_node=None, error="工作已取消。")
                else:
                    self.update(job_id, status="interrupted", current_node=None, recovery_state="unknown",
                                error_code="service_interrupted", error="Studio 服務已停止，原工作結果尚未確認；重新開啟後會查詢原工作，不會重新送出生成。",
                                **self.finish_timing(job_id))
        except Exception as error:
            self.update(job_id, status="failed", current_node=None, error=f"恢復工作監控失敗：{error}")

    async def continuation_source_path(self, compiled: CompiledRequest) -> Path:
        if compiled.continuation_source_asset:
            return self.assets.path_for(compiled.continuation_source_asset)
        source_job = self.jobs.get(compiled.continuation_source_job or "")
        if not source_job or not source_job.get("output"):
            raise RequestError("找不到要續接的上一段影片。")
        return await self.job_output_path(source_job)

    async def job_output_path(self, source_job: dict[str, Any]) -> Path:
        if source_job.get("freevideo_stage") == "preview":
            raise RequestError("這份影片是 FreeVideo 預覽，請先接續精修再使用成品。")
        cached = self.local_output_path(source_job)
        if cached:
            return cached
        try:
            return self.comfy.output_path(source_job["output"])
        except RuntimeError:
            if source_job.get("freevideo_stage"):
                return await self.cache_output(source_job["id"], source_job["output"], prompt_id=source_job["prompt_id"])
            return await self.cache_output(source_job["id"], source_job["output"])

    async def _prepare_replacement_segment_asset(
        self,
        parent_id: str,
        source_path: Path,
        segment: dict[str, Any],
        include_audio: bool,
    ) -> str:
        existing = str(segment.get("source_asset_id") or "")
        if existing:
            try:
                self.assets.path_for(existing)
                return existing
            except RequestError:
                pass
        asset_id = uuid.uuid4().hex
        temporary = self.assets.directory / f"{asset_id}.part.mp4"
        final_path = self.assets.directory / f"{asset_id}.mp4"
        temporary.unlink(missing_ok=True)
        try:
            await asyncio.to_thread(
                extract_replacement_segment,
                source_path,
                temporary,
                int(segment["input_start_frame"]),
                int(segment["input_end_frame"]),
                include_audio,
            )
            temporary.replace(final_path)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        self.assets.register_derived_video(
            asset_id,
            f"replacement_part_{int(segment['index']):02}.mp4",
            "replacement-segment",
            {
                "parent_job_id": parent_id,
                "segment_index": int(segment["index"]),
                "start": segment["input_start"],
                "end": segment["input_end"],
            },
        )
        return asset_id

    def _replacement_child_payload(
        self,
        raw_request: dict[str, Any],
        parent: dict[str, Any],
        segment: dict[str, Any],
        previous_continuity_asset: str | None,
    ) -> dict[str, Any]:
        payload = copy.deepcopy(raw_request)
        payload["replacement_auto_split"] = False
        payload["retime_duration"] = None
        payload["export_frames"] = False
        payload["duration"] = float(segment["input_duration"])
        payload["job_name"] = f"{parent.get('name') or '角色替換'}_片段{int(segment['index']):02}"
        payload["replacement_batch_segment"] = {
            "index": int(segment["index"]),
            "total": len(parent.get("segments") or []),
            "source_start": segment["input_start"],
            "source_end": segment["input_end"],
            "core_start": segment["core_start"],
            "core_end": segment["core_end"],
        }
        references = payload.get("references") or []
        if references:
            references[0]["video_asset_id"] = segment["source_asset_id"]
            references[0].pop("video_asset_ids", None)
            references[0]["video_use_audio"] = bool(
                references[0].get("video_use_audio") and (parent.get("source_info") or {}).get("has_audio")
            )
            image_ids = list(references[0].get("image_asset_ids") or [])
            reference_image_count = len(image_ids) + len(payload.get("replacement_source_image_asset_ids") or []) + sum(
                1 for shot in (payload.get("storyboards") or [])
                if shot.get("image_asset_id") and shot.get("guide_mode") != "exact"
            )
            if (
                previous_continuity_asset
                and payload.get("replacement_continuity", True)
                and reference_image_count < 9
                and previous_continuity_asset not in image_ids
            ):
                image_ids.append(previous_continuity_asset)
            references[0]["image_asset_ids"] = image_ids
        return payload

    async def _wait_for_batch_child(
        self,
        parent_id: str,
        segment_position: int,
        child_id: str,
    ) -> dict[str, Any]:
        parent = self.jobs[parent_id]
        total = len(parent.get("segments") or [])
        while True:
            if self.cancel_events[parent_id].is_set():
                await self.cancel(child_id)
                raise asyncio.CancelledError
            child = self.jobs[child_id]
            segment = parent["segments"][segment_position]
            segment["status"] = child.get("status")
            segment["progress"] = child.get("progress", 0)
            segment["current_node"] = child.get("current_node")
            child_progress = float(child.get("progress") or 0) / 100
            progress = round(5 + ((segment_position + child_progress) / max(1, total)) * 88, 1)
            self.update(
                parent_id,
                segments=parent["segments"],
                progress=min(93, progress),
                current_node=f"第 {segment_position + 1}/{total} 段 · {child.get('current_node') or child.get('status')}",
                active_child_id=child_id,
            )
            if (child.get("status") in {"completed", "failed", "cancelled"}
                    or child.get("status") == "interrupted" and child.get("error_code") == "engine_job_missing"):
                return child
            task = self.tasks.get(child_id)
            if task and not task.done():
                try:
                    await asyncio.wait_for(asyncio.shield(task), timeout=1)
                except asyncio.TimeoutError:
                    pass
            elif child.get("status") == "interrupted" and child.get("prompt_id"):
                await self.reconcile_job(child_id, wait=True)
            else:
                await asyncio.sleep(1)

    async def _run_replacement_batch(self, parent_id: str, raw_request: dict[str, Any]) -> None:
        parent = self.jobs[parent_id]
        cancel_event = self.cancel_events.setdefault(parent_id, asyncio.Event())
        try:
            source_asset_id = replacement_source_asset_id(raw_request)
            source_path = self.assets.path_for(source_asset_id)
            references = raw_request.get("references") or []
            include_audio = bool(references and references[0].get("video_use_audio"))
            if not parent.get("generation_started_at"):
                self.update(parent_id, generation_started_at=datetime.now().astimezone().isoformat())
            self.update(parent_id, status="preparing", error=None, error_code=None, error_detail=None, error_node=None,
                        progress=1, current_node="分析並切割來源影片")
            segments = parent.get("segments") or []
            previous_continuity_asset: str | None = None
            segment_paths: list[Path] = []

            for position, segment in enumerate(segments):
                if cancel_event.is_set():
                    raise asyncio.CancelledError
                previous = segments[position - 1] if position else None
                previous_continuity_asset = str(previous.get("continuity_asset_id") or "") if previous else None
                child_id = str(segment.get("child_job_id") or "")
                child = self.jobs.get(child_id) if child_id else None

                if not segment.get("source_asset_id"):
                    self.update(
                        parent_id,
                        current_node=f"切割第 {position + 1}/{len(segments)} 段來源影片",
                        progress=round(1 + position / max(1, len(segments)) * 4, 1),
                    )
                    segment["source_asset_id"] = await self._prepare_replacement_segment_asset(
                        parent_id, source_path, segment, include_audio
                    )
                    self.update(parent_id, segments=segments)

                if child and child.get("status") == "completed":
                    try:
                        child_path = await self.job_output_path(child)
                    except Exception:
                        child = None
                    else:
                        segment["status"] = "completed"
                        segment_paths.append(child_path)
                if not child or child.get("status") in {"failed", "cancelled"} or (
                    child.get("status") == "interrupted" and not child.get("prompt_id")
                ):
                    child_payload = self._replacement_child_payload(
                        raw_request, parent, segment, previous_continuity_asset or None
                    )
                    if parent.get("require_prompt_review"):
                        source_digest = review_digest(child_payload)
                        packet, review = parent.get("pending_review"), parent.get("review")
                        if not isinstance(packet, dict) or not isinstance(review, dict):
                            prepared_child = await asyncio.to_thread(
                                prepare_media_payload, child_payload, self.assets, probe_video, normalize_h3_reference_video)
                            compiled = compile_request(prepared_child)
                            packet = {"prepared_payload": prepared_child, "compiled": asdict(compiled),
                                      "source_digest": source_digest, "segment_index": position}
                            review = {"id": uuid.uuid4().hex, "created_at": utc_now(), "packet_digest": review_digest(packet),
                                      "prompts": [prompt_review_item(compiled, title=f"第 {position + 1}/{len(segments)} 段", prepared=prepared_child)]}
                            self.update(parent_id, pending_review=packet, review=review, approved_review_id=None)
                        if (packet.get("segment_index") != position or packet.get("source_digest") != source_digest
                                or review.get("packet_digest") != review_digest(packet)):
                            raise GenerationReviewError("分段素材或生成稿已變更，請重新建立角色替換流程。")
                        if parent.get("approved_review_id") != review["id"]:
                            self.update(parent_id, status="awaiting_review", active_child_id=None,
                                        current_node=f"第 {position + 1}/{len(segments)} 段已準備好，等待確認生成稿")
                            return
                        child_payload = copy.deepcopy(packet["prepared_payload"])
                        compiled = compiled_from_review(packet["compiled"])
                        for asset_id in required_asset_ids(compiled):
                            self.assets.path_for(asset_id)
                    else:
                        child_payload = await asyncio.to_thread(
                            prepare_media_payload, child_payload, self.assets, probe_video, normalize_h3_reference_video,
                        )
                        compiled = compile_request(child_payload)
                    child = self.create(
                        compiled,
                        child_payload,
                        hidden=True,
                        parent_job_id=parent_id,
                        segment_index=position + 1,
                    )
                    child_id = child["id"]
                    segment["child_job_id"] = child_id
                    segment["status"] = "queued"
                    self.update(parent_id, segments=segments, active_child_id=child_id,
                                pending_review=None, review=None, approved_review_id=None)
                    prompt_path = JOB_DIR / f"{parent_id}.prompt.txt"
                    if not prompt_path.exists():
                        prompt_path.write_text(compiled.prompt, encoding="utf-8")

                if child and child.get("status") != "completed":
                    child = await self._wait_for_batch_child(parent_id, position, child["id"])
                    if child.get("status") != "completed":
                        raise RuntimeError(
                            f"第 {position + 1}/{len(segments)} 段角色替換失敗：{child.get('error') or child.get('status')}"
                        )
                    segment_paths.append(await self.job_output_path(child))

                segment["status"] = "completed"
                segment["progress"] = 100
                if raw_request.get("replacement_continuity", True) and position < len(segments) - 1:
                    if not segment.get("continuity_asset_id"):
                        frame = await asyncio.to_thread(
                            extract_continuation_frame,
                            segment_paths[-1],
                            self.assets,
                        )
                        segment["continuity_asset_id"] = frame["id"]
                self.update(parent_id, segments=segments)

            if cancel_event.is_set():
                raise asyncio.CancelledError
            self.update(parent_id, status="preparing", progress=96, current_node="合併替換片段並處理聲音")
            output_stem = output_filename_stem(parent.get("name"))
            final_path = OUTPUT_DIR / f"{parent_id}_replaced.mp4"
            temporary = OUTPUT_DIR / f"{parent_id}_replaced.part.mp4"
            temporary.unlink(missing_ok=True)
            try:
                duration = await asyncio.to_thread(
                    merge_replacement_segments,
                    source_path,
                    segment_paths,
                    segments,
                    temporary,
                    int(parent["width"]),
                    int(parent["height"]),
                    str(raw_request.get("replacement_audio_mode") or "original"),
                )
                if cancel_event.is_set():
                    temporary.unlink(missing_ok=True)
                    raise asyncio.CancelledError
                temporary.replace(final_path)
            except Exception:
                temporary.unlink(missing_ok=True)
                raise
            completion_updates: dict[str, Any] = {
                "local_output": final_path.name,
                "download_name": f"{output_stem}_角色替換完整影片.mp4",
                "output": {"filename": final_path.name, "subfolder": "", "type": "local"},
                "duration": duration,
            }
            if parent.get("retime_target_duration") is not None:
                try:
                    completion_updates.update(
                        await self.apply_retime(parent_id, final_path, output_stem, duration)
                    )
                except Exception as retime_error:
                    completion_updates["retime_error"] = f"原始影片已完成，但節奏版處理失敗：{retime_error}"
            if parent.get("export_frames"):
                try:
                    playback_path = OUTPUT_DIR / str(completion_updates.get("local_output") or final_path.name)
                    completion_updates.update(
                        await self.apply_frame_export(parent_id, playback_path, output_stem)
                    )
                except Exception as frame_error:
                    completion_updates["frame_export_error"] = f"影片已完成，但連續圖匯出失敗：{frame_error}"
            self.update(
                parent_id,
                status="completed",
                progress=100,
                current_node=None,
                error=None,
                error_code=None,
                error_detail=None,
                error_node=None,
                active_child_id=None,
                **completion_updates,
                **self.finish_timing(parent_id),
            )
        except asyncio.CancelledError:
            self.update(
                parent_id,
                status="cancelled" if cancel_event.is_set() else "interrupted",
                current_node=None,
                active_child_id=None,
                error=("完整角色替換工作已取消；已完成片段會保留，可稍後接續。" if cancel_event.is_set() else
                       "Studio 服務已停止；已完成片段與原工作保留，尚未確認的生成不會當成使用者取消。"),
                **({} if cancel_event.is_set() else {"error_code": "service_interrupted", "recovery_state": "unknown"}),
                **self.finish_timing(parent_id),
            )
        except Exception as error:
            child_failure = self.jobs.get(str(parent.get("active_child_id") or "")) or {}
            self.update(
                parent_id,
                status="interrupted" if child_failure.get("error_code") == "engine_job_missing" else "failed",
                current_node=None,
                active_child_id=None,
                error=str(error),
                **{key: child_failure.get(key) for key in ("error_code", "error_detail", "error_node")},
                **self.finish_timing(parent_id),
            )

    async def approve_replacement_review(self, job_id: str, raw: Any) -> dict[str, Any]:
        job = self.jobs.get(job_id)
        task = self.tasks.get(job_id)
        review, packet = (job or {}).get("review"), (job or {}).get("pending_review")
        if (not job or job.get("batch_type") != "replace_long" or job.get("status") != "awaiting_review"
                or not isinstance(raw, dict) or set(raw) != {"review_id"} or not isinstance(review, dict)
                or raw.get("review_id") != review.get("id") or not packet
                or review.get("packet_digest") != review_digest(packet) or task and not task.done()):
            raise GenerationReviewError("這份分段生成稿已失效，請重新檢查目前稿件。")
        raw_request = json.loads((JOB_DIR / f"{job_id}.request.json").read_text(encoding="utf-8"))
        position = packet["segment_index"]
        segment = job["segments"][position]
        previous = job["segments"][position - 1] if position else {}
        source = self._replacement_child_payload(raw_request, job, segment, previous.get("continuity_asset_id"))
        if packet.get("source_digest") != review_digest(source):
            raise GenerationReviewError("分段素材或原始設定已改變，請重新建立角色替換流程。")
        self.cancel_events[job_id] = asyncio.Event()
        self.update(job_id, status="queued", approved_review_id=review["id"], error=None)
        self.tasks[job_id] = asyncio.create_task(self._run_replacement_batch(job_id, raw_request))
        return job

    async def resume_batch(self, job_id: str, raw: Any = None) -> dict[str, Any]:
        if raw is not None and (not isinstance(raw, dict) or set(raw) - {"require_prompt_review"}
                or "require_prompt_review" in raw and not isinstance(raw["require_prompt_review"], bool)):
            raise RequestError("生成稿確認選項格式錯誤。")
        job = self.jobs.get(job_id)
        if not job or job.get("batch_type") != "replace_long":
            raise RequestError("這筆工作不是可接續的長片角色替換工作。")
        task = self.tasks.get(job_id)
        if task and not task.done():
            raise RequestError("這筆長片工作目前仍在執行。")
        if job.get("status") == "completed":
            raise RequestError("這筆長片工作已經完成。")
        request_path = JOB_DIR / f"{job_id}.request.json"
        if not request_path.exists():
            raise RequestError("找不到這筆長片工作的原始設定。")
        raw_request = json.loads(request_path.read_text(encoding="utf-8"))
        self.cancel_events[job_id] = asyncio.Event()
        self.update(job_id, status="queued", error=None, current_node="準備接續未完成片段",
                    require_prompt_review=job.get("require_prompt_review", False) or bool((raw or {}).get("require_prompt_review")),
                    approved_review_id=None)
        self.tasks[job_id] = asyncio.create_task(self._run_replacement_batch(job_id, raw_request))
        return self.jobs[job_id]

    async def _run(self, job_id: str, compiled: CompiledRequest) -> None:
        cancel_event = self.cancel_events[job_id]
        workflow: dict[str, Any] = {}
        job = self.jobs[job_id]
        try:
            async with self.gpu_lock:
                if cancel_event.is_set():
                    raise asyncio.CancelledError
                self.update(job_id, status="preparing", progress=0)
                if job.get("freevideo_stage") and job.get("freevideo_engine_identity") != self._freevideo_engine_identity():
                    raise RequestError("GPU 引擎已切換，請切回原本的引擎再執行。")
                await self.comfy.ensure_running()
                if compiled.face_repair:
                    capability = await repair_capabilities(self.comfy)
                    if not capability["ready"]:
                        raise RequestError(capability["error"])
                inventory = await self.comfy.model_inventory(refresh=True)
                validate_runtime_inventory(compiled, inventory)
                video_vae_name = resolve_video_vae(compiled, inventory)
                self.update(job_id, video_vae_name=video_vae_name)
                turbo_lora_name = None
                if compiled.quality_mode != "native":
                    turbo_lora_name = await self.comfy.resolve_turbo_lora(compiled.turbo_profile)
                    if not turbo_lora_name:
                        raise RuntimeError(
                            "所選生成品質需要對應的 H3 Turbo LoRA。"
                            f"目前引擎找不到 {compiled.turbo_lora}。"
                            "請在本機引擎安裝器補齊 Turbo 模型，或在遠端 ComfyUI 的 models/loras 安裝相容 LoRA，再重啟引擎。"
                        )
                family = "ref2va" if compiled.mode in {"r2v", "replace", "popup_panel", "mg_animation"} else "fl2va"
                selected_loras = active_loras(compiled.custom_loras, family)
                custom_lora_names = {}
                if selected_loras:
                    custom_lora_names = {name.replace("\\", "/"): name for name in await self.comfy.list_loras()}
                    missing = [item["name"] for item in selected_loras if item["name"] not in custom_lora_names]
                    if missing:
                        raise RequestError("目前運算引擎找不到自訂 LoRA：" + "、".join(missing) + "。請放入該引擎的 models/loras 後重新掃描。")
                uploaded: dict[str, str] = {}
                refinement = job.get("freevideo_stage") == "refinement"
                asset_ids = [] if refinement else required_asset_ids(compiled)
                for index, asset_id in enumerate(asset_ids, start=1):
                    if cancel_event.is_set():
                        raise asyncio.CancelledError
                    path = self.assets.path_for(asset_id)
                    if asset_id in compiled.reference_videos:
                        prepared_video = await asyncio.to_thread(
                            normalized_reference_video, self.assets, asset_id, compiled.length,
                            probe_video, normalize_h3_reference_video,
                        )
                        path = Path(prepared_video["path"])
                    uploaded[asset_id] = await self.comfy.upload_asset(path, f"h3studio/{job_id}")
                    self.update(job_id, progress=round(index / max(1, len(asset_ids)) * 5, 1))

                generation_started_at = datetime.now().astimezone()
                output_stem = output_filename_stem(self.jobs[job_id].get("name"), generation_started_at)
                self.update(
                    job_id,
                    generation_started_at=generation_started_at.isoformat(),
                    output_stem=output_stem,
                )
                source_prompt_id = None
                if refinement:
                    workflow, source_prompt_id = self._refinement_workflow(job)
                else:
                    workflow = build_workflow(compiled, uploaded, output_stem, turbo_lora_name, custom_lora_names, video_vae_name=video_vae_name)
                (JOB_DIR / f"{job_id}.workflow.json").write_text(json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8")
                (JOB_DIR / f"{job_id}.prompt.txt").write_text(compiled.prompt, encoding="utf-8")
                node_titles = {node_id: node.get("_meta", {}).get("title", node["class_type"]) for node_id, node in workflow.items()}

                async def progress(event: dict[str, Any]) -> None:
                    preview_bytes = event.pop("preview_bytes", None)
                    preview_mime = event.pop("preview_mime", None)
                    if preview_bytes:
                        preview_path = JOB_DIR / f"{job_id}.preview"
                        await asyncio.to_thread(preview_path.write_bytes, preview_bytes)
                        event["preview_version"] = uuid.uuid4().hex[:12]
                        event["preview_mime"] = preview_mime or "image/jpeg"
                    node_id = event.get("current_node")
                    changes = dict(event)
                    if node_id:
                        changes["current_node"] = node_titles.get(str(node_id), str(node_id))
                    if event.get("progress") is not None:
                        changes["progress"] = max(5, event["progress"])
                    self.update(job_id, **changes)

                if refinement:
                    self.update(job_id, freevideo_submission_started=True)
                kwargs = {"freevideo_preview_prompt_id": source_prompt_id} if source_prompt_id and self.comfy.mode == "remote" else {}
                prompt_id, history = await self.comfy.run_prompt(workflow, progress, cancel_event, **kwargs)
                output = self._find_job_output(job, history)
                if not output:
                    raise RuntimeError("ComfyUI 已完成，但沒有回傳影片檔案。")
                await self.complete_job(job_id, compiled, prompt_id, output, history)
        except ComfyJobMissingError as error:
            self.update(job_id, status="interrupted", current_node=None, error=str(error),
                        error_code="engine_job_missing", error_detail=None, error_node=None,
                        recovery_state="engine_missing", **self.finish_timing(job_id))
        except asyncio.CancelledError:
            if cancel_event.is_set():
                retry = {"freevideo_refinement_retryable": True} if job.get("freevideo_stage") == "refinement" else {}
                self.update(job_id, status="cancelled", current_node=None, error="工作已取消。", **self.finish_timing(job_id), **retry)
            else:
                self.update(job_id, status="interrupted", current_node=None, error_code="service_interrupted",
                            recovery_state="unknown", error="Studio 服務已停止，原工作結果尚未確認；未取消引擎工作或重新送出生成。",
                            **self.finish_timing(job_id))
        except Exception as error:
            failure = video_generation_error_fields(
                error, workflow=workflow, current_node=self.jobs[job_id].get("current_node"),
            )
            retry = {"freevideo_refinement_retryable": True} if (
                job.get("freevideo_stage") == "refinement" and isinstance(error, ComfyExecutionError)
            ) else {}
            self.update(job_id, status="failed", current_node=None, **failure, **self.finish_timing(job_id), **retry)

    async def cancel(self, job_id: str) -> None:
        if job_id not in self.jobs:
            raise RequestError("找不到工作。")
        active_child = str(self.jobs[job_id].get("active_child_id") or "")
        if active_child and active_child in self.jobs:
            await self.cancel(active_child)
        prompt_id = str(self.jobs[job_id].get("prompt_id") or "")
        if self.jobs[job_id].get("status") == "running" and prompt_id:
            await self.comfy.interrupt(prompt_id)
        self.cancel_events.setdefault(job_id, asyncio.Event()).set()
        if self.jobs[job_id].get("status") in {"queued", "preparing", "running", "interrupted", "awaiting_review"}:
            self.update(
                job_id,
                status="cancelled",
                current_node=None,
                error="工作已取消。",
                **self.finish_timing(job_id),
            )

    def delete_job(self, job_id: str) -> dict[str, Any]:
        """Remove a terminal Studio job and its local cache without touching ComfyUI output."""
        job = self.jobs.get(job_id)
        if not job:
            raise RequestError("找不到工作。")
        if not SAFE_ID.fullmatch(job_id):
            raise RequestError("工作編號格式錯誤。")

        related_ids = {job_id}
        while True:
            children = {
                str(candidate_id)
                for candidate_id, candidate in self.jobs.items()
                if str(candidate.get("parent_job_id") or "") in related_ids
            }
            expanded = related_ids | children
            if expanded == related_ids:
                break
            related_ids = expanded

        active_statuses = {"queued", "preparing", "running", "awaiting_review"}
        for related_id in related_ids:
            related = self.jobs.get(related_id) or {}
            task = self.tasks.get(related_id)
            if related.get("status") in active_statuses or (task and not task.done()):
                raise RequestError("工作仍在執行，請先取消並等待狀態更新後再刪除。")
            if (related.get("freevideo_stage") == "refinement" and related.get("freevideo_submission_started")
                    and related.get("status") in {"failed", "interrupted"} and not self._refinement_retryable(related)):
                raise RequestError("精修的引擎狀態尚未確認，請確認該筆工作停止後再刪除。")

        active_dependents = [
            candidate
            for candidate_id, candidate in self.jobs.items()
            if candidate_id not in related_ids
            and any(str(candidate.get(field) or "") in related_ids
                    for field in ("continuation_source_job", "freevideo_source_preview_id"))
            and (candidate.get("status") in active_statuses
                 or (candidate["id"] in self.tasks and not self.tasks[candidate["id"]].done()))
        ]
        if active_dependents:
            raise RequestError("這段影片正被另一筆生成工作使用，暫時不能刪除。")

        job_root = JOB_DIR.resolve()
        output_root = OUTPUT_DIR.resolve()
        deleted_files = 0
        deleted_outputs = 0
        for related_id in related_ids:
            if not SAFE_ID.fullmatch(related_id):
                continue
            for suffix in (".json", ".request.json", ".compiled.json", ".workflow.json", ".prompt.txt", ".preview"):
                path = (JOB_DIR / f"{related_id}{suffix}").resolve()
                if path.parent == job_root and path.is_file():
                    path.unlink()
                    deleted_files += 1
            for path in OUTPUT_DIR.glob(f"{related_id}*"):
                resolved = path.resolve()
                if resolved.parent == output_root and resolved.is_file():
                    resolved.unlink()
                    deleted_files += 1
                    deleted_outputs += 1

        for related_id in related_ids:
            self.jobs.pop(related_id, None)
            self.tasks.pop(related_id, None)
            self.cancel_events.pop(related_id, None)
        return {
            "deleted": True,
            "job_id": job_id,
            "deleted_job_ids": sorted(related_ids),
            "deleted_files": deleted_files,
            "deleted_cached_outputs": deleted_outputs,
            "comfy_output_preserved": True,
        }


def find_video_output(value: Any) -> dict[str, str] | None:
    """Select generated media, never a loader's preview of its input video."""
    best: dict[str, str] | None = None
    best_rank = (3, 1)

    def visit(item: Any) -> None:
        nonlocal best, best_rank
        if isinstance(item, dict):
            # History also contains the submitted prompt and other metadata.
            # Only node results identify files produced by this execution.
            if "outputs" in item:
                visit(item["outputs"])
                return
            filename = item.get("filename")
            media_type = str(item.get("type") or "output")
            if (
                isinstance(filename, str)
                and Path(filename).suffix.lower() in {".mp4", ".webm", ".mov", ".mkv"}
                and media_type in {"output", "temp"}
            ):
                # Preserve legacy descriptors without type and temporary video
                # results, but prefer an explicitly saved output over either.
                kind_rank = 0 if item.get("type") == "output" else (2 if media_type == "temp" else 1)
                # A self-saving generator may also return an internal result.
                # Prefer Studio's named SaveVideo copy when both were saved.
                folder = str(item.get("subfolder") or "").replace("\\", "/").strip("/")
                named_copy = folder == "H3Studio" or folder.startswith(("H3Studio/", "H3Gateway/"))
                rank = (kind_rank, 0 if named_copy else 1)
                if rank < best_rank:
                    best_rank = rank
                    best = {"filename": filename, "subfolder": str(item.get("subfolder") or ""), "type": media_type}
                return
            for key, child in item.items():
                if key not in {"prompt", "status", "extra_data"}:
                    visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return best


def json_response_error(error: Exception, status: int = 400) -> web.Response:
    return web.json_response({"error": str(error)}, status=status)


def create_app() -> web.Application:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    assets = AssetStore(ASSET_DIR)
    settings = SettingsStore(CONFIG_PATH, APP_DIR)
    comfy = ComfyClient(settings.current, DATA_DIR)
    jobs = JobManager(assets, comfy)
    music_installer = Music3Installer(comfy)
    music_jobs = MusicJobManager(comfy, DATA_DIR, jobs.gpu_lock, music_installer)
    voice_installer = VoiceInstaller(INSTALLATION_DATA_DIR)
    voice_jobs = VoiceJobManager(DATA_DIR, jobs.gpu_lock, voice_installer, assets.path_for, comfy=comfy)
    sfx_jobs = SoundEffectJobManager(DATA_DIR, jobs.gpu_lock, comfy=comfy, runtime_data_dir=INSTALLATION_DATA_DIR)
    gateway = SharedComfyGateway(DATA_DIR, voice_installer=voice_installer, voice_jobs=voice_jobs, voice_assets=assets)
    voice_jobs.before_local_generate = gateway.wait_for_engine_idle
    sfx_jobs.before_local_generate = gateway.wait_for_engine_idle
    shortfilms = ShortFilmStore(DATA_DIR / "shortfilms")

    async def use_installed_engine(target: Path) -> None:
        updated = settings.update({
            "mode": "local",
            "base_url": "http://127.0.0.1:8188",
            "comfy_dir": str(target),
            "auto_start_local": True,
        })
        comfy.configure(updated)

    installer = EngineInstaller(APP_DIR, DATA_DIR, use_installed_engine)
    model_updates = ModelUpdateManager(APP_DIR, DATA_DIR, lambda: settings.current)
    app = web.Application(client_max_size=2 * 1024**3)
    app["assets"] = assets
    app["comfy"] = comfy
    app["jobs"] = jobs
    app["settings"] = settings
    app["installer"] = installer
    app["model_updates"] = model_updates
    app["music_installer"] = music_installer
    app["music_jobs"] = music_jobs
    app["voice_installer"] = voice_installer
    app["voice_jobs"] = voice_jobs
    app["sfx_jobs"] = sfx_jobs
    app["shared_gateway"] = gateway
    app["shortfilms"] = shortfilms
    reviews = GenerationReviewStore()
    app["generation_reviews"] = reviews

    async def prepare_generation_payload(payload: dict[str, Any]) -> dict[str, Any]:
        prepared = await asyncio.to_thread(
            prepare_media_payload, payload, assets, probe_video, normalize_h3_reference_video,
        )
        return await prepare_h3_payload(app, prepared)

    async def verify_video_recipe(compiled: CompiledRequest) -> None:
        fast = compiled.video_model == VIDEO_MODEL_FREEVIDEO and compiled.freevideo_quality == "fast"
        if not compiled.freevideo_preview_first and compiled.video_model != VIDEO_MODEL_DMAD and not fast:
            return
        try:
            inventory = await comfy.model_inventory()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, RuntimeError, ValueError) as error:
            message = (FREEVIDEO_PREVIEW_UNAVAILABLE if compiled.freevideo_preview_first
                       else FREEVIDEO_FAST_UNAVAILABLE if fast
                       else "目前無法確認運算引擎是否已準備好 DMAD H3，請檢查連線後重試。")
            raise RequestError(message) from error
        validate_runtime_inventory(compiled, inventory)

    app["prepare_generation_payload"] = prepare_generation_payload
    app["verify_video_recipe"] = verify_video_recipe
    register_effect_routes(app, STATIC_DIR, DATA_DIR)
    register_sound_effect_routes(app)
    register_job_thumbnails(app, OUTPUT_DIR)
    image_jobs = register_image_routes(app, STATIC_DIR, DATA_DIR)
    register_editor_routes(app, STATIC_DIR, DATA_DIR)
    register_editor_media_io(app)
    register_editor_project_files(app)
    register_editor_overlays(app)
    register_editor_captions(app)
    register_editor_media_library(app)
    app["script_video_renderer"] = ScriptVideoRenderer(app)
    register_scriptwriting_routes(app, STATIC_DIR, DATA_DIR)
    app["h3_prompt_translator"] = H3PromptTranslator(app)

    async def index(_: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "index.html")

    async def studio_version(_: web.Request) -> web.Response:
        return web.json_response(STUDIO_RUNTIME_VERSION, headers={"Cache-Control": "no-store"})

    async def lora_catalog(_: web.Request) -> web.Response:
        try:
            names = await comfy.list_loras()
            reserved = {name for candidates in TURBO_LORA_CANDIDATES.values() for name in candidates}
            reserved.update(VIDEO_MODEL_LORAS)
            reserved.update(IMAGE_ONLY_LORA_FILENAMES)
            custom_names = [name.replace("\\", "/") for name in names if name.replace("\\", "/").split("/")[-1] not in reserved]
            return web.json_response({
                "names": custom_names,
                "items": describe_loras(custom_names),
                "builtin_items": builtin_lora_items(names),
                "recommended_items": recommended_lora_items(custom_names),
                "mode": comfy.mode,
                "folder": str(comfy.comfy_dir / "models" / "loras" / "h3studio_custom") if comfy.mode == "local" else "遠端 ComfyUI / models / loras / h3studio_custom",
            })
        except (RuntimeError, aiohttp.ClientError, asyncio.TimeoutError) as error:
            return json_response_error(RuntimeError(f"無法掃描 LoRA，請先啟動或連線引擎。{error}"), 503)

    async def status(_: web.Request) -> web.Response:
        stats = await comfy.system_stats()
        models = await comfy.model_inventory() if stats else {}
        device = None
        if stats and stats.get("devices"):
            device = stats["devices"][0].get("name")
        return web.json_response({
            "ready": bool(stats),
            "starting": comfy.is_starting,
            "device": device,
            "models": models,
            "video_model_supported": True,
            "video_models": video_model_profiles(models),
            "connection_mode": comfy.mode,
            "base_url": comfy.base_url,
            "can_start": comfy.can_start,
            "studio_role": settings.current.studio_role,
        })

    async def queue_status(_: web.Request) -> web.Response:
        snapshot = await comfy.queue_status()
        colleagues: dict[str, str] = {}
        if (settings.current.studio_role == "host" and comfy.mode == "local"
                and comfy.base_url.rstrip("/") == gateway.upstream_url):
            users = {item["id"]: item["name"] for item in gateway.store.list_users()}
            owners = gateway.store.state.get("prompt_owners", {})
            for row in [*snapshot.get("running", []), *snapshot.get("pending", [])]:
                prompt_id = row.get("prompt_id")
                entry = owners.get(prompt_id) or {}
                name = users.get(entry.get("user_id"))
                if name:
                    colleagues[prompt_id] = name
        result = build_queue_view(snapshot, jobs.jobs, music_jobs.jobs, voice_jobs.jobs,
                                  image_jobs=image_jobs.jobs, sfx_jobs=sfx_jobs.jobs, colleague_names=colleagues)
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    async def connection(_: web.Request) -> web.Response:
        return web.json_response(settings.current.public_dict())

    async def update_connection(request: web.Request) -> web.Response:
        if jobs.gpu_lock.locked() or comfy.is_starting or music_installer.public_status()["active"] or voice_installer.public_status()["active"]:
            return json_response_error(RequestError("目前有影片、音樂、語音或音效正在生成，或模型仍在下載，請完成後再切換引擎。"), 409)
        try:
            payload = await request.json()
            updated = settings.update(payload)
            comfy.configure(updated)
            return web.json_response(updated.public_dict())
        except (SettingsError, json.JSONDecodeError, TypeError) as error:
            return json_response_error(error)

    async def test_connection(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            candidate = ConnectionSettings(
                studio_role=settings.current.studio_role,
                mode=payload.get("mode", settings.current.mode),
                base_url=payload.get("base_url", settings.current.base_url),
                comfy_dir=payload.get("comfy_dir", settings.current.comfy_dir),
                auto_start_local=payload.get("auto_start_local", settings.current.auto_start_local),
                remote_access_token=(
                    str(payload.get("remote_access_token") or "").strip()
                    or settings.current.remote_access_token
                ),
            ).normalized(APP_DIR)
            probe = ComfyClient(candidate, DATA_DIR)
            stats = await probe.system_stats()
            return web.json_response({"ready": bool(stats), "device": (stats.get("devices") or [{}])[0].get("name") if stats else None})
        except (SettingsError, json.JSONDecodeError, TypeError) as error:
            return json_response_error(error)

    async def engine_installer_preflight(request: web.Request) -> web.Response:
        try:
            target = resolve_install_target(request.query.get("comfy_dir"), APP_DIR)
            result = await asyncio.to_thread(installer_preflight, target)
            return web.json_response(result)
        except (InstallerError, OSError, ValueError) as error:
            return json_response_error(error)

    async def engine_installer_status(_: web.Request) -> web.Response:
        return web.json_response(installer.public_status())

    async def start_engine_installer(request: web.Request) -> web.Response:
        if jobs.gpu_lock.locked() or music_installer.public_status()["active"] or voice_installer.public_status()["active"]:
            return json_response_error(RequestError("目前有影片、音樂、語音或音效正在生成，或模型仍在下載，請完成後再安裝本機引擎。"), 409)
        try:
            payload = await request.json()
            target = resolve_install_target(payload.get("comfy_dir"), APP_DIR)
            result = await installer.start(target, payload.get("accepted_license") is True)
            return web.json_response(result, status=202)
        except (InstallerError, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def cancel_engine_installer(_: web.Request) -> web.Response:
        try:
            return web.json_response(await installer.cancel())
        except InstallerError as error:
            return json_response_error(error)

    def model_update_blockers() -> list[dict[str, str]]:
        blockers = []
        if comfy.is_starting:
            blockers.append({"code": "engine_starting", "message": "這台 Studio 正在啟動或等待連線 ComfyUI 引擎，請等啟動完成或失敗後重試。"})
        if jobs.gpu_lock.locked():
            blockers.append({"code": "generation", "message": "這台 Studio 有影片、音樂、語音或音效工作正在準備或生成，請等待工作結束。"})
        if installer.public_status().get("status") in {"starting", "running", "cancelling"}:
            blockers.append({"code": "engine_installation", "message": "這台電腦正在安裝或修復 ComfyUI，請到「引擎設定」查看進度。"})
        if music_installer.public_status()["active"]:
            blockers.append({"code": "music_download", "message": "這台 Studio 正在下載 Music 3 模型，請到「Music 3」查看進度。"})
        if voice_installer.public_status()["active"]:
            blockers.append({"code": "voice_download", "message": "這台 Studio 正在安裝語音環境或模型，請到「語音」查看進度。"})
        return blockers

    async def model_update_status(_: web.Request) -> web.Response:
        try:
            result = await asyncio.to_thread(model_updates.inspect)
            result["blockers"] = model_update_blockers()
            return web.json_response(result)
        except (ModelUpdateError, OSError, ValueError) as error:
            return json_response_error(error)

    async def start_model_update(_: web.Request) -> web.Response:
        blockers = model_update_blockers()
        if blockers:
            return web.json_response({
                "error": "暫時無法更新 H3 模型：" + "；".join(item["message"] for item in blockers),
                "blockers": blockers,
            }, status=409)
        try:
            return web.json_response(await model_updates.start(), status=202)
        except (ModelUpdateError, OSError, ValueError) as error:
            return json_response_error(error, 409)

    async def cancel_model_update(_: web.Request) -> web.Response:
        try:
            return web.json_response(await model_updates.cancel())
        except ModelUpdateError as error:
            return json_response_error(error, 409)

    async def set_model_update_preference(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            action = str(payload.get("action") or "").strip()
            if action == "later":
                result = model_updates.remind_later(payload.get("hours", 24))
            elif action == "skip":
                result = model_updates.skip_current()
            elif action == "restore":
                result = model_updates.restore_prompt()
            else:
                raise ModelUpdateError("不支援的模型更新選項。")
            return web.json_response(result)
        except (ModelUpdateError, json.JSONDecodeError, TypeError, ValueError) as error:
            return json_response_error(error)

    async def start_comfy(_: web.Request) -> web.Response:
        try:
            await comfy.ensure_running()
            return web.json_response({"ready": True})
        except Exception as error:
            return json_response_error(error, 500)

    async def upload(request: web.Request) -> web.Response:
        try:
            metadata = await assets.save_upload(request)
            metadata["url"] = f"/api/assets/{metadata['id']}"
            return web.json_response(metadata)
        except RequestError as error:
            return json_response_error(error)

    async def replacement_preparation(asset_id: str, smart: bool) -> dict[str, Any]:
        path = assets.path_for(asset_id)
        metadata = assets.metadata(asset_id)
        cache_key = "replacement_plan_smart" if smart else "replacement_plan_balanced"
        source_info = metadata.get("video_info")
        plan = metadata.get(cache_key)
        if not isinstance(source_info, dict):
            source_info = await asyncio.to_thread(probe_video, path)
        if not isinstance(plan, list):
            scores = []
            if smart and float(source_info["duration"]) > 15:
                scores = await asyncio.to_thread(analyze_video_cut_scores, path)
            plan = replacement_segment_plan(float(source_info["duration"]), scores, smart)
            assets.update_metadata(asset_id, video_info=source_info, **{cache_key: plan})
        return {"source": source_info, "segments": plan, "smart": smart}

    async def prepare_replacement(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            asset_id = str(payload.get("asset_id") or "").strip()
            if not asset_id:
                raise RequestError("請先上傳原始表演影片。")
            result = await replacement_preparation(asset_id, payload.get("strategy") != "balanced")
            return web.json_response(result)
        except (RequestError, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def prepare_continuation(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            source_job_id = str(payload.get("job_id") or "").strip() or None
            source_asset_id = str(payload.get("asset_id") or "").strip() or None
            if source_job_id:
                source_job = jobs.jobs.get(source_job_id)
                if not source_job or source_job.get("status") != "completed" or not source_job.get("output"):
                    raise RequestError("只能續接已完成且仍有影片檔案的工作。")
                path = await jobs.job_output_path(source_job)
                source_name = source_job["output"]["filename"]
            elif source_asset_id:
                path = assets.path_for(source_asset_id)
                source_name = assets.metadata(source_asset_id).get("name") or path.name
            else:
                raise RequestError("請選擇已完成工作或上傳影片。")
            frame = await asyncio.to_thread(extract_continuation_frame, path, assets)
            ratio = frame["width"] / frame["height"]
            ratio_values = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1, "4:3": 4 / 3, "3:4": 3 / 4, "21:9": 21 / 9}
            aspect_ratio = min(ratio_values, key=lambda name: abs(math.log(ratio / ratio_values[name])))
            megapixels = min((0.4, 0.7, 0.9, 0.98), key=lambda value: abs(value - frame["width"] * frame["height"] / 1_000_000))
            return web.json_response({
                "last_frame": frame,
                "source_job_id": source_job_id,
                "source_asset_id": source_asset_id,
                "source_name": source_name,
                "source": {
                    "job_id": source_job_id,
                    "asset_id": source_asset_id,
                    "name": source_name,
                },
                "aspect_ratio": aspect_ratio,
                "megapixels": megapixels,
                "width": frame["width"],
                "height": frame["height"],
                "fps": frame["fps"],
                "duration": frame["duration"],
            })
        except (RequestError, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def prepare_symbol(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            source_asset_id = str(payload.get("asset_id") or "").strip()
            if not source_asset_id:
                raise RequestError("請先上傳圖騰圖片。")
            source_path = assets.path_for(source_asset_id)
            result = await asyncio.to_thread(prepare_symbol_canvas, source_path, assets)
            result["source_asset_id"] = source_asset_id
            result["source_name"] = assets.metadata(source_asset_id).get("name") or source_path.name
            return web.json_response(result)
        except (RequestError, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def prepare_keyframe(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            source_asset_id = str(payload.get("asset_id") or "").strip()
            if not source_asset_id:
                raise RequestError("請先上傳首尾圖片。")
            aspect_ratio = str(payload.get("aspect_ratio") or "16:9").strip()
            megapixels = float(payload.get("megapixels") or 0.4)
            fit_mode = str(payload.get("fit_mode") or "contain").strip()
            width, height = compute_dimensions(aspect_ratio, megapixels)
            source_path = assets.path_for(source_asset_id)
            source_metadata = assets.metadata(source_asset_id)
            result = await asyncio.to_thread(prepare_keyframe_canvas, source_path, assets, width, height, fit_mode)
            result["source_asset_id"] = source_asset_id
            result["source_name"] = source_metadata.get("name") or source_path.name
            result["transparency_filled"] = bool(source_metadata.get("transparency_filled") or result["transparency_filled"])
            result["prepared_asset"].update({
                "source_asset_id": source_asset_id,
                "source_name": result["source_name"],
                "transparency_filled": result["transparency_filled"],
            })
            return web.json_response(result)
        except (RequestError, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def asset(request: web.Request) -> web.StreamResponse:
        try:
            path = assets.path_for(request.match_info["asset_id"])
        except RequestError as error:
            return json_response_error(error, 404)
        return web.FileResponse(path, headers={"Content-Type": mimetypes.guess_type(path.name)[0] or "application/octet-stream"})

    async def list_shortfilms(_: web.Request) -> web.Response:
        try:
            return web.json_response(shortfilms.list())
        except ShortFilmError as error:
            return json_response_error(error, 503)

    async def shortfilm_storage_status(_: web.Request) -> web.Response:
        return web.json_response(shortfilms.storage_status())

    async def create_shortfilm(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            project = new_project(payload.get("title"))
            project.update({key: value for key, value in payload.items() if key != "id"})
            return web.json_response(shortfilms.create(project), status=201)
        except (ShortFilmError, json.JSONDecodeError, OSError) as error:
            return json_response_error(error)

    async def get_shortfilm(request: web.Request) -> web.Response:
        try:
            project = shortfilms.get(request.match_info["project_id"])
            return web.json_response({"project": project, "warnings": project_warnings(project)})
        except ShortFilmError as error:
            return json_response_error(error, 404)

    async def update_shortfilm(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            return web.json_response(shortfilms.update(request.match_info["project_id"], payload))
        except ShortFilmConflictError as error:
            return web.json_response({"error": str(error), "code": "shortfilm_revision_conflict", "current_revision": error.current_revision}, status=409)
        except (ShortFilmError, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def delete_shortfilm(request: web.Request) -> web.Response:
        try:
            return web.json_response(shortfilms.delete(request.match_info["project_id"]))
        except ShortFilmError as error:
            return json_response_error(error, 404)

    async def append_shortfilm_segments(request: web.Request) -> web.Response:
        try:
            project_id = request.match_info["project_id"]
            plan = await request.json()
            project = append_continuous_scene(shortfilms.get(project_id), plan)
            return web.json_response(shortfilms.update(project_id, project), status=201)
        except (ShortFilmError, ValueError) as error:
            return json_response_error(error, 400)

    async def compile_shortfilm_payload(
        project_id: str, shot_id: str, request_payload: dict[str, Any],
        project_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        project = project_override if project_override is not None else shortfilms.get(project_id)
        flattened = flatten_shots(project)
        shot_index = next((index for index, (_, shot) in enumerate(flattened) if shot["id"] == shot_id), None)
        if shot_index is None:
            raise ShortFilmError("找不到指定鏡頭。")
        scene, shot = flattened[shot_index]
        validate_shot_references(project, scene, shot)
        if project.get("video_model") == VIDEO_MODEL_DMAD and shot.get("continue_previous"):
            raise ShortFilmError(DMAD_H3_UNSUPPORTED_MODE)
        continuation_asset_id = shot.get("continuation_asset_id")
        if shot.get("continue_previous"):
            if shot_index == 0:
                raise ShortFilmError("第一個鏡頭無法沿用上一鏡尾幀。")
            previous_scene, previous_shot = flattened[shot_index - 1]
            previous_job_id = previous_shot.get("job_id")
            previous_job = jobs.jobs.get(previous_job_id) if previous_job_id else None
            if not previous_job or previous_job.get("status") != "completed" or not previous_job.get("output"):
                raise ShortFilmError("上一個鏡頭尚未完成，暫時無法擷取尾幀。")
            previous_expected, _ = compile_shot_payload(
                project,
                previous_scene["id"],
                previous_shot["id"],
                continuation_asset_id=previous_shot.get("continuation_asset_id"),
            )
            previous_request_path = JOB_DIR / f"{previous_job_id}.request.json"
            try:
                previous_request = json.loads(previous_request_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                previous_request = {}
            changed_aliases = changed_reference_aliases(
                previous_expected.get("references"),
                original_h3_payload(previous_request).get("references"),
            )
            if changed_aliases:
                changed_labels = "、".join(f"「{alias}」" for alias in changed_aliases)
                raise ShortFilmError(
                    f"上一鏡使用的是舊版或不同參考素材（{changed_labels}）。"
                    "為避免開頭先出現舊 AI 畫面，請先重新生成上一鏡，再續接這一鏡。"
                )
            valid_cached_asset = False
            if shot.get("continuation_job_id") != previous_job_id:
                continuation_asset_id = None
            if continuation_asset_id and shot.get("continuation_job_id") == previous_job_id:
                try:
                    assets.path_for(continuation_asset_id)
                    valid_cached_asset = True
                except RequestError:
                    continuation_asset_id = None
            if not valid_cached_asset and request_payload.get("prepare_continuity", True):
                source_path = await jobs.job_output_path(previous_job)
                frame = await asyncio.to_thread(extract_continuation_frame, source_path, assets)
                continuation_asset_id = frame["id"]
                shot["continuation_asset_id"] = continuation_asset_id
                shot["continuation_job_id"] = previous_job_id
                if project_override is None:
                    project = shortfilms.update(project_id, project)
                flattened = flatten_shots(project)
                scene, shot = next((item for item in flattened if item[1]["id"] == shot_id), (scene, shot))

        raw_payload, warnings = compile_shot_payload(
            project,
            scene["id"],
            shot_id,
            continuation_asset_id=continuation_asset_id,
        )
        raw_payload.update({
            "shortfilm_project_id": project_id,
            "shortfilm_scene_id": scene["id"],
            "shortfilm_shot_id": shot_id,
            "shortfilm_scene_title": scene.get("title") or "場次",
            "shortfilm_shot_title": shot.get("title") or "鏡頭",
        })
        source_payload = copy.deepcopy(raw_payload)
        raw_payload = await prepare_generation_payload(raw_payload)
        compiled = compile_request(raw_payload)
        await verify_video_recipe(compiled)
        for asset_id in required_asset_ids(compiled):
            assets.path_for(asset_id)
        data = asdict(compiled)
        data["asset_count"] = len(required_asset_ids(compiled))
        receipt = reviews.issue(source_payload, raw_payload, compiled, context={
            "shortfilm_project_id": project_id, "source": generation_source(project)})
        data.update(receipt)
        return {
            "project": project,
            "payload": raw_payload,
            "compiled": data,
            **receipt,
            "warnings": list(dict.fromkeys([*project_warnings(project), *warnings, *compiled.warnings,
                                            *(raw_payload.get("h3_preparation_warnings") or [])])),
        }

    async def compile_shortfilm_shot(request: web.Request) -> web.Response:
        try:
            data = await compile_shortfilm_payload(
                request.match_info["project_id"], request.match_info["shot_id"], await request.json(),
            )
            return web.json_response(data)
        except (ShortFilmError, RequestError, json.JSONDecodeError, OSError, ValueError) as error:
            conflict = "尚未完成" in str(error) or "重新生成上一鏡" in str(error)
            return json_response_error(error, 409 if conflict else 400)

    async def compile_submit_shortfilm(
        project_id: str, shot_id: str, project_snapshot: dict[str, Any],
    ) -> dict[str, Any]:
        data = await compile_shortfilm_payload(project_id, shot_id, {"prepare_continuity": True}, project_snapshot)
        prepared = data["payload"]
        if generation_source(shortfilms.get(project_id)) != generation_source(project_snapshot):
            raise ShortFilmBatchError("專案設定已改變，請重新啟動批次以使用目前的設定。")
        return jobs.create(compile_request(prepared), prepared)

    app["compile_submit_shortfilm"] = compile_submit_shortfilm
    async def prepare_shortfilm_review(project_id, shot_id, snapshot):
        data = await compile_shortfilm_payload(project_id, shot_id, {"prepare_continuity": True}, snapshot)
        if generation_source(shortfilms.get(project_id)) != generation_source(snapshot):
            raise ShortFilmBatchError("專案設定已改變，請開始新的影片流程。", 409)
        prepared = data["payload"]
        compiled = compile_request(prepared)
        return {"prepared_payload": prepared, "compiled": asdict(compiled),
                "prompt": prompt_review_item(compiled, scene_id=prepared.get("shortfilm_scene_id"), shot_id=shot_id,
                                             title=prepared.get("shortfilm_shot_title"), prepared=prepared)}

    async def submit_shortfilm_review(project_id, shot_id, snapshot, packet):
        if generation_source(shortfilms.get(project_id)) != generation_source(snapshot):
            raise ShortFilmBatchError("專案設定已改變，請開始新的影片流程。", 409)
        compiled = compiled_from_review(packet["compiled"])
        await verify_video_recipe(compiled)
        for asset_id in required_asset_ids(compiled):
            assets.path_for(asset_id)
        return jobs.create(compiled, copy.deepcopy(packet["prepared_payload"]))

    shortfilm_batches = ShortFilmBatchManager(app, DATA_DIR, compile_submit_shortfilm,
        prepare_review=prepare_shortfilm_review, submit_review=submit_shortfilm_review)
    app["shortfilm_batches"] = shortfilm_batches

    async def list_shortfilm_batches(request: web.Request) -> web.Response:
        return web.json_response(shortfilm_batches.list(request.query.get("project_id")))

    async def start_shortfilm_batch(request: web.Request) -> web.Response:
        try:
            raw = await request.json() if request.can_read_body else {}
            return web.json_response(await shortfilm_batches.start(request.match_info["project_id"], raw), status=202)
        except (ShortFilmBatchError, ShortFilmError, RequestError, OSError, ValueError) as error:
            return json_response_error(error, 409)

    async def control_shortfilm_batch(request: web.Request) -> web.Response:
        try:
            if request.match_info["action"] == "cancel":
                result = await shortfilm_batches.cancel(request.match_info["batch_id"])
            elif request.match_info["action"] == "approve":
                result = await shortfilm_batches.approve(request.match_info["batch_id"], await request.json())
            else:
                raw = await request.json() if request.can_read_body else {}
                result = await shortfilm_batches.resume(request.match_info["batch_id"], raw)
            return web.json_response(result, status=202)
        except (ShortFilmBatchError, ShortFilmError, RequestError, OSError, ValueError) as error:
            return json_response_error(error, 409)

    async def compile_api(request: web.Request) -> web.Response:
        try:
            source_payload = await request.json()
            payload = await prepare_generation_payload(source_payload)
            compiled = compile_request(payload)
            await verify_video_recipe(compiled)
            for asset_id in required_asset_ids(compiled):
                assets.path_for(asset_id)
            if compiled.continuation_source_asset:
                assets.path_for(compiled.continuation_source_asset)
            if compiled.continuation_source_job:
                await jobs.continuation_source_path(compiled)
            data = asdict(compiled)
            data["asset_count"] = len(required_asset_ids(compiled))
            data["prepared_payload"] = payload
            if compiled.freevideo_preview_first:
                data["freevideo_preview_upscale_factor"] = 2
            data.update(reviews.issue(source_payload, payload, compiled))
            media = payload.get("media_preflight") or {}
            source_info = (media.get("videos") or {}).get(media.get("replacement_source_asset_id")) or {}
            if compiled.mode == "replace" and payload.get("replacement_auto_split", True) and float(source_info.get("duration") or 0) > 15:
                data["review_kind"] = "replacement_plan"
            data["warnings"] = list(dict.fromkeys([*compiled.warnings,
                                                  *(payload.get("h3_preparation_warnings") or [])]))
            return web.json_response(data)
        except (RequestError, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def face_repair_status(_: web.Request) -> web.Response:
        return web.json_response(await repair_capabilities(comfy))

    async def repair_face(request: web.Request) -> web.Response:
        try:
            source_id = request.match_info["job_id"]
            source_job = jobs.jobs.get(source_id)
            if not source_job or source_job.get("status") != "completed" or source_job.get("freevideo_stage") == "preview":
                raise RequestError("請選擇已完成的影片進行臉部修復。")
            payload = await request.json()
            if not isinstance(payload, dict):
                raise RequestError("修復設定格式錯誤。")
            reference_id = str(payload.get("reference_image_asset_id") or "")
            reference_path = assets.path_for(reference_id)
            if reference_path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
                raise RequestError("請上傳清楚的角色臉部參考圖片。")
            source_path = await jobs.job_output_path(source_job)
            info = await asyncio.to_thread(probe_video, source_path)
            options = repair_options(payload, info["duration"])
            capability = await repair_capabilities(comfy)
            if not capability["ready"]:
                raise RequestError(capability["error"])
            asset_id = uuid.uuid4().hex
            segment_path = ASSET_DIR / f"{asset_id}.mp4"
            actual = await asyncio.to_thread(extract_replacement_segment, source_path, segment_path,
                options["start_frame"], options["start_frame"] + options["frames"], info["has_audio"])
            if abs(actual * 24 - options["frames"]) > 0.5:
                raise RequestError("來源影片時間資訊與解碼結果不同，請調整修復區間。")
            assets.register_derived_video(asset_id, "face-repair-source.mp4", "face-repair-source")
            options.update(source_asset_id=asset_id, source_job_id=source_id)
            raw = {
                "mode": "r2v", "job_name": clean_job_name(source_job.get("name") or "影片")[:60] + "_臉部修復",
                "prompt": "[Shot 1] Refine the face of 修復角色 in the cropped source performance. Preserve the reference identity, facial proportions, age, expression, gaze, head movement and mouth timing. Restore natural eyes and facial detail without changing the performance. No additional people. No new speech.",
                "duration": 5, "aspect_ratio": "1:1", "megapixels": 0.4, "quality_mode": "native",
                "steps": 20, "seed": options["seed"], "references": [{"alias": "修復角色", "type": "character", "image_asset_ids": [reference_id]}],
                "face_repair": options,
            }
            compiled = replace(compile_request(raw), width=info["width"], height=info["height"],
                length=options["frames"], actual_duration=actual, requested_duration=actual, face_repair=options)
            job = jobs.create(compiled, raw)
            return web.json_response(job, status=202)
        except (RequestError, ValueError, OSError, json.JSONDecodeError) as error:
            return json_response_error(error)

    def check_review_context(context):
        if context.get("shortfilm_project_id"):
            try:
                current = shortfilms.get(context["shortfilm_project_id"])
            except ValueError as error:
                raise GenerationReviewError("短片已移除，請重新檢查生成稿。") from error
            if generation_source(current) != context["source"]:
                raise GenerationReviewError("短片內容或素材已變更，請重新檢查生成稿。")

    async def render(request: web.Request) -> web.Response:
        review_token = None
        context = {}
        try:
            submitted = await request.json()
            if isinstance(submitted, dict) and "review_receipt" in submitted:
                review_token, reviewed = reviews.claim(submitted)
                context = reviewed.get("context") or {}
                check_review_context(context)
                payload, compiled = reviewed["prepared"], reviewed["compiled"]
            else:
                payload = await prepare_generation_payload(submitted)
                compiled = compile_request(payload)
            await verify_video_recipe(compiled)
            for asset_id in required_asset_ids(compiled):
                assets.path_for(asset_id)
            if compiled.continuation_source_asset:
                assets.path_for(compiled.continuation_source_asset)
            if compiled.continuation_source_job:
                await jobs.continuation_source_path(compiled)
            if compiled.mode == "replace" and payload.get("replacement_auto_split", True):
                audio_mode = str(payload.get("replacement_audio_mode") or "original")
                if audio_mode not in {"original", "generated", "mute"}:
                    raise RequestError("角色替換的聲音處理選項錯誤。")
                source_id = replacement_source_asset_id(payload)
                prepared = await replacement_preparation(
                    source_id, payload.get("replacement_split_strategy") != "balanced"
                )
                if float(prepared["source"]["duration"]) > 15:
                    check_review_context(context)
                    job = jobs.create_replacement_batch(
                        compiled, payload, prepared["source"], prepared["segments"], require_prompt_review=review_token is not None
                    )
                    reviews.consume(review_token)
                    return web.json_response(job, status=202)
            check_review_context(context)
            job = jobs.create(compiled, payload)
            reviews.consume(review_token)
            return web.json_response(jobs.public_job(job), status=202)
        except GenerationReviewError as error:
            reviews.release(review_token)
            return json_response_error(error, 409)
        except (RequestError, json.JSONDecodeError, OSError, ValueError) as error:
            reviews.release(review_token)
            return json_response_error(error)

    async def list_jobs(request: web.Request) -> web.Response:
        records = [job for job in jobs.jobs.values() if not job.get("hidden")]
        if request.query.get("workspace") == "quick":
            records = [
                job for job in records
                if job.get("workspace") != "shortfilm" and not job.get("shortfilm_project_id")
            ]
        elif request.query.get("workspace") == "editor":
            records = [job for job in records if job.get("freevideo_stage") != "preview"]
        ordered = sort_job_records(jobs.public_job(job) for job in records)
        if not any(key in request.query for key in ("page", "page_size", "q")):
            return web.json_response(ordered[:50])
        try:
            page = max(1, int(request.query.get("page", "1")))
            page_size = min(20, max(1, int(request.query.get("page_size", "20"))))
        except ValueError:
            raise web.HTTPBadRequest(text=json.dumps({"error": "頁碼格式錯誤。"}, ensure_ascii=False), content_type="application/json")
        return web.json_response(paginate_job_records(ordered, page, page_size, request.query.get("q", "")))

    async def list_shortfilm_jobs(request: web.Request) -> web.Response:
        try:
            project = shortfilms.get(request.match_info["project_id"])
            page = max(1, int(request.query.get("page", "1")))
            page_size = min(20, max(1, int(request.query.get("page_size", "20"))))
            ordered = sort_job_records(
                job for job in project_job_records(project, jobs.jobs.values())
                if not job.get("hidden")
            )
            return web.json_response(
                paginate_job_records(ordered, page, page_size, request.query.get("q", ""))
            )
        except ShortFilmError as error:
            return json_response_error(error, 404)
        except ValueError:
            return json_response_error(ShortFilmError("頁碼格式錯誤。"), 400)

    async def job_options(_: web.Request) -> web.Response:
        ordered = sort_job_records(job for job in jobs.jobs.values() if not job.get("hidden"))
        return web.json_response([
            job for job in ordered if job.get("status") == "completed" and job.get("output")
            and job.get("freevideo_stage") != "preview"
        ])

    async def get_job(request: web.Request) -> web.Response:
        job = jobs.jobs.get(request.match_info["job_id"])
        if not job:
            return json_response_error(RequestError("找不到工作。"), 404)
        return web.json_response(jobs.public_job(job))

    async def cancel_job(request: web.Request) -> web.Response:
        try:
            await jobs.cancel(request.match_info["job_id"])
            return web.json_response(jobs.public_job(jobs.jobs[request.match_info["job_id"]]))
        except RequestError as error:
            return json_response_error(error, 404)
        except QueueCancelError as error:
            return json_response_error(error, error.status)

    async def resume_job(request: web.Request) -> web.Response:
        try:
            raw = await request.json() if request.can_read_body else {}
            return web.json_response(await jobs.resume_batch(request.match_info["job_id"], raw), status=202)
        except (RequestError, OSError, json.JSONDecodeError) as error:
            return json_response_error(error, 409)

    async def refine_freevideo_job(request: web.Request) -> web.Response:
        try:
            if request.content_type != "application/json":
                raise RequestError("請確認這份預覽後再接續精修。")
            payload = await request.clone(client_max_size=4096).json()
            if not isinstance(payload, dict) or set(payload) != {"confirmed"} or payload["confirmed"] is not True:
                raise RequestError("請確認這份預覽後再接續精修。")
            return web.json_response(jobs.create_freevideo_refinement(request.match_info["job_id"]), status=202)
        except (RequestError, OSError, ValueError, TypeError) as error:
            return json_response_error(error, 409)

    async def approve_job_review(request: web.Request) -> web.Response:
        try:
            return web.json_response(await jobs.approve_replacement_review(request.match_info["job_id"], await request.json()), status=202)
        except (GenerationReviewError, RequestError, OSError, ValueError) as error:
            return json_response_error(error, 409)

    async def delete_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        if job_id not in jobs.jobs:
            return json_response_error(RequestError("找不到工作。"), 404)
        try:
            return web.json_response(jobs.delete_job(job_id))
        except RequestError as error:
            return json_response_error(error, 409)
        except OSError as error:
            return json_response_error(RuntimeError(f"刪除工作檔案失敗：{error}"), 500)

    async def rename_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        if job_id not in jobs.jobs:
            return json_response_error(RequestError("找不到工作。"), 404)
        try:
            payload = await request.json()
            jobs.update(job_id, name=clean_job_name(payload.get("name")))
            return web.json_response(jobs.public_job(jobs.jobs[job_id]))
        except (RequestError, json.JSONDecodeError) as error:
            return json_response_error(error)

    async def favorite_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        if job_id not in jobs.jobs:
            return json_response_error(RequestError("找不到工作。"), 404)
        try:
            payload = await request.json()
            if not isinstance(payload.get("favorite"), bool):
                raise RequestError("我的最愛狀態格式錯誤。")
            jobs.update(job_id, favorite=payload["favorite"])
            return web.json_response(jobs.public_job(jobs.jobs[job_id]))
        except (RequestError, json.JSONDecodeError) as error:
            return json_response_error(error)

    async def job_recipe(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        job = jobs.jobs.get(job_id)
        if not job:
            return json_response_error(RequestError("找不到工作。"), 404)
        request_path = JOB_DIR / f"{job_id}.request.json"
        if not request_path.exists():
            return json_response_error(RequestError("這筆舊工作沒有保存可套用的生成設定。"), 404)
        try:
            raw_request = json.loads(request_path.read_text(encoding="utf-8"))
            prompt_path = JOB_DIR / f"{job_id}.prompt.txt"
            staged_recipe = {}
            if job.get("freevideo_stage"):
                frozen = jobs._load_compiled(job, raw_request)
                compiled_prompt = frozen.prompt
                staged_recipe = {"freevideo_mapping": frozen.mapping, "freevideo_seed": frozen.seed}
            elif prompt_path.exists():
                compiled_prompt = prompt_path.read_text(encoding="utf-8")
            else:
                compiled_prompt = jobs._load_compiled(job, raw_request).prompt
            recipe_assets: dict[str, Any] = {}
            missing_assets: list[str] = []
            for asset_id in sorted(request_asset_ids(raw_request)):
                try:
                    metadata = assets.metadata(asset_id)
                    asset_path = assets.path_for(asset_id)
                    if asset_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
                        with Image.open(asset_path) as image:
                            metadata["width"], metadata["height"] = image.size
                    if asset_id in {raw_request.get("first_image_asset_id"), raw_request.get("last_image_asset_id")}:
                        metadata["fit_mode"] = str(raw_request.get("keyframe_fit") or "contain")
                        metadata["background_mode"] = "chroma_green"
                    recipe_assets[asset_id] = {**metadata, "url": f"/api/assets/{asset_id}"}
                except (RequestError, OSError, json.JSONDecodeError):
                    missing_assets.append(asset_id)
            return web.json_response({
                "job": jobs.public_job(job),
                "request": raw_request,
                "compiled_prompt": compiled_prompt,
                "assets": recipe_assets,
                "missing_assets": missing_assets,
                **staged_recipe,
            })
        except (RequestError, OSError, json.JSONDecodeError) as error:
            return json_response_error(error)

    async def job_video(request: web.Request) -> web.Response:
        job = jobs.jobs.get(request.match_info["job_id"])
        if not job or (not job.get("output") and not jobs.local_output_path(job)):
            return json_response_error(RequestError("影片尚未完成。"), 404)
        try:
            original_requested = request.query.get("original") == "1"
            cached = jobs.local_output_path(job, "original_local_output") if original_requested else None
            cached = cached or jobs.local_output_path(job)
            if cached:
                content = await asyncio.to_thread(cached.read_bytes)
                content_type = mimetypes.guess_type(cached.name)[0] or "video/mp4"
            else:
                kwargs = {"prompt_id": job["prompt_id"]} if job.get("freevideo_stage") else {}
                content, content_type = await comfy.fetch_output(job["output"], **kwargs)
            headers = {}
            if request.query.get("download") == "1":
                stored_filename = Path(job.get("download_name") or job["output"]["filename"]).name
                suffix = Path(stored_filename).suffix or ".mp4"
                if original_requested and job.get("original_local_output"):
                    filename = f"{output_filename_stem(job.get('name'))}_原始版{suffix}"
                elif job.get("retimed"):
                    filename = stored_filename
                else:
                    filename = f"{output_filename_stem(job.get('name'))}{suffix}" if job.get("name") else stored_filename
                headers["Content-Disposition"] = (
                    f'attachment; filename="video{suffix}"; filename*=UTF-8\'\'{quote(filename, safe="")}'
                )
            return web.Response(body=content, content_type=content_type, headers=headers)
        except Exception as error:
            return json_response_error(error, 502)

    async def job_frames(request: web.Request) -> web.StreamResponse:
        job = jobs.jobs.get(request.match_info["job_id"])
        sequence = job.get("frame_sequence") if job else None
        if not job or not isinstance(sequence, dict) or not sequence.get("filename"):
            return json_response_error(RequestError("這筆工作尚未匯出連續圖。"), 404)
        output_root = OUTPUT_DIR.resolve()
        path = (output_root / Path(str(sequence["filename"])).name).resolve()
        if path.parent != output_root or not path.is_file():
            return json_response_error(RequestError("連續圖壓縮檔不存在。"), 404)
        filename = f"{output_filename_stem(job.get('name'))}_連續圖.zip"
        headers = {
            "Content-Disposition": (
                f'attachment; filename="frames.zip"; filename*=UTF-8\'\'{quote(filename, safe="")}'
            )
        }
        return web.FileResponse(path, headers=headers)

    async def job_preview(request: web.Request) -> web.Response:
        job = jobs.jobs.get(request.match_info["job_id"])
        preview_path = JOB_DIR / f"{request.match_info['job_id']}.preview"
        if not job or not job.get("preview_version") or not preview_path.exists():
            return json_response_error(RequestError("尚無生成中預覽。"), 404)
        try:
            content = await asyncio.to_thread(preview_path.read_bytes)
            return web.Response(
                body=content,
                content_type=job.get("preview_mime") or "image/jpeg",
                headers={"Cache-Control": "no-store"},
            )
        except OSError as error:
            return json_response_error(error, 404)

    async def music_status(_: web.Request) -> web.Response:
        result = await music_installer.status_for_current_engine()
        result["engine_ready"] = await comfy.is_ready()
        result["connection_mode"] = comfy.mode
        return web.json_response(result)

    async def install_music_models(_: web.Request) -> web.Response:
        try:
            return web.json_response(await music_installer.start(), status=202)
        except Music3Error as error:
            return json_response_error(error, 409)

    async def cancel_music_install(_: web.Request) -> web.Response:
        return web.json_response(await music_installer.cancel())

    async def list_music_jobs(request: web.Request) -> web.Response:
        try:
            page = max(1, int(request.query.get("page", "1")))
            page_size = min(20, max(1, int(request.query.get("page_size", "20"))))
        except ValueError:
            return json_response_error(Music3Error("頁碼格式錯誤。"))
        result = music_jobs.list_page(page, page_size)
        focus = request.query.get("focus", "")
        if re.fullmatch(r"[a-f0-9]{32}", focus) and not any(item["id"] == focus for item in result["items"]):
            for candidate_page in range(1, result["total_pages"] + 1):
                candidate = music_jobs.list_page(candidate_page, page_size)
                if any(item["id"] == focus for item in candidate["items"]):
                    result = candidate
                    break
        return web.json_response(result)

    async def create_music_job(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            return web.json_response(music_jobs.create(payload), status=202)
        except (Music3Error, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def cancel_music_job(request: web.Request) -> web.Response:
        try:
            return web.json_response(await music_jobs.cancel(request.match_info["job_id"]))
        except Music3Error as error:
            return json_response_error(error, 404)
        except QueueCancelError as error:
            return json_response_error(error, error.status)

    async def resume_music_job(request: web.Request) -> web.Response:
        try:
            return web.json_response(music_jobs.resume(request.match_info["job_id"]), status=202)
        except (Music3Error, OSError, json.JSONDecodeError) as error:
            return json_response_error(error, 409)

    async def rename_music_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        if job_id not in music_jobs.jobs:
            return json_response_error(Music3Error("找不到音樂工作。"), 404)
        try:
            payload = await request.json()
            music_jobs.update(job_id, name=clean_music_name(payload.get("name")))
            return web.json_response(music_jobs.jobs[job_id])
        except (Music3Error, json.JSONDecodeError) as error:
            return json_response_error(error)

    async def favorite_music_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        if job_id not in music_jobs.jobs:
            return json_response_error(Music3Error("找不到音樂工作。"), 404)
        try:
            payload = await request.json()
            if not isinstance(payload.get("favorite"), bool):
                raise Music3Error("我的最愛狀態格式錯誤。")
            music_jobs.update(job_id, favorite=payload["favorite"])
            return web.json_response(music_jobs.jobs[job_id])
        except (Music3Error, json.JSONDecodeError) as error:
            return json_response_error(error)

    async def music_audio(request: web.Request) -> web.Response:
        job = music_jobs.jobs.get(request.match_info["job_id"])
        path = music_jobs.local_output_path(job or {})
        if not job or not path:
            return json_response_error(Music3Error("音樂尚未完成或檔案不存在。"), 404)
        headers = {}
        if request.query.get("download") == "1":
            suffix = path.suffix or ".mp3"
            download_name = f"{music_filename_stem(job.get('name'))}{suffix}"
            headers["Content-Disposition"] = (
                f'attachment; filename="music{suffix}"; filename*=UTF-8\'\'{quote(download_name, safe="")}'
            )
        return web.FileResponse(path, headers=headers)

    async def voice_status(_: web.Request) -> web.Response:
        return web.json_response(await voice_jobs.public_status(), headers={"Cache-Control": "no-store"})

    async def install_voice_model(request: web.Request) -> web.Response:
        try:
            if comfy.mode == "remote":
                raise VoiceError("遠端語音模型由 GPU 主機管理者安裝；同事端不需安裝語音環境或模型。")
            payload = await request.json()
            if not isinstance(payload, dict):
                raise VoiceError("語音模型安裝設定格式錯誤。")
            return web.json_response(await voice_installer.start(str(payload.get("model_id") or payload.get("mode") or "custom")), status=202)
        except (VoiceError, json.JSONDecodeError) as error:
            return json_response_error(error, 409)

    async def cancel_voice_install(_: web.Request) -> web.Response:
        if comfy.mode == "remote":
            return json_response_error(VoiceError("請由 GPU 主機管理者管理語音模型安裝，同事端不能取消主機安裝。"), 409)
        return web.json_response(await voice_installer.cancel())

    async def list_voice_jobs(request: web.Request) -> web.Response:
        try:
            page = max(1, int(request.query.get("page", "1")))
            page_size = min(20, max(1, int(request.query.get("page_size", "20"))))
        except ValueError:
            return json_response_error(VoiceError("頁碼格式錯誤。"))
        result = voice_jobs.list_page(page, page_size)
        focus = request.query.get("focus", "")
        if re.fullmatch(r"[a-f0-9]{32}", focus) and not any(item["id"] == focus for item in result["items"]):
            for candidate_page in range(1, result["total_pages"] + 1):
                candidate = voice_jobs.list_page(candidate_page, page_size)
                if any(item["id"] == focus for item in candidate["items"]):
                    result = candidate
                    break
        return web.json_response(result)

    async def create_voice_job(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            return web.json_response(voice_jobs.create(payload), status=202)
        except (VoiceError, json.JSONDecodeError, OSError, ValueError) as error:
            return json_response_error(error)

    async def cancel_voice_job(request: web.Request) -> web.Response:
        try:
            return web.json_response(await voice_jobs.cancel(request.match_info["job_id"]))
        except VoiceError as error:
            return json_response_error(error, 404)

    async def resume_voice_job(request: web.Request) -> web.Response:
        try:
            return web.json_response(voice_jobs.resume(request.match_info["job_id"]), status=202)
        except (VoiceError, OSError, json.JSONDecodeError) as error:
            return json_response_error(error, 409)

    async def rename_voice_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        if job_id not in voice_jobs.jobs:
            return json_response_error(VoiceError("找不到語音工作。"), 404)
        try:
            payload = await request.json()
            voice_jobs.update(job_id, name=clean_voice_name(payload.get("name")))
            return web.json_response(voice_jobs.jobs[job_id])
        except (VoiceError, json.JSONDecodeError) as error:
            return json_response_error(error)

    async def favorite_voice_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        if job_id not in voice_jobs.jobs:
            return json_response_error(VoiceError("找不到語音工作。"), 404)
        try:
            payload = await request.json()
            if not isinstance(payload.get("favorite"), bool):
                raise VoiceError("我的最愛狀態格式錯誤。")
            voice_jobs.update(job_id, favorite=payload["favorite"])
            return web.json_response(voice_jobs.jobs[job_id])
        except (VoiceError, json.JSONDecodeError) as error:
            return json_response_error(error)

    async def voice_audio(request: web.Request) -> web.Response:
        job = voice_jobs.jobs.get(request.match_info["job_id"])
        path = voice_jobs.local_output_path(job or {})
        if not job or not path:
            return json_response_error(VoiceError("語音尚未完成或檔案不存在。"), 404)
        headers = {}
        if request.query.get("download") == "1":
            download_name = f"{voice_filename_stem(job.get('name'))}.wav"
            headers["Content-Disposition"] = (
                f'attachment; filename="voice.wav"; filename*=UTF-8\'\'{quote(download_name, safe="")}'
            )
        return web.FileResponse(path, headers=headers)

    def require_gateway_admin() -> None:
        if settings.current.studio_role != "host":
            raise web.HTTPForbidden(
                text=json.dumps({"error": "此 H3 Studio 是一般使用者工作站，沒有共享引擎管理權限。"}, ensure_ascii=False),
                content_type="application/json",
            )

    async def gateway_status(_: web.Request) -> web.Response:
        require_gateway_admin()
        return web.json_response(gateway.public_status())

    async def update_gateway_settings(request: web.Request) -> web.Response:
        require_gateway_admin()
        try:
            payload = await request.json()
            return web.json_response(await gateway.apply_settings(payload.get("enabled") is True, payload.get("port", 8190)))
        except (GatewayError, OSError, json.JSONDecodeError) as error:
            return json_response_error(error, 409)

    async def create_gateway_user(request: web.Request) -> web.Response:
        require_gateway_admin()
        try:
            payload = await request.json()
            user, token = gateway.store.create_user(payload.get("name"))
            return web.json_response({"user": user, "token": token}, status=201)
        except (GatewayError, OSError, json.JSONDecodeError) as error:
            return json_response_error(error)

    async def rotate_gateway_user(request: web.Request) -> web.Response:
        require_gateway_admin()
        try:
            user, token = gateway.store.rotate_user(request.match_info["user_id"])
            return web.json_response({"user": user, "token": token})
        except (GatewayError, OSError) as error:
            return json_response_error(error, 404)

    async def set_gateway_user_enabled(request: web.Request) -> web.Response:
        require_gateway_admin()
        try:
            payload = await request.json()
            if not isinstance(payload.get("enabled"), bool):
                raise GatewayError("使用者啟用狀態格式錯誤。")
            return web.json_response(
                gateway.store.set_user_enabled(request.match_info["user_id"], payload["enabled"])
            )
        except (GatewayError, OSError, json.JSONDecodeError) as error:
            return json_response_error(error, 404)

    app.router.add_get("/", index)
    app.router.add_get("/api/studio/version", studio_version)
    app.router.add_get("/api/status", status)
    app.router.add_get("/api/queue", queue_status)
    app.router.add_get("/api/face-repair/status", face_repair_status)
    app.router.add_post("/api/jobs/{job_id}/face-repair", repair_face)
    app.router.add_get("/api/loras", lora_catalog)
    app.router.add_get("/api/connection", connection)
    app.router.add_post("/api/connection", update_connection)
    app.router.add_post("/api/connection/test", test_connection)
    app.router.add_get("/api/engine-installer/preflight", engine_installer_preflight)
    app.router.add_get("/api/engine-installer/status", engine_installer_status)
    app.router.add_post("/api/engine-installer/start", start_engine_installer)
    app.router.add_post("/api/engine-installer/cancel", cancel_engine_installer)
    app.router.add_get("/api/model-updates", model_update_status)
    app.router.add_post("/api/model-updates/start", start_model_update)
    app.router.add_post("/api/model-updates/cancel", cancel_model_update)
    app.router.add_post("/api/model-updates/preference", set_model_update_preference)
    app.router.add_post("/api/comfy/start", start_comfy)
    app.router.add_post("/api/assets", upload)
    app.router.add_post("/api/replacement/prepare", prepare_replacement)
    app.router.add_post("/api/keyframes/prepare", prepare_keyframe)
    app.router.add_post("/api/continuation/prepare", prepare_continuation)
    app.router.add_post("/api/symbol/prepare", prepare_symbol)
    app.router.add_get("/api/assets/{asset_id}", asset)
    app.router.add_get("/api/shortfilms", list_shortfilms)
    app.router.add_get("/api/shortfilm-storage", shortfilm_storage_status)
    app.router.add_post("/api/shortfilms", create_shortfilm)
    app.router.add_get("/api/shortfilms/{project_id}", get_shortfilm)
    app.router.add_put("/api/shortfilms/{project_id}", update_shortfilm)
    app.router.add_delete("/api/shortfilms/{project_id}", delete_shortfilm)
    app.router.add_post("/api/shortfilms/{project_id}/shots/{shot_id}/compile", compile_shortfilm_shot)
    app.router.add_get("/api/shortfilm-batches", list_shortfilm_batches)
    app.router.add_post("/api/shortfilms/{project_id}/batch", start_shortfilm_batch)
    app.router.add_post("/api/shortfilm-batches/{batch_id}/{action:cancel|resume|approve}", control_shortfilm_batch)
    app.router.add_post("/api/shortfilms/{project_id}/segments", append_shortfilm_segments)
    app.router.add_get("/api/shortfilms/{project_id}/jobs", list_shortfilm_jobs)
    app.router.add_post("/api/compile", compile_api)
    app.router.add_post("/api/render", render)
    app.router.add_get("/api/jobs", list_jobs)
    app.router.add_get("/api/jobs/options", job_options)
    app.router.add_get("/api/jobs/{job_id}", get_job)
    app.router.add_delete("/api/jobs/{job_id}", delete_job)
    app.router.add_post("/api/jobs/{job_id}/cancel", cancel_job)
    app.router.add_post("/api/jobs/{job_id}/resume", resume_job)
    app.router.add_post("/api/jobs/{job_id}/refine", refine_freevideo_job)
    app.router.add_post("/api/jobs/{job_id}/approve", approve_job_review)
    app.router.add_post("/api/jobs/{job_id}/rename", rename_job)
    app.router.add_post("/api/jobs/{job_id}/favorite", favorite_job)
    app.router.add_get("/api/jobs/{job_id}/recipe", job_recipe)
    app.router.add_get("/api/jobs/{job_id}/preview", job_preview)
    app.router.add_get("/api/jobs/{job_id}/video", job_video)
    app.router.add_get("/api/jobs/{job_id}/frames", job_frames)
    app.router.add_get("/api/music/status", music_status)
    app.router.add_post("/api/music/install", install_music_models)
    app.router.add_post("/api/music/install/cancel", cancel_music_install)
    app.router.add_get("/api/music/jobs", list_music_jobs)
    app.router.add_post("/api/music/jobs", create_music_job)
    app.router.add_post("/api/music/jobs/{job_id}/cancel", cancel_music_job)
    app.router.add_post("/api/music/jobs/{job_id}/resume", resume_music_job)
    app.router.add_post("/api/music/jobs/{job_id}/rename", rename_music_job)
    app.router.add_post("/api/music/jobs/{job_id}/favorite", favorite_music_job)
    app.router.add_get("/api/music/jobs/{job_id}/audio", music_audio)
    app.router.add_get("/api/voice/status", voice_status)
    app.router.add_post("/api/voice/install", install_voice_model)
    app.router.add_post("/api/voice/install/cancel", cancel_voice_install)
    app.router.add_get("/api/voice/jobs", list_voice_jobs)
    app.router.add_post("/api/voice/jobs", create_voice_job)
    app.router.add_post("/api/voice/jobs/{job_id}/cancel", cancel_voice_job)
    app.router.add_post("/api/voice/jobs/{job_id}/resume", resume_voice_job)
    app.router.add_post("/api/voice/jobs/{job_id}/rename", rename_voice_job)
    app.router.add_post("/api/voice/jobs/{job_id}/favorite", favorite_voice_job)
    app.router.add_get("/api/voice/jobs/{job_id}/audio", voice_audio)
    app.router.add_get("/api/gateway/status", gateway_status)
    app.router.add_post("/api/gateway/settings", update_gateway_settings)
    app.router.add_post("/api/gateway/users", create_gateway_user)
    app.router.add_post("/api/gateway/users/{user_id}/rotate", rotate_gateway_user)
    app.router.add_post("/api/gateway/users/{user_id}/enabled", set_gateway_user_enabled)
    app.router.add_static("/static", STATIC_DIR)

    async def auto_start_engine(_: web.Application) -> None:
        supervised_recovery = os.environ.get("H3_STUDIO_SUPERVISED_RECOVERY") == "1"
        async def start_in_background() -> None:
            try:
                if not supervised_recovery and comfy.can_start:
                    await comfy.ensure_running()
                if supervised_recovery:
                    jobs.resume_recoverable_jobs(existing_prompts_only=True)
                else:
                    jobs.resume_recoverable_jobs()
                await jobs.backfill_completed_timings()
            except Exception as error:
                print(f"ComfyUI 自動啟動失敗：{error}", flush=True)

        app["comfy_autostart_task"] = asyncio.create_task(start_in_background())

    async def auto_start_gateway(_: web.Application) -> None:
        if settings.current.studio_role == "host":
            await gateway.start_if_enabled()

    async def cleanup_gateway(_: web.Application) -> None:
        await gateway.stop()

    async def cleanup_voice(_: web.Application) -> None:
        await sfx_jobs.shutdown()
        await voice_jobs.shutdown()
        await voice_installer.shutdown()

    async def start_scriptwriting(_: web.Application) -> None:
        # Serving Ollama alone allocates no model memory. Installation is explicit.
        async def start_in_background() -> None:
            try:
                await asyncio.to_thread(start_scriptwriting_server)
            except (OSError, RuntimeError) as error:
                print(f"劇本引擎啟動失敗：{error}", flush=True)
        app["scriptwriting_start_task"] = asyncio.create_task(start_in_background())

    async def cleanup_scriptwriting_start(_: web.Application) -> None:
        task = app.get("scriptwriting_start_task")
        if task:
            await task

    async def cleanup_shortfilm_batches(_: web.Application) -> None:
        await shortfilm_batches.shutdown()

    app.on_startup.append(auto_start_engine)
    app.on_startup.append(auto_start_gateway)
    app.on_startup.append(start_scriptwriting)
    app.on_cleanup.append(cleanup_gateway)
    app.on_cleanup.append(cleanup_voice)
    app.on_cleanup.append(cleanup_scriptwriting_start)
    app.on_cleanup.append(cleanup_shortfilm_batches)
    return app


async def open_browser(port: int, path: str = "") -> None:
    url = f"http://127.0.0.1:{port}{path}"
    # Startup callbacks run before aiohttp serves requests. Wait in a background
    # task so the first browser tab opens only once the page can respond.
    for _ in range(20):
        if await asyncio.to_thread(probe_studio, port, timeout=0.5):
            webbrowser.open(url)
            return
        await asyncio.sleep(0.25)
    print(f"Studio is starting. Open {url} once startup finishes.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="MiniMax H3 Studio")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--auto-port", action="store_true", help="Reuse a responding Studio or select a free local port")
    parser.add_argument("--open-editor", action="store_true", help="Open the video editor instead of the home page")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    try:
        launch = plan_startup(args.port, auto_port=args.auto_port, lock_file=DATA_DIR / ".studio-startup.lock",
                              required_editor_capabilities=("position_keyframes", "speed_curves", "overlay_tracks", "text_style", "generated_video_thumbnails", "clip_animations", "clip_transitions", "text_fonts", "text_idle_animations", "transition_effects", "reference_transitions", "color_adjustments"))
        if launch.existing:
            verify_running_studio(launch.port)
    except (ValueError, RuntimeError) as error:
        print(f"[ERROR] {error}", flush=True)
        raise SystemExit(1) from error
    path = "/editor" if args.open_editor else ""
    url = f"http://127.0.0.1:{launch.port}{path}"
    if launch.existing:
        print(f"MiniMax H3 Studio is already responding: {url}", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        return
    print(f"Starting MiniMax H3 Studio: {url}", flush=True)
    if launch.port != args.port:
        print(f"Port {args.port} is unavailable; using {launch.port}. Saved data is unchanged.", flush=True)
    try:
        app = create_app()
        if not args.no_browser:
            async def schedule_browser(application: web.Application) -> None:
                application["browser_open_task"] = asyncio.create_task(open_browser(launch.port, path))

            async def cleanup_browser(application: web.Application) -> None:
                task = application.get("browser_open_task")
                if task is not None:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

            app.on_startup.append(schedule_browser)
            app.on_cleanup.append(cleanup_browser)
        from studio_event_loop import new_studio_event_loop

        web.run_app(app, sock=launch.sock, loop=new_studio_event_loop(),
                    print=lambda message: print(message, flush=True))
    finally:
        if getattr(launch, "lock", None) is not None:
            launch.lock.close()
        if launch.sock is not None:
            launch.sock.close()


if __name__ == "__main__":
    main()
