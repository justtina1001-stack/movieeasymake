import asyncio
import sys
import threading
import unittest
from unittest.mock import patch

from aiohttp import ClientSession, ClientTimeout, web

import studio_event_loop


@unittest.skipUnless(sys.platform == "win32", "Windows Proactor transport")
class StudioProactorTests(unittest.TestCase):
    def test_blocked_tcp_close_keeps_http_subprocess_and_loop_shutdown_working(self):
        loop = studio_event_loop.new_studio_event_loop()
        closing = threading.Event()
        release = threading.Event()
        close_finished = threading.Event()
        native_close = studio_event_loop._close_tcp_socket
        port = None

        def simulate_blocking_close(sock):
            if sock.getsockname()[1] == port and not closing.is_set():
                closing.set()
                release.wait(10)
                native_close(sock)
                close_finished.set()
            else:
                native_close(sock)

        async def exercise():
            nonlocal port

            async def health(_):
                response = web.Response(text="ready")
                response.force_close()
                return response

            app = web.Application()
            app.router.add_get("/health", health)
            runner = web.AppRunner(app, access_log=None)
            await runner.setup()
            try:
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                port = runner.addresses[0][1]
                url = f"http://127.0.0.1:{port}/health"
                async with ClientSession(timeout=ClientTimeout(total=3)) as session:
                    async with session.get(url) as response:
                        self.assertEqual(await response.text(), "ready")
                    self.assertTrue(await asyncio.to_thread(closing.wait, 3))
                    async with session.get(url) as response:
                        self.assertEqual(await response.text(), "ready")
                    process = await asyncio.create_subprocess_exec(
                        sys.executable, "-c", "print('worker ready')", stdout=asyncio.subprocess.PIPE,
                    )
                    stdout, _ = await asyncio.wait_for(process.communicate(), timeout=3)
                    self.assertEqual(process.returncode, 0)
                    self.assertEqual(stdout.strip(), b"worker ready")
                    self.assertFalse(close_finished.is_set())
            finally:
                await runner.cleanup()

        with patch.object(studio_event_loop, "_close_tcp_socket", side_effect=simulate_blocking_close):
            try:
                loop.run_until_complete(exercise())
                loop.close()
                self.assertFalse(close_finished.is_set())
            finally:
                release.set()
                loop.close()
            self.assertTrue(close_finished.wait(3))
