"""Standard-library identities shared by Studio and its local supervisor."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re


def studio_data_directory(root: Path) -> Path:
    """Resolve the locally selected data profile used for jobs and startup ownership."""
    default = Path(root).resolve() / "data"
    try:
        profile = (default / ".active-workspace").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return default
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", profile):
        raise RuntimeError("Studio 的工作資料選擇格式錯誤。")
    profiles = (default / "workspaces").resolve()
    selected = (profiles / profile).resolve()
    if profiles.parent != default.resolve() or selected.parent != profiles or not selected.is_dir():
        raise RuntimeError("Studio 選擇的工作資料目錄不存在或無法使用。")
    return selected


def studio_source_fingerprint(root: Path) -> str:
    """Hash shipped code, never settings, tests, models or generated work."""
    root = Path(root)
    files = list(root.glob("*.py"))
    static = root / "static"
    if static.is_dir():
        files.extend(path for path in static.rglob("*")
                     if path.is_file() and path.suffix.lower() in {".html", ".js", ".css"})
    writing_skills = root / "writing_skills"
    if writing_skills.is_dir():
        files.extend(path for path in writing_skills.rglob("*")
                     if path.is_file() and path.suffix.lower() in {".md", ".json", ".txt"})
    fingerprint = hashlib.sha256()
    for path in sorted(files, key=lambda item: item.relative_to(root).as_posix()):
        content = path.read_bytes()
        fingerprint.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        fingerprint.update(len(content).to_bytes(8, "big"))
        fingerprint.update(content)
    return fingerprint.hexdigest()


def studio_workspace_fingerprint(root: Path, data_dir: Path | None = None) -> str:
    """Identify the code and the data directory a Studio process can write."""
    root = Path(root).resolve()
    data_dir = (Path(data_dir) if data_dir is not None else studio_data_directory(root)).resolve()
    identity = os.path.normcase(str(root))
    if data_dir != (root / "data").resolve():
        identity += "\0" + os.path.normcase(str(data_dir))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def current_studio_identity(root: Path, data_dir: Path | None = None) -> dict[str, str]:
    """Recompute the expected identity from the files currently on disk."""
    root = Path(root).resolve()
    return {"studio": "minimax-h3-studio", "source_fingerprint": studio_source_fingerprint(root),
            "workspace_fingerprint": studio_workspace_fingerprint(root, data_dir)}
