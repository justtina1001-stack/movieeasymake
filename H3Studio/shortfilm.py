from __future__ import annotations

import json
import os
import re
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from custom_loras import normalize_loras
from dialogue import format_dialogue
from h3_prompt_format import number_speakers
from domain import FL_ONLY_QUALITY_MODES, REF_ONLY_QUALITY_MODES, QUALITY_MODES
from video_models import (DMAD_H3_STEPS, DMAD_H3_UNSUPPORTED_MODE,
                          VIDEO_MODEL_DMAD, VIDEO_MODEL_FAST, VIDEO_MODEL_PIKA, VIDEO_MODEL_REF_PATCH,
                          FIXED_RECIPE_MODELS, normalize_video_model, normalize_freevideo_quality)


SAFE_ID = re.compile(r"^[a-f0-9]{32}$")
ASPECT_RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4", "21:9"}
ASSET_TYPES = {"character", "creature", "object", "background", "style", "motion", "effect"}
FORMATS = {"narrative", "dialogue", "commercial", "montage"}
SHOT_SIZES = {
    "wide": "wide establishing shot",
    "full": "full shot",
    "medium": "medium shot",
    "close": "close-up",
    "extreme_close": "extreme close-up",
    "pov": "point-of-view shot",
}
CAMERAS = {
    "static": "The camera remains in a stable Static Shot.",
    "push_in": "The camera pushes in with small amplitude at slow speed.",
    "pull_out": "The camera pulls out with small amplitude at slow speed.",
    "pan_left": "The camera pans left smoothly at slow speed.",
    "pan_right": "The camera pans right smoothly at slow speed.",
    "tracking": "The camera uses a smooth Tracking Shot that keeps the main subject readable.",
    "handheld": "The camera uses restrained handheld motion with small amplitude and natural weight.",
    "custom": "",
}
FORMAT_LABELS = {
    "narrative": "narrative short film",
    "dialogue": "character dialogue scene",
    "commercial": "cinematic promotional short",
    "montage": "visual montage",
}


class ShortFilmError(ValueError):
    pass


class ShortFilmConflictError(ShortFilmError):
    def __init__(self, current_revision: int):
        self.current_revision = current_revision
        super().__init__("此短片已在其他視窗或工作流程更新。您的草稿已保留，請重新載入並確認差異後再儲存。")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: Any, *, limit: int = 4000) -> str:
    result = str(value or "").strip()
    return result[:limit]


def _bounded_number(value: Any, default: float, minimum: float, maximum: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    return min(maximum, max(minimum, number))


def _id(value: Any = None) -> str:
    candidate = _text(value, limit=32).lower()
    return candidate if SAFE_ID.fullmatch(candidate) else uuid.uuid4().hex


def _asset_id(value: Any) -> str | None:
    candidate = _text(value, limit=32).lower()
    return candidate if SAFE_ID.fullmatch(candidate) else None


def new_project(title: Any = "未命名短片") -> dict[str, Any]:
    now = utc_now()
    return {
        "id": uuid.uuid4().hex,
        "revision": 0,
        "title": _text(title, limit=80) or "未命名短片",
        "format": "narrative",
        "aspect_ratio": "16:9",
        "megapixels": 0.4,
        "quality_mode": "native",
        "video_vae": "auto",
        "memory_optimization": False,
        "export_frames": False,
        "target_duration": 30.0,
        "style": "cinematic visual storytelling, coherent lighting, stable character identity",
        "synopsis": "",
        "assets": [],
        "scenes": [],
        "created_at": now,
        "updated_at": now,
    }


def new_asset(asset_type: str = "character", alias: str = "角色") -> dict[str, Any]:
    safe_type = asset_type if asset_type in ASSET_TYPES else "character"
    return {
        "id": uuid.uuid4().hex,
        "alias": _text(alias, limit=60) or "未命名素材",
        "type": safe_type,
        "description": "",
        "image_asset_ids": [],
        "audio_asset_id": None,
        "voice_mode": "timbre",
    }


def new_scene(index: int = 1) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex,
        "title": f"場次 {index}",
        "location": "",
        "time_of_day": "",
        "description": "",
        "shots": [],
    }


def new_shot(index: int = 1) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex,
        "title": f"鏡頭 {index}",
        "duration": 5.0,
        "retime_duration": None,
        "shot_size": "medium",
        "camera": "static",
        "camera_detail": "",
        "action": "",
        "ending": "The subjects settle into a readable final pose and the final composition remains stable.",
        "speaker_alias": "",
        "dialogue_language": "Chinese",
        "dialogue": "",
        "sound": "Natural room tone and synchronized physical action sounds.",
        "music": "N/A",
        "asset_ids": [],
        "storyboard_asset_id": None,
        "continue_previous": False,
        "continuation_asset_id": None,
        "continuation_job_id": None,
        "seed": 1,
        "job_id": None,
        "status": "draft",
    }


def _validate_project_text(raw: dict[str, Any], existing: dict[str, Any] | None = None) -> None:
    """Reject new overlong text; let unchanged historical text survive unrelated edits."""
    def check(item: dict[str, Any], prior: dict[str, Any], specs: dict[str, tuple[int, str]], prefix: str = "") -> None:
        for key, (limit, label) in specs.items():
            value = str(item.get(key) or "").strip()
            if len(value) > limit and value != str(prior.get(key) or "").strip():
                raise ShortFilmError(f"{prefix}{label}目前 {len(value)} 字，超過 {limit} 字上限。請縮短後再儲存；原文不會被截斷。")

    prior = existing or {}
    check(raw, prior, {"title": (80, "專案名稱"), "style": (1000, "統一風格"), "synopsis": (5000, "故事大綱")})
    prior_assets = {item.get("id"): item for item in prior.get("assets", []) if isinstance(item, dict)}
    for item in raw.get("assets") or []:
        if isinstance(item, dict):
            check(item, prior_assets.get(item.get("id"), {}), {"alias": (60, "素材代號"), "description": (1200, "素材描述")})
    prior_scenes = {item.get("id"): item for item in prior.get("scenes", []) if isinstance(item, dict)}
    for index, scene in enumerate(raw.get("scenes") or []):
        if not isinstance(scene, dict):
            continue
        old_scene = prior_scenes.get(scene.get("id"), {})
        check(scene, old_scene, {"title": (80, "名稱"), "location": (200, "地點"), "time_of_day": (120, "時間"), "description": (1800, "描述")}, f"場次 {index + 1}：")
        prior_shots = {item.get("id"): item for item in old_scene.get("shots", []) if isinstance(item, dict)}
        for shot_index, shot in enumerate(scene.get("shots") or []):
            if isinstance(shot, dict):
                check(shot, prior_shots.get(shot.get("id"), {}), {
                    "title": (80, "名稱"), "camera_detail": (800, "運鏡補充"), "action": (5000, "畫面與動作"),
                    "ending": (1200, "結束狀態"), "speaker_alias": (60, "說話角色"), "dialogue_language": (40, "台詞語言"),
                    "dialogue": (1800, "台詞"), "sound": (1200, "環境聲"), "music": (1200, "配樂"),
                }, f"場次 {index + 1} 鏡頭 {shot_index + 1}：")
    draft = raw.get("segment_draft")
    if isinstance(draft, dict):
        old_draft = prior.get("segment_draft") or {}
        old_prompts = old_draft.get("prompts") or []
        for index, prompt in enumerate(draft.get("prompts") or []):
            check({"prompt": prompt}, {"prompt": old_prompts[index] if index < len(old_prompts) else ""}, {"prompt": (5000, f"第 {index + 1} 段分鏡詞")})


def normalize_project(
    raw: Any, *, existing_id: str | None = None,
    existing: dict[str, Any] | None = None, allow_legacy_text: bool = False,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ShortFilmError("短片專案格式錯誤。")
    if not allow_legacy_text:
        _validate_project_text(raw, existing)
    # Limits are validated above. Loading legacy data must never shorten its words.
    def text(value: Any, *, limit: int = 4000) -> str:
        return str(value or "").strip()

    base = new_project(raw.get("title"))
    base["id"] = existing_id or _id(raw.get("id"))
    base["title"] = text(raw.get("title")) or "未命名短片"
    revision = raw.get("revision", 0)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ShortFilmError("短片專案版本格式錯誤。")
    base["revision"] = revision
    base["format"] = raw.get("format") if raw.get("format") in FORMATS else "narrative"
    base["aspect_ratio"] = raw.get("aspect_ratio") if raw.get("aspect_ratio") in ASPECT_RATIOS else "16:9"
    base["megapixels"] = _bounded_number(raw.get("megapixels"), 0.4, 0.2, 1.0)
    if "video_model" in raw or existing and "video_model" in existing:
        try:
            base["video_model"] = normalize_video_model(raw.get("video_model", (existing or {}).get("video_model")))
        except ValueError as error:
            raise ShortFilmError(str(error)) from error
    if "freevideo_quality" in raw or "freevideo_quality" in (existing or {}) or base.get("video_model") == "freevideo_vdn_h3":
        try:
            base["freevideo_quality"] = normalize_freevideo_quality(raw.get("freevideo_quality", (existing or {}).get("freevideo_quality")))
        except ValueError as error:
            raise ShortFilmError(str(error)) from error
    quality_mode = text(raw.get("quality_mode"), limit=40) or "native"
    base["quality_mode"] = quality_mode if quality_mode in QUALITY_MODES else "native"
    video_vae = text(raw.get("video_vae"), limit=10) or "auto"
    base["video_vae"] = video_vae if video_vae in {"auto", "int8", "fp16"} else "auto"
    base["memory_optimization"] = raw.get("memory_optimization") is True
    try:
        base["custom_loras"] = normalize_loras(raw.get("custom_loras"))
    except ValueError as error:
        raise ShortFilmError(str(error)) from error
    base["export_frames"] = raw.get("export_frames") is True
    base["target_duration"] = _bounded_number(raw.get("target_duration"), 30, 5, 3600)
    base["style"] = text(raw.get("style"), limit=1000)
    base["synopsis"] = text(raw.get("synopsis"), limit=5000)
    base["created_at"] = text(raw.get("created_at"), limit=80) or base["created_at"]
    base["updated_at"] = utc_now()

    assets: list[dict[str, Any]] = []
    aliases: set[str] = set()
    for item in list(raw.get("assets") or [])[:64]:
        if not isinstance(item, dict):
            continue
        alias = text(item.get("alias"), limit=60) or "未命名素材"
        key = alias.casefold()
        if key in aliases:
            raise ShortFilmError(f"素材名稱代號「{alias}」重複。")
        aliases.add(key)
        image_ids = []
        for value in list(item.get("image_asset_ids") or [])[:9]:
            if (asset_id := _asset_id(value)) and asset_id not in image_ids:
                image_ids.append(asset_id)
        assets.append({
            "id": _id(item.get("id")),
            "alias": alias,
            "type": item.get("type") if item.get("type") in ASSET_TYPES else "character",
            "description": text(item.get("description"), limit=1200),
            "image_asset_ids": image_ids,
            "audio_asset_id": _asset_id(item.get("audio_asset_id")),
            "voice_mode": "reuse" if item.get("voice_mode") == "reuse" else "timbre",
        })
    base["assets"] = assets
    valid_asset_ids = {item["id"] for item in assets}
    draft = raw.get("segment_draft")
    if isinstance(draft, dict):
        base["segment_draft"] = {
            "duration": draft.get("duration") if draft.get("duration") in (5, 10, 15) else 5,
            "target_duration": _bounded_number(draft.get("target_duration"), 60, 5, 3600),
            "prompts": [text(value, limit=5000) for value in (draft.get("prompts") or [])[:500]],
            "asset_ids": list(dict.fromkeys(value for value in (draft.get("asset_ids") or []) if value in valid_asset_ids)),
        }

    scenes: list[dict[str, Any]] = []
    shot_count = 0
    for scene_raw in list(raw.get("scenes") or [])[:100]:
        if not isinstance(scene_raw, dict):
            continue
        scene = {
            "id": _id(scene_raw.get("id")),
            "title": text(scene_raw.get("title"), limit=80) or f"場次 {len(scenes) + 1}",
            "location": text(scene_raw.get("location"), limit=200),
            "time_of_day": text(scene_raw.get("time_of_day"), limit=120),
            "description": text(scene_raw.get("description"), limit=1800),
            "shots": [],
        }
        for shot_raw in list(scene_raw.get("shots") or []):
            if shot_count >= 500 or not isinstance(shot_raw, dict):
                break
            selected_ids = [value for value in list(shot_raw.get("asset_ids") or []) if value in valid_asset_ids]
            shot = new_shot(shot_count + 1)
            shot.update({
                "id": _id(shot_raw.get("id")),
                "title": text(shot_raw.get("title"), limit=80) or shot["title"],
                "duration": _bounded_number(shot_raw.get("duration"), 5, 5, 15),
                "retime_duration": (
                    _bounded_number(shot_raw.get("retime_duration"), 5, 0.5, 60)
                    if shot_raw.get("retime_duration") is not None
                    and shot_raw.get("retime_duration") != ""
                    and shot_raw.get("retime_duration") is not False
                    else None
                ),
                "shot_size": shot_raw.get("shot_size") if shot_raw.get("shot_size") in SHOT_SIZES else "medium",
                "camera": shot_raw.get("camera") if shot_raw.get("camera") in CAMERAS else "static",
                "camera_detail": text(shot_raw.get("camera_detail"), limit=800),
                "action": text(shot_raw.get("action"), limit=5000),
                "ending": text(shot_raw.get("ending"), limit=1200) or shot["ending"],
                "speaker_alias": text(shot_raw.get("speaker_alias"), limit=60),
                "dialogue_language": text(shot_raw.get("dialogue_language"), limit=40) or "Chinese",
                "dialogue": text(shot_raw.get("dialogue"), limit=1800),
                "sound": text(shot_raw.get("sound"), limit=1200) or shot["sound"],
                "music": text(shot_raw.get("music"), limit=1200) or "N/A",
                "asset_ids": list(dict.fromkeys(selected_ids)),
                "storyboard_asset_id": _asset_id(shot_raw.get("storyboard_asset_id")),
                "continue_previous": bool(shot_raw.get("continue_previous")),
                "continuation_asset_id": _asset_id(shot_raw.get("continuation_asset_id")),
                "continuation_job_id": _asset_id(shot_raw.get("continuation_job_id")),
                "seed": max(0, int(_bounded_number(shot_raw.get("seed"), 1, 0, 2**53 - 1))),
                "job_id": _asset_id(shot_raw.get("job_id")),
                "status": shot_raw.get("status") if shot_raw.get("status") in {
                    "draft", "preparing", "queued", "running", "completed", "failed", "cancelled", "interrupted",
                } else "draft",
            })
            scene["shots"].append(shot)
            shot_count += 1
        scenes.append(scene)
    base["scenes"] = scenes
    return base


def flatten_shots(project: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [(scene, shot) for scene in project.get("scenes", []) for shot in scene.get("shots", [])]


def _alias_is_mentioned(text: str, alias: str) -> bool:
    """Match a named asset in story text without confusing ASCII word fragments."""
    folded_text = text.casefold()
    folded_alias = alias.casefold().strip()
    if not folded_alias:
        return False
    if folded_alias.isascii():
        return bool(re.search(
            rf"(?<![a-z0-9_]){re.escape(folded_alias)}(?![a-z0-9_])",
            folded_text,
        ))
    return folded_alias in folded_text


def resolve_shot_asset_ids(
    project: dict[str, Any],
    scene: dict[str, Any],
    shot: dict[str, Any],
) -> list[str]:
    """Combine explicit selections with aliases named in this scene or shot."""
    explicit_ids = set(shot.get("asset_ids") or [])
    reference_text = "\n".join(_text(value) for value in (
        scene.get("location"),
        scene.get("time_of_day"),
        scene.get("description"),
        shot.get("camera_detail"),
        shot.get("action"),
        shot.get("ending"),
        shot.get("speaker_alias"),
        shot.get("dialogue"),
        shot.get("sound"),
        shot.get("music"),
    ) if value)
    return [
        asset["id"] for asset in project.get("assets", [])
        if asset["id"] in explicit_ids
        or _alias_is_mentioned(reference_text, asset.get("alias") or "")
    ]


def changed_reference_aliases(expected: Any, actual: Any) -> list[str]:
    """Return named references missing from or changed in a previous render request."""
    actual_by_alias = {
        _text(item.get("alias"), limit=60).casefold(): item
        for item in list(actual or [])
        if isinstance(item, dict) and _text(item.get("alias"), limit=60)
    }
    changed: list[str] = []
    for item in list(expected or []):
        if not isinstance(item, dict):
            continue
        alias = _text(item.get("alias"), limit=60)
        previous = actual_by_alias.get(alias.casefold())
        if not previous:
            changed.append(alias)
            continue
        expected_images = tuple(item.get("image_asset_ids") or [])
        previous_images = tuple(previous.get("image_asset_ids") or [])
        if (
            expected_images != previous_images
            or item.get("audio_asset_id") != previous.get("audio_asset_id")
            or item.get("voice_mode") != previous.get("voice_mode")
        ):
            changed.append(alias)
    return changed


def project_job_records(project: dict[str, Any], records: Any) -> list[dict[str, Any]]:
    """Keep current and historical render jobs belonging to one project."""
    project_id = str(project.get("id") or "")
    linked_job_ids = {
        str(shot.get("job_id") or "")
        for _, shot in flatten_shots(project)
        if shot.get("job_id")
    }
    return [
        job for job in records
        if str(job.get("shortfilm_project_id") or "") == project_id
        or str(job.get("id") or "") in linked_job_ids
    ]


def project_warnings(project: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    shots = flatten_shots(project)
    total = sum(float(shot.get("retime_duration") or shot.get("duration") or 0) for _, shot in shots)
    target = float(project.get("target_duration") or 0)
    if not shots:
        warnings.append("尚未建立任何分鏡鏡頭。")
    elif abs(total - target) > 1.0:
        warnings.append(f"分鏡合計（成品節奏）{total:.1f} 秒，與目標 {target:.1f} 秒相差 {abs(total - target):.1f} 秒。")
    aliases = {asset["alias"] for asset in project.get("assets", [])}
    asset_lookup = {asset["id"]: asset for asset in project.get("assets", [])}
    for shot_index, (scene, shot) in enumerate(shots):
        label = f"{scene['title']}／{shot['title']}"
        if not shot.get("action"):
            warnings.append(f"{label} 尚未填寫可見動作。")
        speaker = shot.get("speaker_alias")
        if shot.get("dialogue") and not speaker:
            warnings.append(f"{label} 有台詞但尚未指定說話角色。")
        elif speaker and speaker not in aliases:
            warnings.append(f"{label} 的說話角色「{speaker}」不在素材中心。")
        if shot.get("continue_previous") and shot_index == 0:
            warnings.append(f"{label} 是第一鏡，無法沿用上一鏡尾幀。")
        selected = [asset_lookup[item_id] for item_id in resolve_shot_asset_ids(project, scene, shot) if item_id in asset_lookup]
        if len(selected) > 9:
            warnings.append(f"{label} 引用 {len(selected)} 項素材，超過每鏡頭 9 項上限。")
        image_count = sum(len(asset.get("image_asset_ids") or []) for asset in selected)
        image_count += 1 if shot.get("storyboard_asset_id") else 0
        image_count += 1 if shot.get("continue_previous") else 0
        audio_count = sum(1 for asset in selected if asset.get("audio_asset_id"))
        if image_count > 9:
            warnings.append(f"{label} 使用 {image_count} 張參考圖片，超過每鏡頭 9 張上限。")
        if audio_count > 3:
            warnings.append(f"{label} 使用 {audio_count} 段參考聲音，超過每鏡頭 3 段上限。")
    return warnings[:80]


def validate_shot_references(project: dict[str, Any], scene: dict[str, Any], shot: dict[str, Any]) -> None:
    """Reserve the continuation slot before a preceding render even exists."""
    selected_ids = set(resolve_shot_asset_ids(project, scene, shot))
    selected = [asset for asset in project.get("assets", []) if asset["id"] in selected_ids]
    label = f"{scene['title']}／{shot['title']}"
    if len(selected) > 9:
        raise ShortFilmError(f"{label} 引用 {len(selected)} 項素材，超過每鏡頭 9 項上限。")
    images = sum(len(asset.get("image_asset_ids") or []) for asset in selected)
    images += int(bool(shot.get("continue_previous"))) + int(bool(shot.get("storyboard_asset_id")))
    if images > 9:
        raise ShortFilmError(f"{label} 使用 {images} 張參考圖片，超過每鏡頭 9 張上限（含續接尾幀、分鏡圖；多圖角色逐張計算）。")
    audios = sum(bool(asset.get("audio_asset_id")) for asset in selected)
    if audios > 3:
        raise ShortFilmError(f"{label} 使用 {audios} 段參考聲音，超過每鏡頭 3 段上限。")


def append_continuous_scene(project: dict[str, Any], plan: Any) -> dict[str, Any]:
    """Append a whole validated chain without touching existing scenes or jobs."""
    if not isinstance(plan, dict):
        raise ShortFilmError("連續分段格式錯誤。")
    duration = plan.get("duration", 5)
    prompts = plan.get("prompts")
    if duration not in (5, 10, 15):
        raise ShortFilmError("每段時長請選擇 5、10 或 15 秒。")
    if not isinstance(prompts, list) or not 1 <= len(prompts) <= 500:
        raise ShortFilmError("請輸入 1～500 段分鏡詞。")
    if any(not isinstance(prompt, str) or not prompt.strip() or len(prompt.strip()) > 5000 for prompt in prompts):
        raise ShortFilmError("每段都需填寫分鏡詞，且不得超過 5000 字。")
    result = normalize_project(project, existing_id=project.get("id"), allow_legacy_text=True)
    existing_shots = flatten_shots(result)
    if len(result["scenes"]) >= 100 or len(existing_shots) + len(prompts) > 500:
        raise ShortFilmError("此專案加入後將超過 100 場次或 500 鏡頭上限。")
    selected = plan.get("asset_ids") or []
    known = {asset["id"] for asset in result["assets"]}
    if not isinstance(selected, list) or any(not isinstance(value, str) or value not in known for value in selected):
        raise ShortFilmError("共用素材已不存在，請重新選擇。")
    scene = new_scene(len(result["scenes"]) + 1)
    scene["title"] = f"連續分段 {len(result['scenes']) + 1}（{len(prompts) * duration:g} 秒）"
    for index, prompt in enumerate(prompts):
        shot = new_shot(len(existing_shots) + index + 1)
        shot.update({
            "title": f"第 {index + 1:02d} 段 · {index * duration:g}–{(index + 1) * duration:g} 秒",
            "duration": duration,
            "action": prompt.strip(),
            "asset_ids": list(dict.fromkeys(selected)),
            "continue_previous": index > 0,
            "seed": uuid.uuid4().int % (2**53),
        })
        if index < len(prompts) - 1:
            shot["ending"] = "Maintain the established identities, spatial layout, lighting and ongoing motion at the end so the next segment can continue naturally. Do not fade out, cut away or reset the scene."
        scene["shots"].append(shot)
    result["scenes"].append(scene)
    for shot in scene["shots"]:
        validate_shot_references(result, scene, shot)
    result["target_duration"] = sum(float(shot.get("retime_duration") or shot["duration"]) for _, shot in flatten_shots(result))
    result["segment_draft"] = {"duration": duration, "target_duration": len(prompts) * duration, "prompts": [], "asset_ids": list(dict.fromkeys(selected))}
    return result


def _speaker_ids(project: dict[str, Any]) -> dict[str, str]:
    speakers = [
        asset["alias"] for asset in project.get("assets", [])
        if asset.get("type") in {"character", "creature"}
    ]
    fragments = []
    for _, shot in flatten_shots(project):
        for key in ("action", "ending"):
            fragments.append(format_dialogue(shot.get(key, ""), speakers=speakers))
        if shot.get("dialogue"):
            speaker = shot.get("speaker_alias", "")
            spoken = format_dialogue(shot["dialogue"], dialogue_field=True)
            fragments.append(f"{speaker} says {spoken}")
    assigned = {}
    try:
        number_speakers("\n".join(fragments), tuple(speakers), assigned)
    except ValueError as error:
        raise ShortFilmError(str(error)) from error
    return assigned


def _action_visual_directions(action: str, speakers: tuple[str, ...]) -> str:
    formatted = format_dialogue(action, speakers=speakers)
    visual = re.sub(r"<d>.*?</d>", "", formatted, flags=re.DOTALL)
    # Quoted signs, captions, and speech are content, not camera/cut instructions.
    return re.sub(r'''「[^」]*」|『[^』]*』|“[^”]*”|"(?:\\.|[^"\\])*"|(?<!\w)'(?:\\.|[^'\\])*'(?!\w)''', "", visual)


def _contains_direction(visual_action: str, direction: str) -> bool:
    key = " ".join(direction.split()).casefold()
    if not key:
        return False
    return bool(re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", visual_action))


def _camera_cut_ranges(visual_action: str, duration: float) -> list[tuple[float, float, str]]:
    ranges: list[tuple[float, float, str]] = []
    cursor = 0.0
    offset = 0
    for cut in re.finditer(r"\[Shot\s*([1-9]\d*)\b[^\]]*\]", visual_action, re.I):
        if int(cut.group(1)) == 1:
            continue
        timestamp = re.match(r"\s*At\s+(\d+):(\d+(?:\.\d+)?)", visual_action[cut.end():], re.I)
        if not timestamp:
            return []
        start = int(timestamp.group(1)) * 60 + float(timestamp.group(2))
        if not cursor < start < duration:
            return []
        ranges.append((cursor, start, visual_action[offset:cut.start()]))
        cursor, offset = start, cut.end()
    ranges.append((cursor, duration, visual_action[offset:]))
    return ranges


def _nonduplicate_camera_detail(detail: str, visual_action: str, duration: float) -> str:
    """Remove exact repeated direction lines, retaining independent user wording."""
    action_key = " ".join(visual_action.split()).casefold()
    if _contains_direction(action_key, detail):
        return ""
    cut_ranges = _camera_cut_ranges(visual_action, duration)
    comparison_key: str | None = action_key
    remaining: list[str] = []
    for line in detail.splitlines(keepends=True):
        # Merged storyboard cuts also store a timed copy of each camera direction.
        timed = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[–—-]\s*(\d+(?:\.\d+)?)\s*s\s*:\s*", line, flags=re.I)
        if timed:
            start, end = float(timed.group(1)), float(timed.group(2))
            comparison_key = next((
                " ".join(action.split()).casefold() for cut_start, cut_end, action in cut_ranges
                if abs(start - cut_start) < 0.001 and abs(end - cut_end) < 0.001
            ), None)
        comparable = line[timed.end():] if timed else line
        direction_key = " ".join(comparable.split()).casefold()
        if comparison_key is not None and _contains_direction(comparison_key, direction_key):
            continue
        remaining.append(line)
    return "".join(remaining).strip()


def compile_shot_payload(
    project: dict[str, Any],
    scene_id: str,
    shot_id: str,
    *,
    continuation_asset_id: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    project = normalize_project(project, existing_id=project.get("id"), allow_legacy_text=True)
    scene = next((item for item in project["scenes"] if item["id"] == scene_id), None)
    if not scene:
        raise ShortFilmError("找不到指定場次。")
    shot = next((item for item in scene["shots"] if item["id"] == shot_id), None)
    if not shot:
        raise ShortFilmError("找不到指定鏡頭。")

    validate_shot_references(project, scene, shot)

    asset_lookup = {item["id"]: item for item in project["assets"]}
    selected = [asset_lookup[item_id] for item_id in resolve_shot_asset_ids(project, scene, shot) if item_id in asset_lookup]
    warnings: list[str] = []
    if not shot["action"]:
        raise ShortFilmError("請先填寫這個鏡頭的畫面與動作。")
    if not selected:
        warnings.append("這個鏡頭沒有選擇參考素材，會以純文字生成。")
    for asset in selected:
        if not asset["image_asset_ids"] and not asset["audio_asset_id"]:
            warnings.append(f"素材「{asset['alias']}」沒有圖片或聲音，會只使用名稱與文字描述。")
    referenced = [asset for asset in selected if asset["image_asset_ids"] or asset["audio_asset_id"]]
    if project.get("video_model") == VIDEO_MODEL_DMAD and (referenced or shot["storyboard_asset_id"] or shot["continue_previous"]):
        raise ShortFilmError(DMAD_H3_UNSUPPORTED_MODE)

    location = ", ".join(value for value in [scene["location"], scene["time_of_day"]] if value) or "the established story location"
    style = project["style"] or "cinematic visual storytelling with coherent lighting"
    speaker_ids = _speaker_ids(project)
    all_character_names = tuple(asset["alias"] for asset in project["assets"]
                                if asset["type"] in {"character", "creature"})
    visual_action = _action_visual_directions(shot["action"], all_character_names)
    try:
        action_text = number_speakers(format_dialogue(shot["action"], speakers=all_character_names),
                                      all_character_names, dict(speaker_ids))
        ending_text = number_speakers(format_dialogue(shot["ending"], speakers=all_character_names),
                                      all_character_names, dict(speaker_ids))
    except ValueError as error:
        raise ShortFilmError(str(error)) from error
    next_cut = next((match for match in re.finditer(r"\[Shot\s*([1-9]\d*)\b[^\]]*\]", visual_action, re.I) if int(match.group(1)) > 1), None)
    multiple_cuts = next_cut is not None
    opening_action = visual_action[:next_cut.start()] if next_cut else visual_action
    opening_has_framing = bool(re.search(
        r"\bshot\s*size\s*[:：]|\b(?:wide|full|medium)\s+(?:shot|view)\b|"
        r"\b(?:extreme\s+)?close[- ]up\b|\bpoint[- ]of[- ]view\b|景[別别]|特[寫写]|全景|中景|近景",
        opening_action, re.I,
    ))
    opening_has_camera = bool(re.search(
        r"\bcamera\s*[:：]|\bthe camera\s+(?:remains|stays|is|moves|pans|pushes|pulls|tracks|follows|circles|tilts|orbits)\b|"
        r"\b(?:tracking|handheld|static)\s+(?:shot|camera)\b|攝影機|摄影机|運鏡|运镜|機位|机位|鏡頭|镜头|跟拍",
        opening_action, re.I,
    ))
    camera_detail = _nonduplicate_camera_detail(shot["camera_detail"], visual_action, shot["duration"])
    camera = CAMERAS.get(shot["camera"], "")
    framing = f"Opening framing: {SHOT_SIZES[shot['shot_size']]}."
    if multiple_cuts:
        camera = "" if opening_has_camera or not camera else f"Opening cut only, unless its action specifies otherwise: {camera} Do not carry this movement into later cuts."
        framing = "" if opening_has_framing else f"Opening cut only, unless its action specifies framing: {SHOT_SIZES[shot['shot_size']]}."
    if camera_detail:
        camera = f"{camera} {camera_detail}".strip()
    if not camera:
        camera = "" if multiple_cuts else "The camera movement follows the user's shot direction while preserving spatial continuity."
    defined_subject_ids = {
        asset["id"] for asset in referenced if asset["type"] in {"character", "creature", "object"}
    }
    subjects = ", ".join(
        f"{asset['alias']} ({asset['description']})" if asset["description"] and asset["id"] not in defined_subject_ids else asset["alias"]
        for asset in selected
    ) or "the described subjects"
    text_characters = ", ".join(
        asset["alias"] for asset in selected
        if asset["type"] in {"character", "creature"} and asset["id"] not in defined_subject_ids
    )
    text_identity = (
        f"For {text_characters}, preserve the same physical individual across views and cuts; "
        "do not create additional bodies merely to show another angle. "
        "Explicit story directions for a group, distinct individuals, twins, duplication, shadows, or reflections take precedence."
    ) if text_characters else ""
    dialogue = ""
    if shot["dialogue"]:
        speaker = shot["speaker_alias"]
        if not speaker:
            raise ShortFilmError("這個鏡頭有台詞，請指定說話角色。")
        if speaker not in speaker_ids:
            raise ShortFilmError(f"說話角色「{speaker}」必須先建立為角色或動物素材。")
        spoken_text = shot["dialogue"]
        if "<d>" in spoken_text or "</d>" in spoken_text:
            if not re.fullmatch(r"<d>(?:(?!<d>|</d>).)*</d>", spoken_text, re.DOTALL):
                raise ShortFilmError("台詞含重複、未配對或混合的標籤，請保留一組完整台詞標籤，或只填原始台詞。")
            tagged_dialogue = spoken_text
        else:
            tagged_dialogue = f"<d>[{shot['dialogue_language']}] {spoken_text}</d>"
        dialogue = f" {speaker} ({speaker_ids[speaker]}) says {tagged_dialogue}."

    storyboard_sentence = ""
    if shot["storyboard_asset_id"]:
        storyboard_sentence = " Follow the uploaded storyboard for composition, relative positions, and camera angle without treating it as an exact frame."
    continuity_sentence = ""
    prepared_continuation = (continuation_asset_id or shot.get("continuation_asset_id")) if shot["continue_previous"] else None
    if shot["continue_previous"]:
        if prepared_continuation:
            continuity_sentence = " Begin from the preceding shot's final frame, preserving position, pose, gaze, lighting, camera direction, and ongoing momentum before the new action develops."
        else:
            warnings.append("已要求沿用上一鏡尾幀，但上一鏡尚未完成；生成前必須先完成上一鏡。")

    reference_start_sentence = ""
    if referenced:
        named_assets = ", ".join(asset["alias"] for asset in referenced)
        reference_start_sentence = (
            f"Whenever the action first shows {named_assets}, use their named references immediately rather than an invented substitute. "
            "Their visibility and entry timing follow the action; do not insert them into offscreen or object-only views."
        )

    narrative = " ".join(part.strip() for part in [
        f"[Shot 1] A {FORMAT_LABELS[project['format']]} in {style}.",
        f"The scene takes place in {location}. {scene['description']}".strip(),
        f"Appearance definitions for {subjects} apply only where the action shows them; do not force every selected subject into each frame.",
        "Follow each cut's own framing and camera direction; these take precedence over supplemental camera direction." if multiple_cuts else "",
        framing,
        camera,
        text_identity,
        "Preserve explicitly stated object quantities, left/right pairing, positions, and states across views and cuts until an explicit action changes them; a new camera angle alone does not add, remove, or duplicate objects.",
        continuity_sentence,
        reference_start_sentence,
        storyboard_sentence,
        action_text,
        dialogue,
        ending_text,
    ] if part).replace("  ", " ")

    references = [{
        "alias": asset["alias"],
        "type": asset["type"],
        "description": asset["description"],
        "image_asset_ids": asset["image_asset_ids"],
        "video_asset_id": None,
        "video_use_audio": False,
        "audio_asset_id": asset["audio_asset_id"],
        "voice_mode": asset["voice_mode"],
    } for asset in referenced]
    use_reference_mode = bool(references or shot["storyboard_asset_id"] or prepared_continuation)
    quality_mode = "native" if project.get("video_model") in FIXED_RECIPE_MODELS else project["quality_mode"]
    if use_reference_mode and quality_mode in FL_ONLY_QUALITY_MODES:
        quality_mode = "turbo"
        warnings.append("這個鏡頭使用 Ref2VA 素材，已自動改用相容的 Turbo 穩定模式。")
    elif not use_reference_mode and quality_mode in REF_ONLY_QUALITY_MODES:
        quality_mode = "turbo"
        warnings.append("這個鏡頭沒有 Ref2VA 素材，已自動改用相容的 FL2VA Turbo 穩定模式。")
    payload: dict[str, Any] = {
        "mode": "r2v" if use_reference_mode else "t2v",
        "prompt_profile": "shortfilm",
        "prompt": narrative,
        "shortfilm_summary": f"A {'video segment' if multiple_cuts else 'single shot'} from {project['title']}: {scene['title']} — {shot['title']}.",
        "shortfilm_soundscape": shot["sound"],
        "shortfilm_music": shot["music"],
        "job_name": f"{project['title']}_{scene['title']}_{shot['title']}",
        "aspect_ratio": project["aspect_ratio"],
        "megapixels": project["megapixels"],
        "quality_mode": quality_mode,
        "video_vae": project.get("video_vae", "auto"),
        "memory_optimization": project.get("memory_optimization") is True,
        "custom_loras": project.get("custom_loras", []),
        "duration": shot["duration"],
        "retime_duration": shot.get("retime_duration"),
        "export_frames": project.get("export_frames") is True,
        "seed": shot["seed"],
        "steps": 20,
        "scheduler": "simple",
        "ref_image_size": "match",
        "motion_profile": "none",
        "motion_intensity": 3,
        "physics_style": "balanced",
        "camera_response": "stable",
        "first_image_asset_id": prepared_continuation if use_reference_mode else None,
        "last_image_asset_id": None,
        "continuation_source_job_id": None,
        "continuation_source_asset_id": None,
        "continuation_merge": False,
        "continuation_audio": "new",
        "references": references,
        "storyboards": [{
            "duration": shot["duration"],
            "description": action_text,
            "camera": camera,
            "dialogue": dialogue.strip(),
            "sound": shot["sound"],
            "motion_beats": "",
            "effects": "",
            "image_asset_id": shot["storyboard_asset_id"],
            "guide_mode": "reference",
        }] if shot["storyboard_asset_id"] else [],
    }
    if "video_model" in project:
        payload["video_model"] = project["video_model"]
    if project.get("video_model") == "freevideo_vdn_h3":
        payload.update(freevideo_quality=project.get("freevideo_quality", "medium"), video_vae="auto",
                       quality_mode="native", memory_optimization=False, custom_loras=[])
    if project.get("video_model") == VIDEO_MODEL_FAST:
        payload.update(quality_mode="native", steps=8, scheduler="simple", memory_optimization=False, custom_loras=[])
    elif project.get("video_model") == VIDEO_MODEL_DMAD:
        payload.update(steps=DMAD_H3_STEPS, video_vae="auto", memory_optimization=False, custom_loras=[])
    elif project.get("video_model") == VIDEO_MODEL_PIKA:
        payload.update(quality_mode="native", steps=6, scheduler="manual", memory_optimization=False, custom_loras=[])
    elif project.get("video_model") == VIDEO_MODEL_REF_PATCH:
        payload.update(quality_mode="native", steps=20, scheduler="simple", memory_optimization=False, custom_loras=[])
    return payload, warnings


class ShortFilmStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.index_path = self.directory / "projects.json"
        self.backup_path = self.directory / "projects.json.bak"
        self.projects: dict[str, dict[str, Any]] = {}
        self.load_error: str | None = None
        self.recovery_warning: str | None = None
        self.corrupt_path: Path | None = None
        self._load()

    def _read_index(self, path: Path) -> dict[str, dict[str, Any]]:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ShortFilmError("短片索引應為專案清單。")
        projects: dict[str, dict[str, Any]] = {}
        for item in raw:
            if not isinstance(item, dict) or not SAFE_ID.fullmatch(str(item.get("id", ""))):
                raise ShortFilmError("短片索引含無效專案，已停止覆寫以保留原始資料。")
            for collection in ("assets", "scenes"):
                entries = item.get(collection, [])
                if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
                    raise ShortFilmError("短片索引含損壞的素材或場次，已停止覆寫以保留原始資料。")
            for scene in item.get("scenes", []):
                shots = scene.get("shots", [])
                if not isinstance(shots, list) or any(not isinstance(shot, dict) for shot in shots):
                    raise ShortFilmError("短片索引含損壞的鏡頭，已停止覆寫以保留原始資料。")
            project = normalize_project(item, allow_legacy_text=True)
            if project["id"] in projects:
                raise ShortFilmError("短片索引含重複專案，已停止覆寫以保留原始資料。")
            # Reads must not pretend every historical project was just edited.
            project["updated_at"] = str(item.get("updated_at") or project["created_at"])
            projects[project["id"]] = project
        return projects

    def _load(self) -> None:
        if not self.index_path.exists() and not self.backup_path.exists():
            return
        try:
            self.projects = self._read_index(self.index_path)
            return
        except (OSError, ValueError, TypeError, AttributeError) as primary_error:
            self.load_error = f"短片專案索引無法讀取：{primary_error}。原始資料已保留，為避免覆寫，儲存已停止。"
        try:
            recovered = self._read_index(self.backup_path)
            if self.index_path.exists():
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
                self.corrupt_path = self.directory / f"projects.corrupt-{stamp}-{uuid.uuid4().hex[:8]}.json"
                self.corrupt_path.write_bytes(self.index_path.read_bytes())
            self.projects = recovered
            self.recovery_warning = "短片索引損壞或遺失，已從最近有效備份載入。損壞原檔已保留，請確認最近修改。"
            self.load_error = None
        except (OSError, ValueError, TypeError, AttributeError):
            # Keep the original diagnosis; a missing backup must never turn corruption into an empty store.
            return

    def storage_status(self) -> dict[str, Any]:
        return {
            "available": self.load_error is None,
            "recovered": self.recovery_warning is not None,
            "message": self.load_error or self.recovery_warning,
            "corrupt_file": self.corrupt_path.name if self.corrupt_path else None,
        }

    def _ensure_available(self) -> None:
        if self.load_error:
            raise ShortFilmError(self.load_error)

    def _persist(self, projects: dict[str, dict[str, Any]]) -> None:
        self._ensure_available()
        temp_path = self.directory / f"projects-{uuid.uuid4().hex}.tmp"
        backup_temp = self.directory / f"projects-backup-{uuid.uuid4().hex}.tmp"
        ordered = sorted(projects.values(), key=lambda item: item.get("updated_at", ""), reverse=True)
        content = json.dumps(ordered, ensure_ascii=False, indent=2)
        # Preserve the last confirmed complete state before the next atomic replacement.
        previous = json.dumps(list(self.projects.values()), ensure_ascii=False, indent=2) if self.projects else content
        try:
            with temp_path.open("w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            with backup_temp.open("w", encoding="utf-8") as stream:
                stream.write(previous)
                stream.flush()
                os.fsync(stream.fileno())
            backup_temp.replace(self.backup_path)
            temp_path.replace(self.index_path)
        finally:
            temp_path.unlink(missing_ok=True)
            backup_temp.unlink(missing_ok=True)

    def list(self) -> list[dict[str, Any]]:
        self._ensure_available()
        return sorted((deepcopy(item) for item in self.projects.values()), key=lambda item: item["updated_at"], reverse=True)

    def get(self, project_id: str) -> dict[str, Any]:
        self._ensure_available()
        if project_id not in self.projects:
            raise ShortFilmError("找不到短片專案。")
        return deepcopy(self.projects[project_id])

    def create(self, raw: Any) -> dict[str, Any]:
        self._ensure_available()
        project = normalize_project(raw if isinstance(raw, dict) else {})
        while project["id"] in self.projects:
            project["id"] = uuid.uuid4().hex
        project["revision"] = 1
        candidate = {**self.projects, project["id"]: project}
        self._persist(candidate)
        self.projects = candidate
        return deepcopy(project)

    def update(self, project_id: str, raw: Any) -> dict[str, Any]:
        self._ensure_available()
        if project_id not in self.projects:
            raise ShortFilmError("找不到短片專案。")
        current = self.projects[project_id]
        if not isinstance(raw, dict):
            raise ShortFilmError("短片專案格式錯誤。")
        if raw.get("revision", 0) != current["revision"] or isinstance(raw.get("revision"), bool):
            raise ShortFilmConflictError(current["revision"])
        project = normalize_project(raw, existing_id=project_id, existing=current)
        project["created_at"] = current.get("created_at", project["created_at"])
        project["revision"] = current["revision"] + 1
        candidate = {**self.projects, project_id: project}
        self._persist(candidate)
        self.projects = candidate
        return deepcopy(project)

    def delete(self, project_id: str) -> dict[str, Any]:
        self._ensure_available()
        if project_id not in self.projects:
            raise ShortFilmError("找不到短片專案。")
        removed = self.projects[project_id]
        candidate = {key: item for key, item in self.projects.items() if key != project_id}
        self._persist(candidate)
        self.projects = candidate
        return {"deleted": True, "id": removed["id"]}
