"""Install the pinned author-released DMAD H3 8-step ComfyUI LoRA."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil

from settings import SettingsStore
from setup_flux3_image import copy_source, engine_version
from setup_qwen_image_turbo import exists, publish_verified, verify
from video_models import DMAD_H3_LORA_FILENAME, DMAD_H3_LORA_SIZE


REPO = "ZhengmingYu/DMAD"
REVISION = "b08c2bf3be8e67039c363781e6eaacc9713340cd"
SOURCE = f"minimax_h3/{DMAD_H3_LORA_FILENAME}"
SHA256 = "acb2c015ca171eb175165fca962ba29e2ace8a78f6ce015017561c4b78474933"
LICENSE_URL = f"https://huggingface.co/{REPO}/blob/{REVISION}/LICENSE"
# Comfy-Org/MiniMax-H3 revision 0543966fbdce5ba05709a8f2031c94bdba629b4a.
SHARED_COMPONENTS = (
    ("diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors", 20970379616,
     "e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a"),
    ("text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", 15687142551,
     "35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6"),
    ("vae/minimax_h3_video_vae_fp16.safetensors", 5207808496,
     "7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522"),
    ("vae/minimax_h3_audio_vae_fp32.safetensors", 605254808,
     "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48"),
)


def download_official(staging: Path) -> Path:
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "60")
    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "30")
    from huggingface_hub import hf_hub_download

    try:
        return Path(hf_hub_download(REPO, SOURCE, revision=REVISION, local_dir=staging, token=False))
    except Exception as error:
        # Do not print the Hub's signed download URLs.
        raise RuntimeError(f"DMAD download failed ({type(error).__name__}); partial downloads were preserved.") from None


def install_model(engine: Path, staging: Path, *, source_file: Path | None = None,
                  downloader=download_official) -> dict:
    engine, staging = engine.resolve(), staging.resolve()
    if not (engine / "main.py").is_file():
        raise RuntimeError("Install the local ComfyUI engine first.")
    version = engine_version(engine)
    root = (engine / "models").resolve()
    target = root / "loras" / DMAD_H3_LORA_FILENAME
    if target.is_symlink() or not target.resolve().is_relative_to(root):
        raise RuntimeError("DMAD model destination must be a regular file within the model directory.")

    shared = []
    for relative, size, checksum in SHARED_COMPONENTS:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"Install the existing H3 model components first; missing {relative}.")
        print(f"Checking SHA-256: {path.name} ({size / 1e9:.2f} GB)", flush=True)
        verify(path, size, checksum)
        shared.append({"filename": relative, "size": size, "sha256": checksum})

    installed = False
    if exists(target):
        verify(target, DMAD_H3_LORA_SIZE, SHA256)
    else:
        staging.mkdir(parents=True, exist_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        if staging.stat().st_dev != target.parent.stat().st_dev:
            raise RuntimeError("Choose staging on the ComfyUI model drive for atomic publication.")
        cached = staging / SOURCE
        if cached.is_symlink() or not cached.resolve().is_relative_to(staging):
            raise RuntimeError("DMAD staging file must be a regular file within the staging directory.")
        if not exists(cached):
            if shutil.disk_usage(staging).free < DMAD_H3_LORA_SIZE:
                raise RuntimeError(f"DMAD installation needs {DMAD_H3_LORA_SIZE:,} free bytes.")
            if source_file is not None:
                cached = copy_source(source_file, cached, DMAD_H3_LORA_SIZE, SHA256)
            else:
                print(f"Downloading DMAD H3 8-step ({DMAD_H3_LORA_SIZE / 1e9:.2f} GB)", flush=True)
                cached = downloader(staging)
                if not cached.resolve().is_relative_to(staging):
                    raise RuntimeError("Download returned a file outside the staging directory.")
        installed = publish_verified(cached, target, DMAD_H3_LORA_SIZE, SHA256)

    return {"repo": REPO, "revision": REVISION, "source": SOURCE, "target": str(target),
            "size": DMAD_H3_LORA_SIZE, "sha256": SHA256, "license_url": LICENSE_URL,
            "comfyui_version": version, "shared_components": shared, "installed": installed}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-dir", type=Path)
    parser.add_argument("--staging-dir", type=Path)
    parser.add_argument("--source-file", type=Path, help="Reuse an offline copy of the pinned DMAD adapter.")
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args(argv)
    engine = args.engine_dir
    if engine is None:
        app_dir = Path(__file__).resolve().parent
        settings = SettingsStore(app_dir / "config.json", app_dir)
        if settings.load_error or settings.current.mode != "local":
            raise RuntimeError(settings.load_error or "Run the installer on the GPU host in local engine mode.")
        engine = Path(settings.current.comfy_dir)
    result = install_model(engine, args.staging_dir or engine / "models/.dmad-h3-download",
                           source_file=args.source_file)
    if args.evidence_dir is not None:
        args.evidence_dir.mkdir(parents=True, exist_ok=True)
        receipt = args.evidence_dir / "dmad-h3-model-install.json"
        temporary = receipt.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(result, indent=2) + "\n", "utf-8")
        temporary.replace(receipt)
    print("DMAD H3 8-step LoRA and shared H3 weights verified.", flush=True)
    print(f"Model license: {LICENSE_URL}", flush=True)
    return result


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"[ERROR] {error}", flush=True)
        raise SystemExit(1) from None
