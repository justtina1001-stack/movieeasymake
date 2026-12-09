"""Upgrade a stopped local ComfyUI checkout to Studio's pinned release."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_wheel_filename

from engine_installer import COMFY_RELEASE, COMFY_REPO, COMFY_REVISION
from setup_freevideo import require_engine_stopped
from studio_startup import _try_lock


# ComfyUI's pinned requirements and the exact template distribution dependencies.
# Only these packages are changed by this updater. Existing Torch and CUDA
# packages, the Python environment, models and custom node checkouts stay in place.
PACKAGES = {
    "comfyui-frontend-package": "1.59.15",
    "comfyui-embedded-docs": "0.5.18",
    "comfy-kitchen": "0.2.42",
    "comfyui-workflow-templates": "0.11.123",
    "comfyui-workflow-templates-core": "0.3.413",
    "comfyui-workflow-templates-json": "0.1.148",
    "comfyui-workflow-templates-media-api": "0.3.84",
    "comfyui-workflow-templates-media-image": "0.3.160",
    "comfyui-workflow-templates-media-video": "0.3.101",
    "comfyui-workflow-templates-media-other": "0.3.229",
    "comfyui-workflow-templates-media-assets-01": "0.1.48",
    "comfyui-workflow-templates-media-assets-02": "0.1.36",
    "comfyui-workflow-templates-media-assets-03": "0.1.6",
}
GPU_PACKAGES = ("torch", "torchaudio", "torchvision", "comfy-aimdo")


def run(*command, capture=False):
    return subprocess.run([str(value) for value in command], check=True, text=True,
                          encoding="utf-8" if capture else None, capture_output=capture)


def git(engine: Path, *arguments: str) -> str:
    return run("git", "-C", engine, *arguments, capture=True).stdout.strip()


def package_versions(python: Path) -> dict[str, str]:
    code = ("import importlib.metadata as m, json; "
            "print(json.dumps({d.metadata['Name']: d.version for d in m.distributions()}))")
    values = json.loads(run(python, "-c", code, capture=True).stdout)
    return {canonicalize_name(name): version for name, version in values.items()}


def verify_requirements(requirements: str, versions: dict[str, str]) -> None:
    issues = []
    for line in requirements.splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        requirement = Requirement(line)
        if requirement.marker and not requirement.marker.evaluate():
            continue
        installed = versions.get(canonicalize_name(requirement.name))
        if installed is None or not requirement.specifier.contains(installed, prereleases=True):
            issues.append(f"{line} (installed: {installed or 'missing'})")
    if issues:
        raise RuntimeError("The existing environment needs separate dependency repair: " + "; ".join(issues))


def wheel_paths(directory: Path, pins: dict[str, str]) -> list[Path]:
    paths = []
    for name, version in pins.items():
        matching = []
        for path in directory.glob("*.whl"):
            name_in_wheel, version_in_wheel, _, _ = parse_wheel_filename(path.name)
            if (name_in_wheel, str(version_in_wheel)) == (name, version):
                matching.append(path)
        if len(matching) != 1:
            raise RuntimeError(f"Expected exactly one prepared wheel for {name}=={version} in {directory}.")
        paths.append(matching[0])
    return paths


def prepare_wheels(python: Path, directory: Path, pins: dict[str, str], download: bool) -> list[Path]:
    if pins and download:
        directory.mkdir(parents=True, exist_ok=True)
        run(python, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
            "--index-url", "https://pypi.org/simple", "--dest", directory,
            *(f"{name}=={version}" for name, version in pins.items()))
    return wheel_paths(directory, pins)


def install_wheels(python: Path, wheels: list[Path]) -> None:
    if wheels:
        run(python, "-m", "pip", "install", "--no-index", "--no-deps", "--force-reinstall", *wheels)


def stage_source(engine: Path, source: Path | None) -> None:
    if source is not None:
        if git(source, "rev-parse", "HEAD") != COMFY_REVISION:
            raise RuntimeError("The offline source does not match Studio's pinned ComfyUI release.")
        git(engine, "fetch", "--no-tags", "--update-shallow", str(source), COMFY_REVISION)
    else:
        git(engine, "fetch", "--no-tags", "--depth", "1", COMFY_REPO, f"refs/tags/{COMFY_RELEASE}")
    if git(engine, "rev-parse", "FETCH_HEAD") != COMFY_REVISION:
        raise RuntimeError("Fetched source does not match Studio's pinned ComfyUI release.")


def write_receipt(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".json.part")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary.replace(path)


def checkout(engine: Path, revision: str) -> None:
    git(engine, "checkout", "--detach", revision)
    if git(engine, "rev-parse", "HEAD") != revision:
        raise RuntimeError("ComfyUI checkout verification failed.")


def verify_update(python: Path, expected: dict[str, str], original: dict[str, str], requirements: str) -> None:
    actual = package_versions(python)
    if any(actual.get(name) != version for name, version in expected.items()):
        raise RuntimeError("The ComfyUI package versions did not match the prepared plan.")
    if any(actual.get(name) != original.get(name) for name in GPU_PACKAGES):
        raise RuntimeError("The existing Torch, CUDA or AIMDO packages changed unexpectedly.")
    verify_requirements(requirements, actual)
    run(python, "-m", "pip", "check")


def apply_upgrade(engine: Path, python: Path, receipt_path: Path, plan: dict,
                  requirements: str, original: dict[str, str], *, engine_url: str) -> None:
    if (git(engine, "rev-parse", "HEAD") != plan["previous_revision"]
            or git(engine, "status", "--porcelain", "--untracked-files=no")):
        raise RuntimeError("The engine checkout changed during preparation. No update was applied.")
    if package_versions(python) != original:
        raise RuntimeError("The Python environment changed during preparation. No update was applied.")
    require_engine_stopped(engine_url)
    plan["status"] = "applying"
    write_receipt(receipt_path, plan)
    try:
        checkout(engine, COMFY_REVISION)
        install_wheels(python, [Path(path) for path in plan["upgrade_wheels"]])
        verify_update(python, PACKAGES, original, requirements)
    except BaseException:
        try:
            checkout(engine, plan["previous_revision"])
            newly_installed = [name for name, version in plan["previous_packages"].items()
                               if version is None and name in package_versions(python)]
            if newly_installed:
                run(python, "-m", "pip", "uninstall", "-y", *newly_installed)
            install_wheels(python, [Path(path) for path in plan["rollback_wheels"]])
            restored = package_versions(python)
            if restored != original:
                raise RuntimeError("Package rollback verification failed.")
            run(python, "-m", "pip", "check")
            plan["status"] = "rolled_back"
        except BaseException:
            plan["status"] = "rollback_failed"
            raise
        finally:
            write_receipt(receipt_path, plan)
        raise
    plan["status"] = "verified"
    write_receipt(receipt_path, plan)


def upgrade(engine: Path, staging: Path, *, source: Path | None = None,
            wheelhouse: Path | None = None, engine_url="http://127.0.0.1:8188", prepare_only=False) -> dict:
    engine, staging = engine.resolve(), staging.resolve()
    python = engine / ".venv" / "Scripts" / "python.exe"
    if not (engine / "main.py").is_file() or not (engine / ".git").exists() or not python.is_file():
        raise RuntimeError("Select an existing Git-based ComfyUI installation with its .venv.")
    if staging.is_relative_to(engine) or engine.is_relative_to(staging):
        raise RuntimeError("Use a separate staging directory outside the engine installation.")
    lock = _try_lock(engine / ".h3studio-engine-upgrades" / "upgrade.lock")
    if lock is None:
        raise RuntimeError("A ComfyUI update is already in progress.")
    try:
        if not prepare_only:
            require_engine_stopped(engine_url)
        if git(engine, "status", "--porcelain", "--untracked-files=no"):
            raise RuntimeError("ComfyUI has local tracked changes. They were preserved.")
        original_revision = git(engine, "rev-parse", "HEAD")
        original = package_versions(python)
        if original_revision != COMFY_REVISION:
            stage_source(engine, source.resolve() if source is not None else None)
        requirements = git(engine, "show", f"{COMFY_REVISION}:requirements.txt")
        verify_requirements(requirements, original | PACKAGES)
        run(python, "-m", "pip", "check")
        changes = {name: version for name, version in PACKAGES.items() if original.get(name) != version}
        previous = {name: original.get(name) for name in changes}
        rollback = {name: version for name, version in previous.items() if version is not None}
        staging.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="comfyui-upgrade-", dir=staging))
        wheel_root = wheelhouse.resolve() if wheelhouse is not None else directory
        upgrade_wheels = prepare_wheels(python, wheel_root / "upgrade", changes, wheelhouse is None)
        rollback_wheels = prepare_wheels(python, wheel_root / "rollback", rollback, wheelhouse is None)
        receipt_path = directory / "upgrade.json"
        plan = {"status": "prepared", "previous_revision": original_revision, "revision": COMFY_REVISION,
                "previous_packages": previous, "packages": changes,
                "upgrade_wheels": [str(path) for path in upgrade_wheels],
                "rollback_wheels": [str(path) for path in rollback_wheels], "receipt": str(receipt_path)}
        write_receipt(receipt_path, plan)
        if not prepare_only:
            apply_upgrade(engine, python, receipt_path, plan, requirements, original, engine_url=engine_url)
        return plan
    finally:
        lock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    studio = Path(__file__).resolve().parent
    parser.add_argument("--engine-dir", type=Path, default=studio.parent / "ComfyUI")
    parser.add_argument("--staging-dir", type=Path, default=studio / "data" / "comfyui-upgrades")
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--wheelhouse", type=Path)
    parser.add_argument("--engine-url", default="http://127.0.0.1:8188")
    parser.add_argument("--prepare-only", action="store_true")
    options = parser.parse_args()
    result = upgrade(options.engine_dir, options.staging_dir, source=options.source_dir,
                     wheelhouse=options.wheelhouse, engine_url=options.engine_url, prepare_only=options.prepare_only)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
