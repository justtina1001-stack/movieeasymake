"""Install pinned H3-Image weights while preserving existing engines and models."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import time

from h3_image_models import (ENCODER_MODEL_FILES, LICENSE_URL, MIN_COMFY_VERSION,
                             MODEL_FILES, REPO, REVISION)
from settings import SettingsStore
from setup_flux3_image import copy_source, engine_version
from setup_qwen_image_turbo import exists, publish_verified, verify


SPACE_MARGIN = 1024**3


def require_engine(engine: Path) -> str:
    if not (engine / "main.py").is_file():
        raise RuntimeError("Install the local ComfyUI engine first.")
    version = engine_version(engine)
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:[-+].*)?", version)
    required = tuple(int(part) for part in MIN_COMFY_VERSION.split("."))
    if not match or tuple(map(int, match.groups())) < required:
        raise RuntimeError(f"H3-Image requires ComfyUI {MIN_COMFY_VERSION} or later; found {version}. "
                           "Update the engine separately before installing these weights.")
    return version


def checked_target(root: Path, model: tuple) -> Path:
    directory, filename, size, sha256 = model
    if (directory not in {"diffusion_models", "text_encoders", "vae"}
            or not isinstance(filename, str) or Path(filename).name != filename
            or not filename.endswith(".safetensors") or type(size) is not int or size <= 0
            or not isinstance(sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", sha256)):
        raise RuntimeError("Invalid pinned H3-Image model entry.")
    target = root / directory / filename
    if not target.resolve().is_relative_to(root.resolve()):
        raise RuntimeError("A model destination escaped the selected model directory.")
    return target


def select_model_files(root: Path, model_files, encoder_candidates):
    """Use an existing supported encoder, otherwise install the preferred one.

    Full verification happens during the common preflight. A mismatched existing
    preferred file is preserved and rejected instead of silently selecting another.
    """
    models = list(model_files)
    selected = next((index for index, row in enumerate(models) if row in encoder_candidates), None)
    if selected is not None:
        for candidate in encoder_candidates:
            if exists(checked_target(root, candidate)):
                models[selected] = candidate
                break
    return tuple(models)


def download_official(staging: Path, model: tuple) -> Path:
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ.setdefault("HF_XET_HIGH_PERFORMANCE", "1")
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "60")
    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "30")
    from huggingface_hub import hf_hub_download
    from huggingface_hub.utils import tqdm

    directory, filename, size, _sha256 = model

    class Progress(tqdm):
        def __init__(self, *args, **kwargs):
            self.tracks_file = (not str(kwargs.get("name", "")).endswith(".transfer")
                                and "downloading bytes" not in str(kwargs.get("desc", "")).lower())
            kwargs["disable"] = True
            super().__init__(*args, **kwargs)
            self.completed, self.last_report = 0, time.monotonic()

        def update(self, amount=1):
            if self.total == size and self.tracks_file:
                self.completed = min(size, self.completed + int(amount))
                now = time.monotonic()
                if now - self.last_report >= 15:
                    print(f"{filename}: reconstructed {self.completed:,}/{size:,} bytes", flush=True)
                    self.last_report = now
            if self.disable:
                self.n += amount
            return super().update(amount)

    try:
        return Path(hf_hub_download(REPO, f"{directory}/{filename}", revision=REVISION,
                                   local_dir=staging, token=False, tqdm_class=Progress))
    except Exception as error:
        # The Hub's exception payload may contain signed access URLs.
        raise RuntimeError(f"Official H3-Image download failed ({type(error).__name__}); "
                           "partial files are preserved for resume.") from None


def install_models(engine: Path, staging: Path, *, source_dir: Path | None = None,
                   model_files=MODEL_FILES, encoder_candidates=ENCODER_MODEL_FILES,
                   downloader=download_official) -> dict:
    engine, staging = Path(engine).resolve(), Path(staging).resolve()
    version = require_engine(engine)
    root = engine / "models"
    root.mkdir(exist_ok=True)
    staging.mkdir(parents=True, exist_ok=True)
    source_dir = Path(source_dir).resolve() if source_dir is not None else None
    if staging.stat().st_dev != root.stat().st_dev:
        raise RuntimeError("Choose staging on the model drive for atomic publication.")
    started = time.monotonic()
    selected = select_model_files(root, model_files, encoder_candidates)
    result = {"repo": REPO, "revision": REVISION, "license_url": LICENSE_URL,
              "comfyui_version": version, "core_updated": False, "packages_updated": False,
              "files": [], "encoder": next((row[1] for row in selected if row[0] == "text_encoders"), None)}
    pending, required_bytes = [], SPACE_MARGIN
    # Verify every existing destination and offline source before any publication.
    for model in selected:
        target = checked_target(root, model)
        directory, filename, size, sha256 = model
        if exists(target):
            actual = verify(target, size, sha256)
            result["files"].append({"filename": f"{directory}/{filename}", "target": str(target),
                                    "size": size, "sha256": actual, "installed": False,
                                    "verified_existing": True})
            print(f"Verified existing: {filename}", flush=True)
            continue
        cached = staging / directory / filename
        if not cached.resolve().is_relative_to(staging):
            raise RuntimeError("A staged model escaped the selected staging directory.")
        if exists(cached):
            if cached.is_symlink():
                raise RuntimeError(f"Staged model must be a regular file: {filename}; preserved.")
            verify(cached, size, sha256)
        else:
            required_bytes += size
        if source_dir is not None and not exists(cached):
            source = source_dir / directory / filename
            if not source.resolve().is_relative_to(source_dir):
                raise RuntimeError("An offline source escaped its selected directory.")
            verify(source, size, sha256)
        pending.append((model, target, cached))
    if pending and shutil.disk_usage(root).free < required_bytes:
        raise RuntimeError(f"Not enough free disk space; need at least {required_bytes:,} bytes.")
    for model, target, cached in pending:
        directory, filename, size, sha256 = model
        target.parent.mkdir(parents=True, exist_ok=True)
        if not exists(cached):
            if source_dir is not None:
                print(f"Copying verified local source: {filename}", flush=True)
                cached = copy_source(source_dir / directory / filename, cached, size, sha256)
            else:
                print(f"Downloading official weights: {filename} ({size / 1e9:.2f} GB)", flush=True)
                cached = Path(downloader(staging, model)).resolve()
                if not cached.is_relative_to(staging):
                    raise RuntimeError("Downloader returned a file outside the selected staging directory.")
        installed = publish_verified(cached, target, size, sha256)
        result["files"].append({"filename": f"{directory}/{filename}", "target": str(target),
                                "size": size, "sha256": sha256, "installed": installed,
                                "verified_existing": not installed})
        print(f"Installed and verified: {filename}", flush=True)
    result["elapsed_seconds"] = round(time.monotonic() - started, 2)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-dir", type=Path)
    parser.add_argument("--source-dir", type=Path, help="Reuse an offline model bundle; no network fallback.")
    parser.add_argument("--staging-dir", type=Path)
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args(argv)
    app_dir = Path(__file__).resolve().parent
    if args.engine_dir is None:
        store = SettingsStore(app_dir / "config.json", app_dir)
        if store.load_error or store.current.mode != "local":
            raise RuntimeError(store.load_error or "Run the installer on the local GPU host.")
        engine = Path(store.current.comfy_dir)
    else:
        engine = args.engine_dir
    result = install_models(engine, args.staging_dir or engine / "models/.h3-image-download",
                            source_dir=args.source_dir)
    if args.evidence_dir is not None:
        args.evidence_dir.mkdir(parents=True, exist_ok=True)
        temporary = args.evidence_dir / "h3-image-model-install.json.tmp"
        temporary.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        temporary.replace(args.evidence_dir / "h3-image-model-install.json")
    print("H3-Image generation and editing weights verified. Restart ComfyUI to discover new files.", flush=True)
    print(f"Model license: {LICENSE_URL}", flush=True)
    return result


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"[ERROR] {error}", flush=True)
        raise SystemExit(1) from None
