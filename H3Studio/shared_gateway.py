from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import socket
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from queue_snapshot import fetch_queue_snapshot
from queue_cancel import QueueCancelError, cancel_queue_prompt
from freevideo_preview_output import freevideo_preview_api_ready, freevideo_staged_output, freevideo_staged_path
from freevideo_runtime import freevideo_fast_api_ready


SAFE_NAME = re.compile(r"[^\w\-\u4e00-\u9fff]+", re.UNICODE)
ACTIVE_QUEUE_KEYS = {"queue_running", "queue_pending"}


class GatewayError(ValueError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_label(value: Any) -> str:
    label = " ".join(str(value or "").split())
    if not label:
        raise GatewayError("請輸入使用者名稱。")
    if len(label) > 60:
        raise GatewayError("使用者名稱最多 60 個字。")
    return label


class GatewayStore:
    def __init__(self, data_dir: Path):
        self.config_path = data_dir / "shared_gateway.json"
        self.state_path = data_dir / "shared_gateway_state.json"
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config = self._load_config()
        self.state = self._load_state()

    def _load_config(self) -> dict[str, Any]:
        defaults = {
            "enabled": False,
            "host": "0.0.0.0",
            "port": 8190,
            "upstream_url": "http://127.0.0.1:8188",
            "salt": secrets.token_hex(32),
            "users": [],
        }
        if not self.config_path.exists():
            self._write(self.config_path, defaults)
            return defaults
        try:
            payload = json.loads(self.config_path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError
            result = {**defaults, **payload}
            result["users"] = payload.get("users") if isinstance(payload.get("users"), list) else []
            return result
        except (OSError, json.JSONDecodeError, ValueError):
            return defaults

    def _load_state(self) -> dict[str, Any]:
        keys = ("prompt_owners", "voice_job_owners", "voice_asset_owners", "voice_client_jobs")
        if not self.state_path.exists():
            return {key: {} for key in keys}
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
            return {
                key: payload[key] if isinstance(payload, dict) and isinstance(payload.get(key), dict) else {}
                for key in keys
            }
        except (OSError, json.JSONDecodeError):
            return {key: {} for key in keys}

    @staticmethod
    def _write(path: Path, payload: dict[str, Any]) -> None:
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)

    def save_config(self) -> None:
        self._write(self.config_path, self.config)

    def save_state(self) -> None:
        owners = self.state.setdefault("prompt_owners", {})
        if len(owners) > 10_000:
            self.state["prompt_owners"] = dict(list(owners.items())[-8_000:])
        self._write(self.state_path, self.state)

    def _token_hash(self, token: str) -> str:
        return hashlib.sha256((str(self.config["salt"]) + token).encode("utf-8")).hexdigest()

    def authenticate(self, token: str) -> dict[str, Any] | None:
        if not token:
            return None
        digest = self._token_hash(token)
        for user in self.config.get("users", []):
            if user.get("enabled", True) and hmac.compare_digest(str(user.get("token_hash") or ""), digest):
                return user
        return None

    def list_users(self) -> list[dict[str, Any]]:
        return [
            {key: user.get(key) for key in ("id", "name", "enabled", "created_at", "updated_at")}
            for user in self.config.get("users", [])
        ]

    def create_user(self, name: Any) -> tuple[dict[str, Any], str]:
        label = clean_label(name)
        user_id = uuid.uuid4().hex[:16]
        token = "h3g_" + secrets.token_urlsafe(32)
        user = {
            "id": user_id,
            "name": label,
            "token_hash": self._token_hash(token),
            "enabled": True,
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        self.config.setdefault("users", []).append(user)
        self.save_config()
        return self.list_users()[-1], token

    def find_user(self, user_id: str) -> dict[str, Any]:
        user = next((item for item in self.config.get("users", []) if item.get("id") == user_id), None)
        if not user:
            raise GatewayError("找不到共享引擎使用者。")
        return user

    def rotate_user(self, user_id: str) -> tuple[dict[str, Any], str]:
        user = self.find_user(user_id)
        token = "h3g_" + secrets.token_urlsafe(32)
        user.update({"token_hash": self._token_hash(token), "enabled": True, "updated_at": utc_now()})
        self.save_config()
        public = next(item for item in self.list_users() if item["id"] == user_id)
        return public, token

    def set_user_enabled(self, user_id: str, enabled: bool) -> dict[str, Any]:
        user = self.find_user(user_id)
        user.update({"enabled": bool(enabled), "updated_at": utc_now()})
        self.save_config()
        return next(item for item in self.list_users() if item["id"] == user_id)

    def set_prompt_owner(self, prompt_id: str, user_id: str) -> None:
        self.state.setdefault("prompt_owners", {})[prompt_id] = {
            "user_id": user_id,
            "created_at": utc_now(),
        }
        self.save_state()

    def owns_prompt(self, prompt_id: str, user_id: str) -> bool:
        entry = self.state.get("prompt_owners", {}).get(prompt_id)
        return isinstance(entry, dict) and entry.get("user_id") == user_id

    def freevideo_output(self, prompt_id: str, user_id: str) -> tuple[str, dict[str, str]] | None:
        if not self.owns_prompt(prompt_id, user_id):
            return None
        saved = self.state["prompt_owners"][prompt_id].get("freevideo_output")
        if not isinstance(saved, dict):
            return None
        stage, output = saved.get("stage"), saved.get("output")
        if stage in ("preview", "refine") and freevideo_staged_path(output):
            return stage, output
        return None

    def record_freevideo_output(self, prompt_id: str, user_id: str, stage: str, output: dict[str, str]) -> None:
        if self.owns_prompt(prompt_id, user_id):
            self.state["prompt_owners"][prompt_id]["freevideo_output"] = {"stage": stage, "output": output}
            self.save_state()

    def update_settings(self, enabled: bool, port: Any) -> None:
        try:
            parsed_port = int(port)
        except (TypeError, ValueError) as error:
            raise GatewayError("Gateway 連接埠格式錯誤。") from error
        if not 1024 <= parsed_port <= 65535:
            raise GatewayError("Gateway 連接埠必須在 1024 到 65535 之間。")
        if parsed_port in {8188, 8787}:
            raise GatewayError("Gateway 不可使用 ComfyUI 或 H3 Studio 已占用的連接埠。")
        self.config.update({"enabled": bool(enabled), "port": parsed_port})
        self.save_config()


class SharedComfyGateway:
    def __init__(self, data_dir: Path, *, voice_installer=None, voice_jobs=None, voice_assets=None):
        self.store = GatewayStore(data_dir)
        self.voice_installer = voice_installer
        self.voice_jobs = voice_jobs
        self.voice_assets = voice_assets
        self.runner: web.AppRunner | None = None
        self.site: web.TCPSite | None = None
        self.last_error = ""
        self.upload_dir = data_dir / "gateway_uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.submit_lock = asyncio.Lock()

    @property
    def upstream_url(self) -> str:
        return str(self.store.config.get("upstream_url") or "http://127.0.0.1:8188").rstrip("/")

    @property
    def running(self) -> bool:
        return self.runner is not None

    @staticmethod
    def local_addresses(port: int) -> list[str]:
        values = {f"http://127.0.0.1:{port}"}
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                address = info[4][0]
                if not address.startswith("127.") and address != "0.0.0.0":
                    values.add(f"http://{address}:{port}")
        except OSError:
            pass
        return sorted(values, key=lambda value: value.startswith("http://127."))

    def public_status(self) -> dict[str, Any]:
        port = int(self.store.config.get("port") or 8190)
        return {
            "enabled": bool(self.store.config.get("enabled")),
            "running": self.running,
            "port": port,
            "upstream_url": self.upstream_url,
            "urls": self.local_addresses(port),
            "users": self.store.list_users(),
            "last_error": self.last_error,
        }

    async def apply_settings(self, enabled: bool, port: Any) -> dict[str, Any]:
        old_port = int(self.store.config.get("port") or 8190)
        self.store.update_settings(enabled, port)
        new_port = int(self.store.config["port"])
        if self.running and (not enabled or old_port != new_port):
            await self.stop()
        if enabled and not self.running:
            await self.start()
        return self.public_status()

    async def start_if_enabled(self) -> None:
        if self.store.config.get("enabled"):
            try:
                await self.start()
            except Exception as error:
                self.last_error = str(error)

    async def start(self) -> None:
        if self.running:
            return
        app = self.create_app()
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        try:
            site = web.TCPSite(
                runner,
                str(self.store.config.get("host") or "0.0.0.0"),
                int(self.store.config.get("port") or 8190),
            )
            await site.start()
        except Exception:
            await runner.cleanup()
            raise
        self.runner = runner
        self.site = site
        self.last_error = ""

    async def stop(self) -> None:
        runner = self.runner
        self.runner = None
        self.site = None
        if runner:
            await runner.cleanup()

    async def wait_for_engine_idle(self, cancel_event):
        """Drain accepted Comfy work while the host voice manager holds its GPU lock."""
        if not self.running and not self.store.config.get("enabled"):
            return
        # An already accepted POST must finish before the queue can prove idle.
        async with self.submit_lock:
            pass
        while True:
            if cancel_event.is_set():
                raise asyncio.CancelledError
            snapshot = await fetch_queue_snapshot(self.upstream_url)
            if not snapshot.get("available"):
                raise GatewayError("無法確認 GPU 主機的影片佇列，請先啟動主機 ComfyUI 再產生共享語音。")
            if not snapshot["running_count"] and not snapshot["pending_count"]:
                return
            try:
                await asyncio.wait_for(cancel_event.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass

    def create_app(self) -> web.Application:
        app = web.Application(client_max_size=3 * 1024**3)
        app.router.add_get("/system_stats", self.proxy_system_stats)
        app.router.add_get("/queue", self.proxy_queue)
        app.router.add_get("/object_info/{tail:.*}", self.proxy_object_info)
        app.router.add_get("/freevideo/setup", self.proxy_freevideo_readiness)
        app.router.add_post("/upload/image", self.proxy_upload)
        app.router.add_post("/prompt", self.proxy_prompt)
        app.router.add_get("/history/{prompt_id}", self.proxy_history)
        app.router.add_get("/view", self.proxy_view)
        app.router.add_post("/interrupt", self.proxy_interrupt)
        app.router.add_post("/api/jobs/{prompt_id}/cancel", self.proxy_interrupt)
        app.router.add_get("/ws", self.proxy_websocket)
        from gateway_voice import register_gateway_voice
        register_gateway_voice(app, self)
        return app

    def _authenticated_user(self, request: web.Request) -> dict[str, Any]:
        authorization = request.headers.get("Authorization", "")
        token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
        token = token or request.headers.get("X-H3-Access-Token", "").strip()
        user = self.store.authenticate(token)
        if not user:
            raise web.HTTPUnauthorized(
                text=json.dumps({"error": "共享引擎金鑰無效或已停用。"}, ensure_ascii=False),
                content_type="application/json",
            )
        return user

    async def _forward_json_get(self, request: web.Request, path: str) -> web.Response:
        self._authenticated_user(request)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
                async with session.get(f"{self.upstream_url}{path}", params=request.query) as response:
                    body = await response.read()
                    return web.Response(body=body, status=response.status, content_type=response.content_type)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise web.HTTPBadGateway(
                text=json.dumps({"error": f"無法連線 GPU 主機上的 ComfyUI：{error}"}, ensure_ascii=False),
                content_type="application/json",
            ) from error

    async def proxy_system_stats(self, request: web.Request) -> web.Response:
        return await self._forward_json_get(request, "/system_stats")

    async def proxy_queue(self, request: web.Request) -> web.Response:
        user = self._authenticated_user(request)
        snapshot = await fetch_queue_snapshot(self.upstream_url, timeout=2.5)
        for key in ("running", "pending"):
            for row in snapshot[key]:
                if not self.store.owns_prompt(row["prompt_id"], str(user["id"])):
                    row["prompt_id"] = None
        return web.json_response(snapshot)

    async def proxy_object_info(self, request: web.Request) -> web.Response:
        tail = request.match_info.get("tail", "").strip("/")
        return await self._forward_json_get(request, f"/object_info/{tail}" if tail else "/object_info")

    async def proxy_freevideo_readiness(self, request: web.Request) -> web.Response:
        """Expose readiness, never the upstream setup token, paths or controls."""
        self._authenticated_user(request)
        ready = False
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=1.5), trust_env=False) as session:
                # Deliberately omit client query parameters: setup discovery can
                # otherwise accept a local installation/download path.
                async with session.get(f"{self.upstream_url}/freevideo/setup", allow_redirects=False) as response:
                    if response.status == 200:
                        state = await response.json()
                        ready = isinstance(state, dict) and state.get("ready") is True
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, UnicodeError):
            pass
        result = {"ready": ready}
        if ready:
            preview, fast = await asyncio.gather(freevideo_preview_api_ready(self.upstream_url),
                                                 freevideo_fast_api_ready(self.upstream_url, require_compatible=True))
            if preview:
                result["preview_supported"] = True
            if fast:
                result["fast_supported"] = True
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    async def proxy_upload(self, request: web.Request) -> web.Response:
        user = self._authenticated_user(request)
        reader = await request.multipart()
        filename = "asset.bin"
        content_type = "application/octet-stream"
        upstream_type = "input"
        requested_subfolder = "assets"
        temporary = self.upload_dir / f"{uuid.uuid4().hex}.upload"
        received = False
        try:
            with temporary.open("wb") as handle:
                async for part in reader:
                    if part.name == "image":
                        filename = Path(part.filename or filename).name
                        content_type = part.headers.get("Content-Type", content_type)
                        received = True
                        while chunk := await part.read_chunk(1024**2):
                            handle.write(chunk)
                    elif part.name == "type":
                        upstream_type = (await part.text()).strip() or "input"
                    elif part.name == "subfolder":
                        requested_subfolder = (await part.text()).strip() or "assets"
            if not received:
                raise web.HTTPBadRequest(text='{"error":"沒有收到素材檔案。"}', content_type="application/json")
            safe_subfolder = SAFE_NAME.sub("_", requested_subfolder.replace("\\", "/")).strip("_/") or "assets"
            forced_subfolder = f"H3Gateway/{user['id']}/{safe_subfolder}"
            timeout = aiohttp.ClientTimeout(total=3600)
            with temporary.open("rb") as handle:
                form = aiohttp.FormData()
                form.add_field("image", handle, filename=filename, content_type=content_type)
                form.add_field("type", upstream_type)
                form.add_field("subfolder", forced_subfolder)
                form.add_field("overwrite", "true")
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(f"{self.upstream_url}/upload/image", data=form) as response:
                        body = await response.read()
                        return web.Response(body=body, status=response.status, content_type=response.content_type)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _mapped_client_id(user_id: str, client_id: str) -> str:
        digest = hashlib.sha256(client_id.encode("utf-8")).hexdigest()[:20]
        return f"h3g-{user_id}-{digest}"

    @staticmethod
    def _safe_output_name(value: Any) -> str:
        final = str(value or "output").replace("\\", "/").split("/")[-1]
        final = SAFE_NAME.sub("_", final).strip("_.")
        return final or "output"

    @staticmethod
    def _validate_freevideo_media(inputs: dict[str, Any], prefix: str) -> None:
        serialized = inputs.get("assets", "[]")
        if not isinstance(serialized, str) or len(serialized) > 128 * 1024:
            raise GatewayError("FreeVideo 素材必須是可驗證的已上傳素材清單。")
        try:
            rows = json.loads(serialized)
        except (json.JSONDecodeError, ValueError, RecursionError):
            raise GatewayError("FreeVideo 素材清單格式錯誤。") from None
        if not isinstance(rows, list) or len(rows) > 32:
            raise GatewayError("FreeVideo 素材清單最多 32 項。")
        for row in rows:
            name = row.get("file") if isinstance(row, dict) else None
            if (not isinstance(name, str) or not name.startswith(prefix)
                    or "\\" in name or ":" in name or any(ord(char) < 32 for char in name)
                    or any(part in {"", ".", ".."} or part.rstrip(" .") != part for part in name.split("/"))):
                raise GatewayError("FreeVideo 只能讀取這個使用者經 Gateway 上傳的素材，不可使用絕對路徑或跨使用者路徑。")

    def _rewrite_workflow(
        self, workflow: dict[str, Any], user_id: str, *, freevideo_refine_from: str | None = None,
    ) -> dict[str, Any]:
        rewritten = json.loads(json.dumps(workflow))
        prefix = f"H3Gateway/{user_id}/"
        matched_refinement = False
        for node_id, node in rewritten.items():
            if not isinstance(node, dict):
                continue
            class_type = str(node.get("class_type") or "")
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                continue
            if class_type.startswith("Save") and "filename_prefix" in inputs:
                inputs["filename_prefix"] = prefix + self._safe_output_name(inputs.get("filename_prefix"))
            if class_type == "FreeVideoMedia":
                self._validate_freevideo_media(inputs, prefix)
            if class_type == "FreeVideoGenerate":
                continuation = inputs.get("continue_from")
                if continuation is not None and (not isinstance(continuation, str) or continuation.strip()):
                    raise GatewayError("遠端 FreeVideo 尚未開放從既有影片延長。")
                refinement = inputs.get("refine_from")
                if refinement is not None and (not isinstance(refinement, str) or refinement.strip()):
                    if (node_id != "2" or not freevideo_refine_from or refinement != freevideo_refine_from
                            or inputs.get("preview") is not False or inputs.get("two_pass") is not True):
                        raise GatewayError("只能接續已確認的本人 FreeVideo 預覽。")
                    inputs["refine_from"] = freevideo_refine_from
                    matched_refinement = True
            if class_type in {"LoadImage", "LoadVideo", "LoadAudio"}:
                for field in ("image", "file", "audio"):
                    value = inputs.get(field)
                    if isinstance(value, str) and not value.replace("\\", "/").startswith(prefix):
                        raise GatewayError("工作流嘗試讀取其他使用者或未經 Gateway 上傳的素材。")
        if freevideo_refine_from and not matched_refinement:
            raise GatewayError("缺少對應的 FreeVideo 精修設定。")
        return rewritten

    async def _owned_freevideo_output(
        self, prompt_id: Any, user_id: str,
    ) -> tuple[str, dict[str, str]] | None:
        if (not isinstance(prompt_id, str)
                or not re.fullmatch(r"[0-9a-fA-F-]{32,36}", prompt_id)
                or not self.store.owns_prompt(prompt_id, user_id)):
            return None
        saved = self.store.freevideo_output(prompt_id, user_id)
        if saved is not None:
            return saved
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), trust_env=False) as session:
                async with session.get(f"{self.upstream_url}/history/{prompt_id}", allow_redirects=False) as response:
                    if response.status != 200:
                        return None
                    history = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, UnicodeError):
            return None
        entry = history.get(prompt_id) if isinstance(history, dict) else None
        for stage in ("preview", "refine"):
            output = freevideo_staged_output(entry, stage=stage)
            if output is not None:
                self.store.record_freevideo_output(prompt_id, user_id, stage, output)
                return stage, output
        return None

    async def proxy_prompt(self, request: web.Request) -> web.Response:
        user = self._authenticated_user(request)
        try:
            payload = await request.json()
            workflow = payload.get("prompt") if isinstance(payload, dict) else None
            if not isinstance(workflow, dict):
                raise GatewayError("ComfyUI 工作流格式錯誤。")
            preview_prompt_id = payload.pop("h3studio_freevideo_preview_prompt_id", None)
            refined_path = None
            if preview_prompt_id is not None:
                owned = await self._owned_freevideo_output(preview_prompt_id, str(user["id"]))
                if owned is None or owned[0] != "preview":
                    raise GatewayError("找不到可以接續精修的本人 FreeVideo 預覽。")
                refined_path = freevideo_staged_path(owned[1])
            original_client_id = str(payload.get("client_id") or uuid.uuid4().hex)
            forwarded = {
                **payload,
                "prompt": self._rewrite_workflow(workflow, str(user["id"]), freevideo_refine_from=refined_path),
                "client_id": self._mapped_client_id(str(user["id"]), original_client_id),
            }
            async with self.submit_lock:
                if self.voice_jobs is not None and self.voice_jobs.gpu_lock.locked():
                    return web.json_response({"error": "GPU 主機正在處理其他 Studio 工作，請稍候。",
                                              "code": "host_gpu_busy", "retryable": True}, status=409)
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
                    async with session.post(f"{self.upstream_url}/prompt", json=forwarded) as response:
                        body = await response.read()
                        if response.status == 200:
                            result = json.loads(body)
                            prompt_id = str(result.get("prompt_id") or "")
                            if prompt_id:
                                self.store.set_prompt_owner(prompt_id, str(user["id"]))
                        return web.Response(body=body, status=response.status, content_type=response.content_type)
        except (json.JSONDecodeError, GatewayError) as error:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": str(error)}, ensure_ascii=False), content_type="application/json"
            ) from error

    async def proxy_history(self, request: web.Request) -> web.Response:
        user = self._authenticated_user(request)
        prompt_id = request.match_info["prompt_id"]
        if not self.store.owns_prompt(prompt_id, str(user["id"])):
            raise web.HTTPNotFound(text='{"error":"找不到這筆工作。"}', content_type="application/json")
        return await self._forward_json_get(request, f"/history/{prompt_id}")

    async def proxy_view(self, request: web.Request) -> web.StreamResponse:
        user = self._authenticated_user(request)
        subfolder = str(request.query.get("subfolder") or "").replace("\\", "/").strip("/")
        required_prefix = f"H3Gateway/{user['id']}"
        params = request.query
        if not (subfolder == required_prefix or subfolder.startswith(required_prefix + "/")):
            supplied = {key: request.query.get(key) for key in ("subfolder", "filename", "type")}
            owned = None
            if freevideo_staged_path(supplied):
                owned = await self._owned_freevideo_output(request.headers.get("X-H3-Prompt-ID"), str(user["id"]))
            if owned is None or supplied != owned[1]:
                raise web.HTTPNotFound(text='{"error":"找不到這個輸出檔案。"}', content_type="application/json")
            params = owned[1]
        timeout = aiohttp.ClientTimeout(total=1800)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{self.upstream_url}/view", params=params) as response:
                headers = {}
                if response.headers.get("Content-Length"):
                    headers["Content-Length"] = response.headers["Content-Length"]
                stream = web.StreamResponse(status=response.status, headers=headers)
                stream.content_type = response.content_type
                await stream.prepare(request)
                async for chunk in response.content.iter_chunked(1024**2):
                    await stream.write(chunk)
                await stream.write_eof()
                return stream

    async def proxy_interrupt(self, request: web.Request) -> web.Response:
        user = self._authenticated_user(request)
        prompt_id = request.match_info.get("prompt_id") or request.headers.get("X-H3-Prompt-ID", "").strip()
        if not prompt_id or not self.store.owns_prompt(prompt_id, str(user["id"])):
            raise web.HTTPNotFound(text='{"error":"找不到這筆工作。"}', content_type="application/json")
        try:
            cancelled = await cancel_queue_prompt(self.upstream_url, prompt_id)
        except QueueCancelError as error:
            return web.json_response({"error": str(error)}, status=error.status)
        return web.json_response({"cancelled": cancelled})

    async def proxy_websocket(self, request: web.Request) -> web.WebSocketResponse:
        user = self._authenticated_user(request)
        original_client_id = str(request.query.get("clientId") or "")
        mapped = self._mapped_client_id(str(user["id"]), original_client_id)
        client_ws = web.WebSocketResponse(heartbeat=30)
        await client_ws.prepare(request)
        upstream_ws_url = self.upstream_url.replace("http://", "ws://").replace("https://", "wss://")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None)) as session:
                async with session.ws_connect(f"{upstream_ws_url}/ws?clientId={mapped}", heartbeat=30) as upstream_ws:
                    async def upstream_to_client() -> None:
                        async for message in upstream_ws:
                            if message.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    event = json.loads(message.data)
                                except (json.JSONDecodeError, ValueError):
                                    event = None
                                if isinstance(event, dict) and event.get("type") == "freevideo_progress":
                                    data = event.get("data")
                                    prompt_id = data.get("prompt_id") if isinstance(data, dict) else None
                                    if not isinstance(prompt_id, str) or not self.store.owns_prompt(prompt_id, str(user["id"])):
                                        continue
                                await client_ws.send_str(message.data)
                            elif message.type == aiohttp.WSMsgType.BINARY:
                                await client_ws.send_bytes(message.data)
                            elif message.type in {aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR}:
                                break

                    async def client_to_upstream() -> None:
                        async for message in client_ws:
                            if message.type == aiohttp.WSMsgType.TEXT:
                                await upstream_ws.send_str(message.data)
                            elif message.type == aiohttp.WSMsgType.BINARY:
                                await upstream_ws.send_bytes(message.data)
                            elif message.type in {aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR}:
                                break

                    tasks = [asyncio.create_task(upstream_to_client()), asyncio.create_task(client_to_upstream())]
                    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for task in pending:
                        task.cancel()
                    await asyncio.gather(*done, *pending, return_exceptions=True)
        finally:
            await client_ws.close()
        return client_ws
