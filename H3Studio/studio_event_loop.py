"""Keep Windows TCP teardown out of Studio's request and job loop."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from queue import SimpleQueue
import socket
import sys
import threading


def _close_tcp_socket(sock: socket.socket) -> None:
    # Preserve the Proactor shutdown-before-close sequence. The TCP transport
    # already cancelled its reads and writes before it delivered connection_lost.
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)
    with suppress(OSError):
        sock.close()


class _TcpCloseWorkers:
    def __init__(self):
        self.pending: SimpleQueue[socket.socket | None] = SimpleQueue()
        self.workers = tuple(
            threading.Thread(target=self._run, name=f"studio-tcp-close-{index}", daemon=True)
            for index in range(4)
        )
        for worker in self.workers:
            worker.start()

    def _run(self):
        while (sock := self.pending.get()) is not None:
            _close_tcp_socket(sock)

    def submit(self, sock):
        self.pending.put(sock)

    def stop(self):
        # A Winsock call can remain blocked in the kernel. Studio cleanup must
        # never join these workers or put them on its default executor.
        for _ in self.workers:
            self.pending.put(None)


if sys.platform == "win32":
    from asyncio.proactor_events import _ProactorSocketTransport

    class _StudioTcpTransport(_ProactorSocketTransport):
        def _call_connection_lost(self, exc):
            if self._called_connection_lost:
                return
            self._called_connection_lost = True
            try:
                self._protocol.connection_lost(exc)
            finally:
                sock, self._sock = self._sock, None
                if sock is not None:
                    self._loop._studio_tcp_closer.submit(sock)
                server, self._server = self._server, None
                if server is not None:
                    # Python 3.13 started tracking the individual transports.
                    if sys.version_info >= (3, 13):
                        server._detach(self)
                    else:
                        server._detach()

    class _StudioProactorEventLoop(asyncio.ProactorEventLoop):
        def __init__(self):
            super().__init__()
            self._studio_tcp_closer = _TcpCloseWorkers()

        def _make_socket_transport(self, sock, protocol, waiter=None, extra=None, server=None):
            if sock.family in (socket.AF_INET, socket.AF_INET6) and sock.type == socket.SOCK_STREAM:
                return _StudioTcpTransport(self, sock, protocol, waiter, extra, server)
            return super()._make_socket_transport(sock, protocol, waiter, extra, server)

        def close(self):
            if self.is_closed():
                return
            try:
                super().close()
            finally:
                if self.is_closed():
                    self._studio_tcp_closer.stop()


def new_studio_event_loop():
    """Use the isolated TCP close path only for the Windows Studio service."""
    return _StudioProactorEventLoop() if sys.platform == "win32" else None
