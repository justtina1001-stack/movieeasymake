"""Real loopback startup checks; never touch the user's Studio ports or data."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import app as studio
import studio_startup as startup
from studio_runtime_identity import current_studio_identity, studio_data_directory, studio_source_fingerprint, studio_workspace_fingerprint


class StudioStartupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="studio-preflight-test-")
        self.addCleanup(temporary.cleanup)
        self.lock_file = Path(temporary.name) / "startup.lock"
        for name, value in (("PROBE_TIMEOUT", .15), ("CONNECT_TIMEOUT", .04),
                            ("LOCK_WAIT_TIMEOUT", .3), ("LOCK_RETRY_INTERVAL", .015)):
            override = patch.object(startup, name, value)
            override.start()
            self.addCleanup(override.stop)

    def listener(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(socket.SOMAXCONN)
        self.addCleanup(sock.close)
        return sock

    def free_port(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        return port

    def workspace(self):
        root = self.lock_file.parent / "H3Studio"
        root.mkdir()
        (root / "app.py").write_text("first backend version", encoding="utf-8")
        (root / "static").mkdir()
        (root / "static/index.html").write_text("first interface", encoding="utf-8")
        return root

    def version(self, root, **changes):
        # This intentionally is not the test process PID: an HTTP runtime must
        # not be rejected because its launcher wrapper had a different PID.
        return {**current_studio_identity(root), "pid": 987654321, "started_at": "2020-01-01T00:00:00Z", **changes}

    def server(self, body=startup.STUDIO_TITLE, status=200, *, redirect=None, gate=None, dribble=False,
               capabilities=None, capability_status=200, capability_redirect=None, capability_gate=None,
               version_body=None, version_status=200, version_redirect=None, version_gate=None,
               version_dribble=False):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_GET(self):
                requests.append(self.path)
                response_body, response_status, response_redirect, response_gate = body, status, redirect, gate
                if self.path == "/api/editor/capabilities":
                    response_body = body if capabilities is None else capabilities
                    response_status, response_redirect, response_gate = capability_status, capability_redirect, capability_gate
                elif self.path == "/api/studio/version":
                    response_body = body if version_body is None else version_body
                    response_status, response_redirect, response_gate = version_status, version_redirect, version_gate
                try:
                    if response_gate is not None:
                        response_gate.wait(2.5 if self.path == "/api/studio/version" else .8)
                    if dribble or (version_dribble and self.path == "/api/studio/version"):
                        self.connection.sendall(b"HTTP/1.1 200 OK\r\nX-Slow: ")
                        for _ in range(150 if version_dribble else 50):
                            self.connection.sendall(b"x")
                            time.sleep(.02)
                        return
                    self.send_response(response_status)
                    self.send_header("Content-Length", str(len(response_body)))
                    if response_redirect is not None:
                        self.send_header("Location", response_redirect)
                    self.end_headers()
                    self.wfile.write(response_body)
                except OSError:
                    pass  # The bounded probe is expected to close stalled peers.

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        worker.start()

        def stop():
            if gate is not None:
                gate.set()
            if capability_gate is not None:
                capability_gate.set()
            if version_gate is not None:
                version_gate.set()
            server.shutdown()
            server.server_close()
            worker.join(timeout=1)

        self.addCleanup(stop)
        return server.server_port, requests

    def plan(self, port, auto=False, **kwargs):
        result = startup.plan_startup(port, auto, lock_file=self.lock_file, **kwargs)
        if result.sock is not None:
            self.addCleanup(result.sock.close)
        if result.lock is not None:
            self.addCleanup(result.lock.close)
        return result

    def test_probe_only_root_page_and_bypasses_environment_proxies(self):
        port, requests = self.server()
        with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1",
                                     "ALL_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}):
            self.assertTrue(startup.probe_studio(port, timeout=.3))
        self.assertEqual(requests, ["/"])

    def test_matching_query_only_reads_the_version_endpoint_without_startup_side_effects(self):
        root = self.workspace()
        identity = self.version(root)
        port, requests = self.server(version_body=json.dumps(identity).encode())
        with (
            patch.object(startup, "plan_startup", side_effect=AssertionError("query must not start")),
            patch.object(startup, "_try_lock", side_effect=AssertionError("query must not lock")),
            patch.object(startup, "_reserve_port", side_effect=AssertionError("query must not bind")),
            patch.object(studio, "create_app", side_effect=AssertionError("query must not create engines")),
            patch.object(subprocess, "Popen", side_effect=AssertionError("query must not spawn")),
        ):
            self.assertEqual(startup.find_matching_running_studio(root, port, timeout=.3),
                             {"port": port, "pid": identity["pid"], "identity": identity})
        self.assertEqual(requests, ["/api/studio/version"])
        self.assertFalse(self.lock_file.exists())
        self.assertFalse((root / "data").exists())

    def test_matching_query_recomputes_disk_source_on_every_call(self):
        root = self.workspace()
        old = self.version(root)
        stale_port, requests = self.server(version_body=json.dumps(old).encode())
        self.assertIsNotNone(startup.find_matching_running_studio(root, stale_port, timeout=.3))
        (root / "app.py").write_text("second backend version", encoding="utf-8")
        self.assertIsNone(startup.find_matching_running_studio(root, stale_port, timeout=.3))
        fresh = self.version(root, pid=123)
        fresh_port, fresh_requests = self.server(version_body=json.dumps(fresh).encode())
        found = startup.find_matching_running_studio(root, fresh_port, timeout=.3)
        self.assertEqual(found["identity"]["source_fingerprint"], current_studio_identity(root)["source_fingerprint"])
        self.assertEqual(found["pid"], 123)
        self.assertEqual(requests, ["/api/studio/version"] * 2)
        self.assertEqual(fresh_requests, ["/api/studio/version"])

    def test_matching_query_rejects_other_identity_and_nonpositive_or_noninteger_pids(self):
        root = self.workspace()
        version = self.version(root)
        cases = [{**version, key: "wrong"} for key in ("studio", "source_fingerprint", "workspace_fingerprint")]
        cases += [{**version, "pid": value} for value in (None, 0, -1, True, False, "123", 123.0, [], {})]
        cases += [{key: value for key, value in version.items() if key != missing}
                  for missing in ("pid", "studio", "source_fingerprint", "workspace_fingerprint")]
        for identity in cases:
            with self.subTest(identity=identity):
                port, requests = self.server(version_body=json.dumps(identity).encode())
                self.assertIsNone(startup.find_matching_running_studio(root, port, timeout=.3))
                self.assertEqual(requests, ["/api/studio/version"])

    def test_matching_query_rejects_unhealthy_invalid_and_oversized_bodies(self):
        root = self.workspace()
        valid = json.dumps(self.version(root)).encode()
        cases = [(valid, 503), (b"not json", 200), (b"\xff", 200), (b"[]", 200),
                 (b"null", 200), (b"true", 200), (b"123", 200),
                 (valid + b" " * (8193 - len(valid)), 200)]
        for body, status in cases:
            with self.subTest(status=status, body=body[:60]):
                port, requests = self.server(version_body=body, version_status=status)
                self.assertIsNone(startup.find_matching_running_studio(root, port, timeout=.3))
                self.assertEqual(requests, ["/api/studio/version"])
        port, _ = self.server(version_body=valid + b" " * (8192 - len(valid)))
        self.assertIsNotNone(startup.find_matching_running_studio(root, port, timeout=.3))
        self.assertIsNone(startup.find_matching_running_studio(root, self.free_port(), timeout=.3))

    def test_matching_query_bypasses_proxies_and_does_not_follow_redirects(self):
        root = self.workspace()
        identity = self.version(root)
        proxy, proxy_requests = self.server(b"proxy must remain unused")
        target, target_requests = self.server(version_body=json.dumps(identity).encode())
        redirect, redirect_requests = self.server(version_status=302,
                                                  version_redirect=f"http://127.0.0.1:{target}/api/studio/version")
        url = f"http://127.0.0.1:{proxy}"
        environment = {key: url for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}
        environment.update(NO_PROXY="", no_proxy="")
        with patch.dict(os.environ, environment):
            self.assertIsNotNone(startup.find_matching_running_studio(root, target, timeout=.3))
            self.assertIsNone(startup.find_matching_running_studio(root, redirect, timeout=.3))
        self.assertEqual(proxy_requests, [])
        self.assertEqual(target_requests, ["/api/studio/version"])
        self.assertEqual(redirect_requests, ["/api/studio/version"])

    def test_matching_query_stalls_and_dripping_headers_obey_total_deadline(self):
        root = self.workspace()
        stalled, stalled_requests = self.server(version_gate=threading.Event())
        trickling, trickling_requests = self.server(version_dribble=True)
        for port, requests in ((stalled, stalled_requests), (trickling, trickling_requests)):
            with self.subTest(port=port):
                began = time.monotonic()
                self.assertIsNone(startup.find_matching_running_studio(root, port, timeout=.12))
                self.assertLess(time.monotonic() - began, .45)
                self.assertEqual(requests, ["/api/studio/version"])

    def test_matching_auto_query_checks_known_ports_concurrently_and_only_once(self):
        root = self.workspace()
        preferred, preferred_requests = self.server(version_gate=threading.Event())
        other, other_requests = self.server(version_gate=threading.Event())
        matching, matching_requests = self.server(version_body=json.dumps(self.version(root)).encode())
        with patch.object(startup, "AUTO_PORTS", (preferred, other, matching, matching)):
            began = time.monotonic()
            found = startup.find_matching_running_studio(root, preferred, auto_port=True, timeout=.15)
            self.assertLess(time.monotonic() - began, .45)
        self.assertEqual(found["port"], matching)
        for requests in (preferred_requests, other_requests, matching_requests):
            self.assertEqual(requests, ["/api/studio/version"])
        with patch.object(startup, "AUTO_PORTS", (preferred, other)):
            self.assertIsNone(startup.find_matching_running_studio(root, preferred, auto_port=False, timeout=.12))
        self.assertEqual(other_requests, ["/api/studio/version"])

    def test_matching_auto_query_uses_preferred_priority_with_one_global_timeout(self):
        root = self.workspace()
        valid = json.dumps(self.version(root)).encode()
        preferred, _ = self.server(version_body=valid)
        alternative, _ = self.server(version_body=valid)
        with patch.object(startup, "AUTO_PORTS", (alternative,)):
            self.assertEqual(startup.find_matching_running_studio(root, preferred, True, .3)["port"], preferred)
        stalls = [self.server(version_gate=threading.Event()) for _ in range(4)]
        with patch.object(startup, "AUTO_PORTS", tuple(port for port, _ in stalls[1:])):
            began = time.monotonic()
            self.assertIsNone(startup.find_matching_running_studio(root, stalls[0][0], True, .15))
            self.assertLess(time.monotonic() - began, .45)
        self.assertTrue(all(requests == ["/api/studio/version"] for _, requests in stalls))

    def test_matching_query_rejects_invalid_arguments_without_network_access(self):
        root = self.workspace()
        cases = [dict(preferred_port=value) for value in (True, 0, -1, 65536, "8787")]
        cases += [dict(timeout=value) for value in (True, False, 0, -1, "2", float("nan"), float("inf"))]
        cases += [dict(auto_port=value) for value in (1, "true", None)]
        with patch.object(startup, "_read_local_http", side_effect=AssertionError("invalid query must not connect")):
            for arguments in cases:
                with self.subTest(arguments=arguments):
                    self.assertIsNone(startup.find_matching_running_studio(root, **arguments))
            self.assertIsNone(startup.find_matching_running_studio(root / "missing"))
            self.assertIsNone(startup.find_matching_running_studio(None))

    def test_shared_identity_keeps_original_fingerprint_scope_and_workspace_path(self):
        root = self.workspace()
        original = studio_source_fingerprint(root)
        self.assertEqual(original, studio.studio_source_fingerprint(root))
        for name in ("config.json", "data/jobs.json", "tests/example.py", "models/weight.py", ".venv/runtime.py", "static/image.png"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("mutable", encoding="utf-8")
        self.assertEqual(studio_source_fingerprint(root), original)
        skill = root / "writing_skills/official/prompt.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("official skill", encoding="utf-8")
        changed = studio_source_fingerprint(root)
        self.assertNotEqual(changed, original)
        skill.write_text("updated official skill", encoding="utf-8")
        self.assertNotEqual(studio_source_fingerprint(root), changed)
        self.assertEqual(studio_workspace_fingerprint(root / "static/.."), studio_workspace_fingerprint(root))
        other = self.lock_file.parent / "other-workspace"
        other.mkdir()
        self.assertNotEqual(studio_workspace_fingerprint(root), studio_workspace_fingerprint(other))

    def test_query_and_identity_modules_import_without_site_packages_or_application(self):
        script = ("import sys; import studio_startup,studio_runtime_identity; "
                  "assert 'app' not in sys.modules and 'aiohttp' not in sys.modules and 'comfy_client' not in sys.modules")
        completed = subprocess.run([sys.executable, "-S", "-c", script], cwd=Path(startup.__file__).parent,
                                   text=True, capture_output=True, timeout=3,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_recovered_profile_has_its_own_data_directory_and_service_identity(self):
        root = self.workspace()
        default = root / "data"
        recovered = default / "workspaces" / "recovery-test"
        recovered.mkdir(parents=True)
        old_identity = current_studio_identity(root)
        self.assertEqual(studio_data_directory(root), default.resolve())
        marker = default / ".active-workspace"
        marker.write_text("recovery-test\n", encoding="utf-8")
        self.assertEqual(studio_data_directory(root), recovered.resolve())
        new_identity = current_studio_identity(root)
        self.assertEqual(new_identity["source_fingerprint"], old_identity["source_fingerprint"])
        self.assertNotEqual(new_identity["workspace_fingerprint"], old_identity["workspace_fingerprint"])
        self.assertEqual(current_studio_identity(root, default), old_identity)
        for unverified in ("../data", "missing-profile"):
            marker.write_text(unverified, encoding="utf-8")
            with self.assertRaises(RuntimeError):
                studio_data_directory(root)

    def test_runtime_version_matches_before_reusing_ready_workspace(self):
        version = {**studio.STUDIO_RUNTIME_VERSION, "pid": 12345, "started_at": "2020-01-01T00:00:00+00:00"}
        port, requests = self.server(version_body=json.dumps(version).encode())
        with patch.object(startup, "_try_lock", side_effect=AssertionError("reuse must not lock")), \
                patch.object(startup, "_reserve_port", side_effect=AssertionError("reuse must not bind")):
            result = self.plan(port)
            self.assertIsNone(studio.verify_running_studio(result.port))
        self.assertEqual((result.port, result.existing, result.sock, result.lock), (port, True, None, None))
        self.assertEqual(requests, ["/", "/api/studio/version"])

    def test_runtime_version_rejects_other_source_workspace_or_application(self):
        for key in ("source_fingerprint", "workspace_fingerprint", "studio"):
            with self.subTest(mismatched=key):
                version = {**studio.STUDIO_RUNTIME_VERSION, key: "a-different-loaded-version"}
                port, requests = self.server(version_body=json.dumps(version).encode())
                with self.assertRaisesRegex(RuntimeError, "尚未載入目前工作區") as error:
                    studio.verify_running_studio(port)
                self.assertIn("等待正在執行的工作完成", str(error.exception))
                self.assertEqual(requests, ["/api/studio/version"])
                self.assertTrue(startup._has_listener(port))
                self.assertFalse(self.lock_file.exists())

    def test_legacy_or_unreadable_runtime_version_is_not_reused(self):
        legacy = {"studio": studio.STUDIO_RUNTIME_VERSION["studio"]}
        current = json.dumps(studio.STUDIO_RUNTIME_VERSION).encode()
        cases = ((None, 200), (json.dumps(legacy).encode(), 200), (b"null", 200),
                 (b"[]", 200), (b"not json", 200), (b"\xff", 200), (current, 404))
        for body, status in cases:
            with self.subTest(body=body, status=status):
                port, requests = self.server(version_body=body, version_status=status)
                with self.assertRaisesRegex(RuntimeError, "尚未載入目前工作區"):
                    studio.verify_running_studio(port)
                self.assertEqual(requests, ["/api/studio/version"])
                self.assertTrue(startup._has_listener(port))

    def test_runtime_version_redirect_is_not_followed(self):
        target, target_requests = self.server(version_body=json.dumps(studio.STUDIO_RUNTIME_VERSION).encode())
        port, requests = self.server(version_status=302,
                                     version_redirect=f"http://127.0.0.1:{target}/api/studio/version")

        with self.assertRaisesRegex(RuntimeError, "尚未載入目前工作區"):
            studio.verify_running_studio(port)

        self.assertEqual(requests, ["/api/studio/version"])
        self.assertEqual(target_requests, [])

    def test_runtime_version_stall_and_trickling_headers_obey_total_timeout(self):
        stalled, stalled_requests = self.server(version_body=json.dumps(studio.STUDIO_RUNTIME_VERSION).encode(),
                                                version_gate=threading.Event())
        trickling, trickling_requests = self.server(version_dribble=True)
        for port, requests in ((stalled, stalled_requests), (trickling, trickling_requests)):
            with self.subTest(port=port):
                started = time.monotonic()
                with self.assertRaisesRegex(RuntimeError, "尚未載入目前工作區"):
                    studio.verify_running_studio(port)
                self.assertLess(time.monotonic() - started, 2.3)
                self.assertEqual(requests, ["/api/studio/version"])

    def test_runtime_version_connects_directly_despite_environment_proxies(self):
        proxy, proxy_requests = self.server(b"This proxy must not receive any request")
        port, requests = self.server(version_body=json.dumps(studio.STUDIO_RUNTIME_VERSION).encode())
        proxy_url = f"http://127.0.0.1:{proxy}"
        environment = {key: proxy_url for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}
        environment.update(NO_PROXY="", no_proxy="")
        with patch.dict(os.environ, environment):
            self.assertIsNone(studio.verify_running_studio(port))
        self.assertEqual(requests, ["/api/studio/version"])
        self.assertEqual(proxy_requests, [])

    def test_runtime_version_body_limit_rejects_oversized_matching_document(self):
        current = json.dumps(studio.STUDIO_RUNTIME_VERSION).encode()
        for size, accepted in ((4096, True), (4097, False)):
            with self.subTest(bytes=size):
                port, requests = self.server(version_body=current + b" " * (size - len(current)))
                if accepted:
                    self.assertIsNone(studio.verify_running_studio(port))
                else:
                    with self.assertRaisesRegex(RuntimeError, "尚未載入目前工作區"):
                        studio.verify_running_studio(port)
                self.assertEqual(requests, ["/api/studio/version"])

    def test_unrelated_http_error_and_redirect_are_never_considered_studio(self):
        healthy, target_requests = self.server()
        for body, status, redirect in ((b"Other app", 200, None), (startup.STUDIO_TITLE, 503, None),
                                       (startup.STUDIO_TITLE, 302, f"http://127.0.0.1:{healthy}/")):
            with self.subTest(status=status):
                port, requests = self.server(body, status, redirect=redirect)
                self.assertFalse(startup.probe_studio(port, timeout=.3))
                self.assertEqual(requests, ["/"])
        self.assertEqual(target_requests, [])

    def test_title_must_be_exact_and_in_first_8192_body_bytes(self):
        for body, expected in ((b"<title>minimax H3 Studio</title>", False),
                               (b"x" * 8192 + startup.STUDIO_TITLE, False),
                               (b"x" * (8192 - len(startup.STUDIO_TITLE)) + startup.STUDIO_TITLE, True)):
            port, _ = self.server(body)
            self.assertEqual(startup.probe_studio(port, timeout=.3), expected)

    def test_stalled_listener_and_slow_dripping_headers_have_total_deadlines(self):
        stalled = self.listener().getsockname()[1]
        dribbling, _ = self.server(dribble=True)
        for port in (stalled, dribbling):
            with self.subTest(port=port):
                started = time.monotonic()
                self.assertFalse(startup.probe_studio(port, timeout=.12))
                self.assertLess(time.monotonic() - started, .5)

    def test_healthy_alternative_is_reused_even_when_preferred_port_is_free(self):
        preferred, (alternative, requests) = self.free_port(), self.server()
        with patch.object(startup, "AUTO_PORTS", (alternative,)):
            result = self.plan(preferred, auto=True)
        self.assertEqual((result.port, result.existing, result.sock, result.lock), (alternative, True, None, None))
        self.assertEqual(requests, ["/"])
        with socket.socket() as check:
            check.bind(("127.0.0.1", preferred))

    def test_required_editor_capability_reuses_supported_instance_without_lock_or_bind(self):
        port, requests = self.server(capabilities=b'{"position_keyframes":true}')
        with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "ALL_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}), \
                patch.object(startup, "_try_lock", side_effect=AssertionError("reuse must not lock")), \
                patch.object(startup, "_reserve_port", side_effect=AssertionError("reuse must not bind")):
            result = self.plan(port, required_editor_capabilities=("position_keyframes",))
        self.assertEqual((result.port, result.existing, result.sock, result.lock), (port, True, None, None))
        self.assertEqual(requests, ["/", "/api/editor/capabilities"])

    def test_both_position_and_speed_curve_capabilities_reuse_the_same_ready_studio(self):
        port, requests = self.server(capabilities=b'{"position_keyframes":true,"speed_curves":true}')
        with patch.object(startup, "_try_lock", side_effect=AssertionError("supported reuse must not lock")), \
                patch.object(startup, "_reserve_port", side_effect=AssertionError("supported reuse must not bind")):
            result = self.plan(port, required_editor_capabilities=("position_keyframes", "speed_curves"))
        self.assertEqual((result.port, result.existing, result.sock, result.lock), (port, True, None, None))
        self.assertEqual(requests, ["/", "/api/editor/capabilities"])

    def test_text_style_capability_is_required_before_reusing_a_loaded_editor(self):
        required = ("position_keyframes", "speed_curves", "overlay_tracks", "text_style")
        for present, flag in ((False, None), (True, None), (True, False), (True, 0),
                              (True, 1), (True, "true"), (True, []), (True, {})):
            with self.subTest(present=present, text_style=flag):
                flags = {name: True for name in required[:-1]}
                if present:
                    flags["text_style"] = flag
                port, requests = self.server(capabilities=json.dumps(flags).encode())
                with patch.object(startup, "_try_lock", side_effect=AssertionError("stale service must not lock")), \
                        patch.object(startup, "_reserve_port", side_effect=AssertionError("must not create a second Studio")):
                    with self.assertRaisesRegex(RuntimeError, "文字描邊與漸層") as error:
                        self.plan(port, required_editor_capabilities=required)
                for loaded_label in ("位置動畫", "曲線變速", "共用圖層軌道"):
                    self.assertNotIn(loaded_label, str(error.exception))
                self.assertEqual(requests, ["/", "/api/editor/capabilities"])
                self.assertTrue(startup._has_listener(port))
                self.assertFalse(self.lock_file.exists())

    def test_capability_diagnostic_lists_only_missing_features_in_required_order(self):
        required = ("text_style", "position_keyframes", "speed_curves", "overlay_tracks", "future_feature")
        flags = {"position_keyframes": True, "overlay_tracks": True,
                 "text_style": False, "future_feature": False}
        port, requests = self.server(capabilities=json.dumps(flags).encode())
        with patch.object(startup, "_try_lock", side_effect=AssertionError("stale service must not lock")), \
                patch.object(startup, "_reserve_port", side_effect=AssertionError("must not create a second Studio")):
            with self.assertRaises(RuntimeError) as error:
                self.plan(port, required_editor_capabilities=required)
        self.assertEqual(str(error.exception).split("。", 1)[0],
                         f"Studio 仍在 http://127.0.0.1:{port} 執行，但未載入目前版本的文字描邊與漸層、曲線變速、future_feature")
        self.assertEqual(requests, ["/", "/api/editor/capabilities"])
        self.assertTrue(startup._has_listener(port))
        self.assertFalse(self.lock_file.exists())

    def test_unreadable_capability_response_still_lists_all_required_features(self):
        required = ("position_keyframes", "speed_curves", "overlay_tracks", "text_style")
        valid_body = json.dumps({name: True for name in required}).encode()
        responses = ((b"[]", 200), (b"null", 200), (b"true", 200),
                     (b"not json", 200), (b"\xff", 200),
                     (valid_body + b" " * 8192, 200), (valid_body, 404), (valid_body, 502))
        for body, status in responses:
            with self.subTest(body=body[:80], status=status):
                port, requests = self.server(capabilities=body, capability_status=status)
                with patch.object(startup, "_try_lock", side_effect=AssertionError("stale service must not lock")), \
                        patch.object(startup, "_reserve_port", side_effect=AssertionError("must not create a second Studio")):
                    with self.assertRaises(RuntimeError) as error:
                        self.plan(port, required_editor_capabilities=required)
                self.assertEqual(str(error.exception).split("。", 1)[0],
                                 f"Studio 仍在 http://127.0.0.1:{port} 執行，但未載入目前版本的位置動畫、曲線變速、共用圖層軌道、文字描邊與漸層")
                self.assertEqual(requests, ["/", "/api/editor/capabilities"])
                self.assertTrue(startup._has_listener(port))
                self.assertFalse(self.lock_file.exists())

    def test_generated_thumbnails_require_a_loaded_endpoint_before_reusing_studio(self):
        required = ("position_keyframes", "speed_curves", "overlay_tracks", "text_style",
                    "generated_video_thumbnails")
        for ready in (False, True):
            with self.subTest(thumbnails_ready=ready):
                flags = {name: True for name in required[:-1]}
                if ready:
                    flags["generated_video_thumbnails"] = True
                port, requests = self.server(capabilities=json.dumps(flags).encode())
                with patch.object(startup, "_try_lock", side_effect=AssertionError("must not lock a running Studio")), \
                        patch.object(startup, "_reserve_port", side_effect=AssertionError("must not start a second Studio")):
                    if ready:
                        self.assertTrue(self.plan(port, required_editor_capabilities=required).existing)
                    else:
                        with self.assertRaises(RuntimeError) as error:
                            self.plan(port, required_editor_capabilities=required)
                        self.assertEqual(str(error.exception).split("。", 1)[0],
                                         f"Studio 仍在 http://127.0.0.1:{port} 執行，但未載入目前版本的生成作品縮圖")
                self.assertEqual(requests, ["/", "/api/editor/capabilities"])
                self.assertTrue(startup._has_listener(port))
                self.assertFalse(self.lock_file.exists())

    def test_clip_animations_and_transitions_require_loaded_renderers_before_reuse(self):
        required = ("position_keyframes", "speed_curves", "overlay_tracks", "text_style",
                    "generated_video_thumbnails", "clip_animations", "clip_transitions", "transition_effects", "reference_transitions")
        for missing in ("clip_animations", "clip_transitions", "transition_effects", "reference_transitions", None):
            with self.subTest(missing=missing):
                flags = {name: True for name in required}
                if missing:
                    flags.pop(missing)
                port, requests = self.server(capabilities=json.dumps(flags).encode())
                with patch.object(startup, "_try_lock", side_effect=AssertionError("must not lock a running Studio")), \
                        patch.object(startup, "_reserve_port", side_effect=AssertionError("must not start a second Studio")):
                    if missing is None:
                        self.assertTrue(self.plan(port, required_editor_capabilities=required).existing)
                    else:
                        with self.assertRaises(RuntimeError) as error:
                            self.plan(port, required_editor_capabilities=required)
                        self.assertIn({"clip_animations": "入場與退場動畫", "clip_transitions": "影片轉場", "transition_effects": "內建轉場特效", "reference_transitions": "放射與橫向模糊轉場"}[missing], str(error.exception))
                self.assertEqual(requests, ["/", "/api/editor/capabilities"])
                self.assertTrue(startup._has_listener(port))
                self.assertFalse(self.lock_file.exists())

    def test_color_adjustments_require_the_loaded_renderer_before_reuse(self):
        for capability in (None, False, 1, "true", True):
            with self.subTest(color_adjustments=capability):
                flags = {} if capability is None else {"color_adjustments": capability}
                port, requests = self.server(capabilities=json.dumps(flags).encode())
                with patch.object(startup, "_try_lock", side_effect=AssertionError("must not lock a running Studio")), \
                        patch.object(startup, "_reserve_port", side_effect=AssertionError("must not start another Studio")):
                    if capability is True:
                        self.assertTrue(self.plan(port, required_editor_capabilities=("color_adjustments",)).existing)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "時間軸調色"):
                            self.plan(port, required_editor_capabilities=("color_adjustments",))
                self.assertEqual(requests, ["/", "/api/editor/capabilities"])
                self.assertFalse(self.lock_file.exists())

    def test_text_style_editor_reuses_the_same_ready_instance(self):
        required = ("position_keyframes", "speed_curves", "overlay_tracks", "text_style")
        port, requests = self.server(capabilities=json.dumps({name: True for name in required}).encode())
        with patch.object(startup, "_try_lock", side_effect=AssertionError("reuse must not lock")), \
                patch.object(startup, "_reserve_port", side_effect=AssertionError("reuse must not bind")):
            result = self.plan(port, required_editor_capabilities=required)
        self.assertEqual((result.port, result.existing, result.sock, result.lock), (port, True, None, None))
        self.assertEqual(requests, ["/", "/api/editor/capabilities"])

    def test_loaded_position_animation_cannot_hide_missing_or_false_speed_curve_capability(self):
        # A restarted process from the previous feature release is healthy and
        # supports position animation, but still cannot save/render speed ramps.
        for capability in (None, False, 1, "true"):
            with self.subTest(speed_curves=capability):
                flags = {"position_keyframes": True}
                if capability is not None:
                    flags["speed_curves"] = capability
                old, requests = self.server(capabilities=json.dumps(flags).encode())
                alternative = self.free_port()
                with patch.object(startup, "AUTO_PORTS", (alternative,)), \
                        patch.object(startup, "_try_lock", side_effect=AssertionError("stale service must fail before lock")), \
                        patch.object(startup, "_reserve_port", side_effect=AssertionError("must not launch a second gateway")):
                    with self.assertRaisesRegex(RuntimeError, f"{old}.*未載入.*曲線變速") as error:
                        self.plan(old, auto=True, required_editor_capabilities=("position_keyframes", "speed_curves"))
                self.assertIn("儲存專案", str(error.exception))
                self.assertIn("確認服務已停止後重新啟動", str(error.exception))
                self.assertIn("再次執行啟動檔只會開啟原有服務", str(error.exception))
                self.assertNotIn("位置動畫", str(error.exception))
                self.assertEqual(requests, ["/", "/api/editor/capabilities"])
                self.assertTrue(startup._has_listener(old))

    def test_missing_or_invalid_editor_flags_never_reuse_or_launch_another_gateway(self):
        invalid = ({}, {"position_keyframes": False}, {"position_keyframes": 1},
                   {"position_keyframes": "true"}, {"position_keyframes": None}, [], None)
        bodies = [json.dumps(value).encode() for value in invalid]
        bodies += [b"not json", b'{"position_keyframes":true}' + b" " * 8192]
        for body in bodies:
            with self.subTest(body=body[:80]):
                old, requests = self.server(capabilities=body)
                alternative = self.free_port()
                with patch.object(startup, "AUTO_PORTS", (alternative,)), \
                        patch.object(startup, "_try_lock", side_effect=AssertionError("stale reuse must fail before lock")), \
                        patch.object(startup, "_reserve_port", side_effect=AssertionError("must not start a second gateway")):
                    with self.assertRaisesRegex(RuntimeError, f"{old}.*未載入.*位置動畫"):
                        self.plan(old, auto=True, required_editor_capabilities=("position_keyframes",))
                self.assertEqual(requests, ["/", "/api/editor/capabilities"])
                self.assertTrue(startup._has_listener(old))

    def test_capability_error_and_redirect_are_not_followed(self):
        target, target_requests = self.server(capabilities=b'{"position_keyframes":true}')
        for status in (404, 302):
            with self.subTest(status=status):
                port, requests = self.server(capabilities=b'{"position_keyframes":true}', capability_status=status,
                                             capability_redirect=f"http://127.0.0.1:{target}/api/editor/capabilities")
                with self.assertRaisesRegex(RuntimeError, "未載入"):
                    self.plan(port, required_editor_capabilities=("position_keyframes",))
                self.assertEqual(requests, ["/", "/api/editor/capabilities"])
        self.assertEqual(target_requests, [])

    def test_unresponsive_capability_endpoint_has_a_total_deadline(self):
        port, requests = self.server(capabilities=b'{"position_keyframes":true}', capability_gate=threading.Event())
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "未載入"):
            self.plan(port, required_editor_capabilities=("position_keyframes",))
        self.assertLess(time.monotonic() - started, .6)
        self.assertEqual(requests, ["/", "/api/editor/capabilities"])

    def test_waiting_launcher_checks_capabilities_before_reusing_late_owner(self):
        old, requests = self.server(capabilities=b"{}")
        held = startup._try_lock(self.lock_file)
        self.addCleanup(held.close)
        with patch.object(startup, "_find_existing", side_effect=[None, old]), \
                patch.object(startup, "_reserve_port", side_effect=AssertionError("must not bypass stale owner")):
            with self.assertRaisesRegex(RuntimeError, "未載入"):
                self.plan(old, required_editor_capabilities=("position_keyframes",))
        self.assertEqual(requests, ["/api/editor/capabilities"])
        self.assertIsNone(startup._try_lock(self.lock_file))

    def test_post_lock_stale_reuse_releases_newly_acquired_startup_lock(self):
        old, requests = self.server(capabilities=b"{}")
        with patch.object(startup, "_find_existing", side_effect=[None, old]), \
                patch.object(startup, "_reserve_port", side_effect=AssertionError("must not start another gateway")):
            with self.assertRaisesRegex(RuntimeError, "未載入"):
                self.plan(old, required_editor_capabilities=("position_keyframes",))
        self.assertEqual(requests, ["/api/editor/capabilities"])
        released = startup._try_lock(self.lock_file)
        self.assertIsNotNone(released)
        released.close()

    def test_healthy_priority_and_duplicate_candidate_ports(self):
        preferred, preferred_requests = self.server()
        alternative, alternative_requests = self.server()
        with patch.object(startup, "AUTO_PORTS", (alternative, preferred, alternative)):
            result = self.plan(preferred, auto=True)
        self.assertEqual((result.port, result.existing), (preferred, True))
        self.assertEqual(preferred_requests, ["/"])
        self.assertEqual(alternative_requests, ["/"])

    def test_explicit_occupied_port_does_not_reuse_or_open_another_port(self):
        unrelated, _ = self.server(b"Some other server")
        alternative, requests = self.server()
        with patch.object(startup, "AUTO_PORTS", (alternative,)):
            with self.assertRaisesRegex(RuntimeError, str(unrelated)):
                self.plan(unrelated)
        self.assertEqual(requests, [])
        # Failed startup releases the workspace lock.
        released = startup._try_lock(self.lock_file)
        self.assertIsNotNone(released)
        released.close()

    def test_auto_skips_unrelated_service_and_reserves_first_available_candidate(self):
        occupied, _ = self.server(b"Unrelated")
        available, other = self.free_port(), self.free_port()
        with patch.object(startup, "AUTO_PORTS", (available, other)):
            result = self.plan(occupied, auto=True)
        self.assertFalse(result.existing)
        self.assertEqual(result.port, available)
        self.assertEqual(result.sock.getsockname(), ("127.0.0.1", available))

    def test_all_occupied_ports_fail_without_stopping_their_listeners(self):
        first, _ = self.server(b"Other")
        second_sock = self.listener()
        second = second_sock.getsockname()[1]
        with patch.object(startup, "AUTO_PORTS", (second,)):
            with self.assertRaisesRegex(RuntimeError, f"{first}.*{second}"):
                self.plan(first, auto=True)
        self.assertGreaterEqual(second_sock.fileno(), 0)
        self.assertTrue(startup._has_listener(second))

    def test_candidate_health_checks_run_concurrently_only_for_live_listeners(self):
        sockets = [self.listener() for _ in range(4)]
        ports = [sock.getsockname()[1] for sock in sockets]
        barrier = threading.Barrier(4)
        seen = []

        def probe(port, timeout):
            seen.append(port)
            barrier.wait(timeout=1)
            return False

        with patch.object(startup, "AUTO_PORTS", tuple(ports[1:])), patch.object(startup, "probe_studio", side_effect=probe):
            with self.assertRaisesRegex(RuntimeError, "沒有可重用"):
                self.plan(ports[0], auto=True)
        self.assertEqual(sorted(seen), sorted(ports * 2))  # Initial and post-lock checks.
        with patch.object(startup, "probe_studio", side_effect=AssertionError("free ports need no HTTP probe")):
            result = self.plan(self.free_port())
        self.assertFalse(result.existing)

    def test_reserved_socket_is_listening_nonblocking_and_blocks_competing_binds(self):
        result = self.plan(self.free_port())
        self.assertEqual(result.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN), 1)
        self.assertFalse(result.sock.getblocking())
        if os.name == "nt":
            self.assertEqual(result.sock.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE), 1)
            self.assertEqual(result.sock.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 0)
        with socket.socket() as competitor:
            competitor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with self.assertRaises(OSError):
                competitor.bind(("127.0.0.1", result.port))

    def test_unready_owner_prevents_second_bind_even_on_a_free_alternative(self):
        first = self.plan(self.free_port())
        alternative = self.free_port()
        with patch.object(startup, "AUTO_PORTS", (alternative,)), patch.object(startup, "_reserve_port", side_effect=AssertionError("must not start another gateway")):
            started = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, "另一個 Studio"):
                self.plan(first.port, auto=True)
            self.assertLess(time.monotonic() - started, 1.0)
        self.assertGreaterEqual(first.sock.fileno(), 0)

    def test_healthy_instance_is_reusable_while_another_owner_holds_the_lock(self):
        first = self.plan(self.free_port())
        healthy, _ = self.server()
        with patch.object(startup, "AUTO_PORTS", (healthy,)), patch.object(startup, "_try_lock", side_effect=AssertionError("healthy reuse needs no lock")):
            result = self.plan(first.port, auto=True)
        self.assertEqual((result.port, result.existing, result.lock), (healthy, True, None))
        self.assertIsNotNone(first.lock.handle)

    def test_waiting_launcher_reuses_owner_when_it_becomes_ready(self):
        held = startup._try_lock(self.lock_file)
        self.addCleanup(held.close)
        gate = threading.Event()
        port, _ = self.server(gate=gate)
        timer = threading.Timer(.23, gate.set)
        timer.start()
        self.addCleanup(timer.cancel)
        with patch.object(startup, "_reserve_port", side_effect=AssertionError("must wait for existing startup")):
            result = self.plan(port)
        self.assertTrue(result.existing)
        self.assertIsNone(result.lock)

    def test_process_exit_lock_release_allows_subsequent_startup(self):
        first = self.plan(self.free_port())
        script = ("import pathlib,sys; from studio_startup import _try_lock; "
                  "lock=_try_lock(pathlib.Path(sys.argv[1])); "
                  "print('busy' if lock is None else 'acquired'); lock.close() if lock else None")

        def child():
            completed = subprocess.run([sys.executable, "-c", script, str(self.lock_file)],
                                       cwd=Path(startup.__file__).parent, text=True, capture_output=True,
                                       timeout=3, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return completed.stdout.strip()

        self.assertEqual(child(), "busy")
        first.sock.close()
        first.lock.close()
        first.lock.close()  # Cleanup is idempotent.
        self.assertEqual(child(), "acquired")
        replacement = self.plan(first.port)
        self.assertFalse(replacement.existing)

    def test_racing_launchers_create_at_most_one_reserved_gateway(self):
        preferred, alternative = self.free_port(), self.free_port()
        with patch.object(startup, "AUTO_PORTS", (alternative,)):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(startup.plan_startup, preferred, True, lock_file=self.lock_file) for _ in range(2)]
                outcomes = []
                for future in futures:
                    try:
                        result = future.result(timeout=3)
                        self.addCleanup(result.sock.close)
                        self.addCleanup(result.lock.close)
                        outcomes.append(result)
                    except RuntimeError as error:
                        self.assertIn("另一個 Studio", str(error))
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].port, preferred)


if __name__ == "__main__":
    unittest.main()
