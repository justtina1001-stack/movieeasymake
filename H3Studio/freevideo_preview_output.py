"""Provenance checks for the original FreeVideo files used by the second pass."""
from __future__ import annotations

import asyncio
import re
from typing import Any

import aiohttp


_VIDEO_PATH = re.compile(r"FreeVideo/[0-9]{4}-[0-9]{2}-[0-9]{2}/[0-9a-f]{32}/video\.mp4")


def freevideo_original_descriptor(relative: Any) -> dict[str, str] | None:
    if not isinstance(relative, str) or not _VIDEO_PATH.fullmatch(relative):
        return None
    folder, filename = relative.rsplit("/", 1)
    return {"subfolder": folder, "filename": filename, "type": "output"}


def freevideo_staged_path(output: Any) -> str | None:
    if not isinstance(output, dict):
        return None
    relative = f"{output.get('subfolder', '')}/{output.get('filename', '')}"
    descriptor = freevideo_original_descriptor(relative)
    return relative if descriptor is not None and output == descriptor else None


def freevideo_staged_output(
    history: Any, *, stage: str, node_id: str = "2"
) -> dict[str, str] | None:
    """Require the saved request, native summary and video descriptor to agree."""
    if stage not in {"preview", "refine"} or not isinstance(history, dict):
        return None
    status = history.get("status")
    if not isinstance(status, dict) or status.get("status_str") != "success" or status.get("completed") is not True:
        return None

    prompt = history.get("prompt")
    graph = prompt[2] if isinstance(prompt, (list, tuple)) and len(prompt) > 2 else None
    node = graph.get(node_id) if isinstance(graph, dict) else None
    if not isinstance(node, dict) or node.get("class_type") != "FreeVideoGenerate":
        return None
    inputs = node.get("inputs")
    if not isinstance(inputs, dict) or inputs.get("two_pass") is not True or inputs.get("continue_from") not in (None, ""):
        return None
    preview = stage == "preview"
    refine_from = inputs.get("refine_from")
    if inputs.get("preview") is not preview:
        return None
    if preview and refine_from not in (None, ""):
        return None
    if not preview and not freevideo_original_descriptor(refine_from):
        return None

    outputs = history.get("outputs")
    result = outputs.get(node_id) if isinstance(outputs, dict) else None
    if not isinstance(result, dict):
        return None
    summaries = result.get("freevideo_summary")
    videos = result.get("images")
    if not isinstance(summaries, list) or len(summaries) != 1 or not isinstance(summaries[0], dict):
        return None
    summary = summaries[0]
    if summary.get("preview") is not preview or summary.get("upscaled_preview") is not (not preview):
        return None
    descriptor = freevideo_original_descriptor(summary.get("video"))
    if descriptor is None or not isinstance(videos, list) or len(videos) != 1 or not isinstance(videos[0], dict):
        return None
    # ComfyUI can attach video metadata during output registration. Match just
    # the three file identity fields and return a clean descriptor.
    if any(videos[0].get(key) != value for key, value in descriptor.items()):
        return None
    if not preview and summary["video"] == refine_from:
        return None
    return descriptor


async def freevideo_preview_api_ready(base_url: str, *, headers: dict[str, str] | None = None) -> bool:
    """Check a read-only route introduced after the previous supported pin."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=1.5), trust_env=False) as session:
            async with session.get(f"{base_url}/freevideo/launcher/models",
                                   headers=headers, allow_redirects=False) as response:
                if response.status == 200:
                    state = await response.json()
                    return isinstance(state, dict) and state.get("video") is True and type(state.get("launcher")) is bool
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, UnicodeError):
        pass
    return False
