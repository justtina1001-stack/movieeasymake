"""Install the pinned FreeVideo node and its private Windows CUDA runtime.

The official bootstrap owns resumable downloads and verifies model checksums.
It receives a separate root and never installs packages into Studio or ComfyUI.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
import urllib.request

from freevideo_runtime import read_manifest, file_sha256, freevideo_runtime_status, pinned_release, verify_source_files
from settings import SettingsStore
from studio_startup import _try_lock


def run(command, *, cwd=None, env=None):
    return subprocess.run([str(item) for item in command], cwd=cwd, env=env, check=True)


def git_output(node: Path, *arguments: str) -> str:
    return subprocess.check_output(["git", "-C", str(node), *arguments], text=True, encoding="utf-8").strip()


def validate_layout(engine: Path, root: Path) -> tuple[Path, Path]:
    engine, root = Path(engine).resolve(), Path(root).resolve()
    if not (engine / "main.py").is_file():
        raise RuntimeError("Install the local ComfyUI engine first.")
    if root == root.parent or root == engine or engine.is_relative_to(root) or root.is_relative_to(engine):
        raise RuntimeError("FreeVideo needs a separate runtime directory outside the existing ComfyUI installation.")
    if root == Path(sys.prefix).resolve() or Path(sys.prefix).resolve().is_relative_to(root):
        raise RuntimeError("The FreeVideo runtime must not contain the active Python environment.")
    return engine, root


def ensure_source(engine: Path, manifest: dict, *, source_dir: Path | None = None) -> Path:
    node = engine / "custom_nodes" / manifest["node_directory"]
    if node.exists():
        if not (node / ".git").is_dir():
            raise RuntimeError("An existing FreeVideo node is not a verified Git checkout; it was preserved.")
        if git_output(node, "rev-parse", "HEAD") != manifest["source_revision"]:
            raise RuntimeError("An existing FreeVideo checkout uses another revision; it was preserved.")
        if git_output(node, "status", "--porcelain", "--untracked-files=no"):
            raise RuntimeError("The existing FreeVideo source has local changes; it was preserved.")
    else:
        node.parent.mkdir(parents=True, exist_ok=True)
        source = manifest["source_url"]
        if source_dir is not None:
            source_dir = Path(source_dir).resolve()
            if git_output(source_dir, "rev-parse", "HEAD") != manifest["source_revision"]:
                raise RuntimeError("Offline FreeVideo source does not match the pinned revision.")
            source = str(source_dir)
        command = ["git", "clone", "--no-checkout"]
        if source_dir is None and manifest.get("source_tag"):
            command += ["--depth", "1", "--branch", manifest["source_tag"]]
        run([*command, source, node])
        run(["git", "-C", node, "checkout", "--detach", manifest["source_revision"]])
    verify_source_files(node, manifest, manifest)
    return node


def bind_installation(node: Path, root: Path):
    path = node / "comfyui.json"
    if path.exists():
        current = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(current, dict) or Path(current.get("installation", "")).resolve() != root:
            raise RuntimeError("FreeVideo already points to a different installation; its binding was preserved.")
        return
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps({"installation": str(root)}, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def require_engine_stopped(engine_url: str):
    address = urlsplit(engine_url)
    port = address.port or (443 if address.scheme == "https" else 80)
    host = address.hostname
    if host == "localhost":
        loopback = ["127.0.0.1", "::1"] if socket.has_ipv6 else ["127.0.0.1"]
    else:
        try:
            local_ip = ipaddress.ip_address(host)
            loopback = [str(local_ip)] if local_ip.is_loopback else []
        except ValueError:
            loopback = []
    # Windows can time out when dialing a stopped loopback listener. An
    # exclusive bind checks the actual port without relying on that response.
    if loopback and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        try:
            for interface in loopback:
                family = socket.AF_INET6 if ":" in interface else socket.AF_INET
                with socket.socket(family, socket.SOCK_STREAM) as probe:
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    probe.bind((interface, port))
        except OSError as error:
            raise RuntimeError("ComfyUI's local port is still occupied. Finish jobs and close Studio and ComfyUI before upgrading.") from error
        return
    try:
        connection = socket.create_connection((host, port), timeout=2)
    except ConnectionRefusedError:
        return
    except OSError as error:
        raise RuntimeError("Could not confirm ComfyUI has stopped. Check the Studio engine connection.") from error
    with connection:
        raise RuntimeError("ComfyUI is still running. Finish jobs and close Studio and ComfyUI before upgrading.")


def upgrade(engine: Path, root: Path, *, source_dir=None,
            engine_url="http://127.0.0.1:8188") -> dict:
    """Replace an identified older node after verifying a complete staged checkout.

    Both releases pin the same runtime and video packs. The worker imports code
    from the active node via PYTHONPATH, so the private environment can stay in
    place. This mode never stops the running engine or bootstraps packages.
    """
    if platform.system() != "Windows":
        raise RuntimeError("This validated upgrade currently supports the local Windows NVIDIA GPU host.")
    engine, root = validate_layout(engine, root)
    manifest = read_manifest()
    node = engine / "custom_nodes" / manifest["node_directory"]
    upgrades = engine / ".h3studio-freevideo-upgrades"
    if not node.resolve().is_relative_to(engine) or not upgrades.resolve().is_relative_to(engine):
        raise RuntimeError("The FreeVideo node and its backup must be inside this ComfyUI installation.")
    require_engine_stopped(engine_url)
    lock = _try_lock(upgrades / "upgrade.lock")
    if lock is None:
        raise RuntimeError("A FreeVideo upgrade is already running.")
    try:
        return upgrade_locked(engine, root, node, upgrades, manifest, source_dir, engine_url)
    finally:
        lock.close()


def upgrade_locked(engine, root, node, upgrades, manifest, source_dir, engine_url):
    old = freevideo_runtime_status(engine)
    if not old["ready"] or old.get("root") != str(root):
        raise RuntimeError("The existing FreeVideo runtime is not verified for this engine and runtime folder.")
    if old["source_revision"] == manifest["source_revision"]:
        ensure_source(engine, manifest)
        return old
    prior = old["source_revision"]
    if (not pinned_release(manifest, prior) or not (node / ".git").is_dir()
            or git_output(node, "rev-parse", "HEAD") != prior
            or git_output(node, "status", "--porcelain", "--untracked-files=no")):
        raise RuntimeError("The existing FreeVideo checkout differs from the supported prior release.")

    receipt_path = root / "h3studio-install.json"
    previous_receipt = receipt_path.read_bytes()
    receipt = json.loads(previous_receipt)
    if (receipt.get("model_revision") != manifest["model_revision"]
            or receipt.get("prepared_revision") != manifest["prepared_revision"]):
        raise RuntimeError("The runtime and video packs are not the pinned versions for this upgrade.")

    directory = Path(tempfile.mkdtemp(prefix="upgrade-", dir=upgrades))
    staged = ensure_source(directory, manifest, source_dir=source_dir)
    bind_installation(staged, root)
    backup_node = directory / "previous-node"
    backup_receipt = directory / "previous-install.json"
    backup_receipt.write_bytes(previous_receipt)
    receipt.update(source_revision=manifest["source_revision"], release=manifest["release"],
                   upgraded_from=prior, upgraded_at=datetime.now(timezone.utc).isoformat())

    # Recheck immediately before replacing anything after network or disk work.
    require_engine_stopped(engine_url)
    receipt_temp = root / "h3studio-upgrade-receipt.tmp"
    receipt_temp.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    node.rename(backup_node)
    try:
        staged.rename(node)
        receipt_temp.replace(receipt_path)
        status = freevideo_runtime_status(engine)
        if not status["ready"] or not status["preview_compatible"]:
            raise RuntimeError("FreeVideo did not pass verification after the upgrade.")
    except BaseException:
        if node.exists():
            node.rename(directory / "unverified-node")
        backup_node.rename(node)
        receipt_temp.write_bytes(previous_receipt)
        receipt_temp.replace(receipt_path)
        raise
    return {**receipt, **status, "upgrade_backup": str(directory)}


def verified_download(url, target: Path, size: int, checksum: str, *, opener=urllib.request.urlopen):
    """Resume a pinned official HTTPS wheel without relying on Schannel curl.

    Normal Python TLS certificate verification remains enabled. A complete
    artifact is published only after both the expected size and SHA-256 match.
    """
    if not url.startswith("https://download.pytorch.org/"):
        raise ValueError("Unexpected GPU runtime download host.")
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.stat().st_size != size or file_sha256(target) != checksum:
            raise RuntimeError("A different cached runtime wheel was preserved.")
        return target
    partial = target.with_name(target.name + ".h3studio.partial")
    current = partial.stat().st_size if partial.exists() else 0
    if current > size:
        raise RuntimeError("An oversized partial runtime wheel was preserved.")
    if current < size:
        headers = {"User-Agent": "H3Studio-FreeVideo-Installer/1"}
        if current:
            headers["Range"] = f"bytes={current}-"
        request = urllib.request.Request(url, headers=headers)
        with opener(request, timeout=60) as response:
            if current and response.status != 206:
                raise RuntimeError("Server did not honor a partial wheel resume; existing bytes were preserved.")
            if current and not response.headers.get("Content-Range", "").startswith(f"bytes {current}-"):
                raise RuntimeError("Unexpected wheel resume response.")
            mode = "ab" if current else "wb"
            print(f"Downloading pinned GPU runtime: {target.name} ({size / 1e9:.2f} GB)", flush=True)
            last = time.monotonic()
            with partial.open(mode) as output:
                while block := response.read(4 * 1024 * 1024):
                    output.write(block)
                    current += len(block)
                    if current > size:
                        raise RuntimeError("The runtime download exceeded the expected size.")
                    if time.monotonic() - last >= 10:
                        print(f"Runtime download {current / size:.0%}: {target.name}", flush=True)
                        last = time.monotonic()
    if partial.stat().st_size != size or file_sha256(partial) != checksum:
        raise RuntimeError("Runtime wheel verification failed; partial download was retained.")
    partial.replace(target)
    return target


def prefetch_gpu_wheels(node: Path, root: Path):
    catalog = json.loads((node / "freevideo_engine/torch_downloads.json").read_text(encoding="utf-8"))
    wanted = {"torch==2.13.0+cu130", "torchvision==0.28.0+cu130", "torchaudio==2.11.0+cu130"}
    rows = [row for row in catalog["windows_cp312"] if row["package"] + "==" + row["version"] in wanted]
    if len(rows) != 3:
        raise RuntimeError("Pinned Windows runtime catalog is incomplete.")
    for row in rows:
        verified_download(row["sources"]["official"], root / "downloads/torch-wheels" / row["filename"],
                          row["bytes"], row["sha256"])


def bootstrap_command(python: Path, node: Path, engine: Path, root: Path, *, plan=False, probe_gate=None) -> list[str]:
    command = [str(python), "-X", "utf8", "-u", str(Path(__file__).with_name("freevideo_bootstrap.py")),
               "--source-dir", str(node)]
    if probe_gate is not None:
        command += ["--probe-gate", str(probe_gate)]
    command += ["--", "--root", str(root),
               "--environment", "unified", "--prepared-format", "int8", "--model-source", "prepared",
               "--reuse-models", str(engine / "models"), "--no-launch", "--network", "official"]
    if plan:
        command += ["--plan", "--json"]
    else:
        command += ["--plain", "--no-color", "--yes", "--accept-model-license"]
    return command


def install(engine: Path, root: Path, *, source_dir=None, plan=False, probe_gate=None, runner=run) -> dict:
    if platform.system() != "Windows":
        raise RuntimeError("This validated installer currently supports the local Windows NVIDIA GPU host.")
    engine, root = validate_layout(engine, root)
    manifest = read_manifest()
    node = ensure_source(engine, manifest, source_dir=source_dir)
    root.mkdir(parents=True, exist_ok=True)
    bind_installation(node, root)
    # Upstream controls only its own isolated interpreter/encoder library. Its
    # --no-launch mode cannot open or upgrade our existing ComfyUI server.
    env = dict(os.environ, FREEVIDEO_HOME=str(root), PYTHONPATH=str(node),
               PYTHONUNBUFFERED="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8", NO_COLOR="1")
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX", "PYTHONHOME"):
        env.pop(name, None)
    if not plan:
        prefetch_gpu_wheels(node, root)
    runner(bootstrap_command(Path(sys.executable), node, engine, root, plan=plan, probe_gate=probe_gate), cwd=node, env=env)
    if plan:
        return {"planned": True, "root": str(root), "node": str(node), "core_updated": False}
    machine = json.loads((root / "machine.json").read_text(encoding="utf-8"))
    if machine.get("ready") is not True:
        raise RuntimeError("FreeVideo setup did not finish; retained files can be resumed.")
    cache_manifest = Path(machine["cache"]) / "manifest.json"
    if file_sha256(cache_manifest) != manifest["prepared_manifest_sha256"]:
        raise RuntimeError("The prepared VDN model does not match the pinned pack.")
    receipt = {"status": "verified", "installed_at": datetime.now(timezone.utc).isoformat(),
               "release": manifest["release"],
               "source_revision": manifest["source_revision"], "model_revision": manifest["model_revision"],
               "prepared_revision": manifest["prepared_revision"],
               "prepared_manifest_sha256": manifest["prepared_manifest_sha256"],
               "core_updated": False, "existing_models_replaced": False}
    path = root / "h3studio-install.json"
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    temp.replace(path)
    status = freevideo_runtime_status(engine)
    if not status["ready"]:
        raise RuntimeError(status["error"])
    return {**receipt, **status}


def install_fast_pack(engine: Path, root: Path, *, runner=run) -> dict:
    """Download the optional Fast adapter through the pinned upstream verifier."""
    if platform.system() != "Windows":
        raise RuntimeError("This validated installer currently supports the local Windows NVIDIA GPU host.")
    engine, root = validate_layout(engine, root)
    manifest = read_manifest()
    status = freevideo_runtime_status(engine)
    if (not status["ready"] or not status.get("fast_compatible")
            or status.get("root") != str(root)):
        raise RuntimeError("Upgrade the verified FreeVideo runtime before installing its optional Fast quality pack.")
    node = ensure_source(engine, manifest)
    machine = json.loads((root / "machine.json").read_text(encoding="utf-8"))
    # The official downloader checks every file against the SHA-256-pinned
    # catalog; keep it in the existing private model root and environment.
    script = """import sys
from pathlib import Path
from freevideo_engine import fast_pack
model = Path(sys.argv[1])
root = Path(sys.argv[2])
fast_pack.install(model, progress=lambda value: print(value, flush=True), engine_root=root)
if not fast_pack.present(model):
    raise RuntimeError("Fast pack verification did not finish")
"""
    env = dict(os.environ, FREEVIDEO_HOME=str(root), PYTHONPATH=str(node),
               PYTHONUNBUFFERED="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8", NO_COLOR="1")
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX", "PYTHONHOME"):
        env.pop(name, None)
    runner([machine["python"], "-X", "utf8", "-u", "-c", script, machine["model_root"], str(root)], cwd=node, env=env)
    return {**status, "fast_pack_ready": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-dir", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    parser.add_argument("--source-dir", type=Path, help="Reuse the exact pinned upstream Git checkout.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="Only prepare the source and print the official install preflight.")
    mode.add_argument("--upgrade", action="store_true", help="Upgrade the verified previous release with the engine stopped.")
    mode.add_argument("--install-fast", action="store_true", help="Download and verify the optional Fast quality pack.")
    parser.add_argument("--probe-gate", type=Path, help="Wait for this coordination file before the final GPU kernel probes.")
    args = parser.parse_args(argv)
    app = Path(__file__).resolve().parent
    settings = SettingsStore(app / "config.json", app)
    if args.engine_dir is None:
        if settings.load_error or settings.current.mode != "local":
            raise RuntimeError("Run setup_freevideo.bat on the local GPU host.")
        engine = Path(settings.current.comfy_dir)
    else:
        engine = args.engine_dir
    root = args.runtime_dir or app / "data/freevideo_runtime"
    if args.upgrade:
        result = upgrade(engine, root, source_dir=args.source_dir, engine_url=settings.current.local_base_url)
    elif args.install_fast:
        result = install_fast_pack(engine, root)
    else:
        result = install(engine, root, source_dir=args.source_dir, plan=args.plan, probe_gate=args.probe_gate)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    if not args.plan:
        print("FreeVideo runtime verified. Restart ComfyUI and Studio when the generation queue is empty.", flush=True)
    return result


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Upstream keeps detailed local setup logs. Avoid signed download URLs
        # or credentials from an unexpected downloader exception in UI output.
        detail = str(error) if type(error) is RuntimeError else type(error).__name__
        print(f"[ERROR] FreeVideo installation did not finish ({detail}). Check retained installation files and setup logs.", flush=True)
        raise SystemExit(1) from None
