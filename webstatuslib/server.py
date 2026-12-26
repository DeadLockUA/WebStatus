"""The web server: one page and one read-only JSON address."""
import errno
import ipaddress
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from webstatuslib import registry
from webstatuslib.hook import log
from webstatuslib.store import Store
from webstatuslib.view import Reconciler, payload

PORT = 8787
EXIT_PORT_IN_USE = 3
LONG_RUN = 600
WATCH = 5  # seconds
CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'"


class PortInUse(Exception):
    pass


def host_allowed(header, computer):
    """Refuses foreign names, so that another website cannot read the page through the browser (DNS rebinding)."""
    host = (header or "").strip().lower()
    if host.startswith("["):
        host = host[1:].partition("]")[0]
    else:
        host = host.partition(":")[0]
    if host in ("localhost", computer.lower(), computer.lower() + ".local"):
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows it would let two servers share the port
    daemon_threads = True


class _Sessions:
    def __init__(self, paths):
        self._paths, self._lock, self._store, self._reconciler = paths, threading.Lock(), None, None

    def read(self):
        with self._lock:
            try:
                if self._store is None:
                    self._store = Store(self._paths.db)
                    self._reconciler = Reconciler(self._store)
                now = time.time()
                self._reconciler.run(registry.read(self._paths.sessions), now)
                return payload(self._store.all(), now)
            except sqlite3.DatabaseError as error:
                if self._store and not isinstance(error, sqlite3.OperationalError):
                    self._close()  # damaged file: open it anew next time
                raise

    def close(self):
        with self._lock:
            self._close()

    def _close(self):
        if self._store:
            self._store.close()
        self._store = None


def make_server(paths, port, host="0.0.0.0", watch=WATCH):
    """Applies the closing rules every `watch` seconds, also while nobody looks at the page."""
    page = (Path(__file__).parent / "page.html").read_bytes()
    computer = socket.gethostname()
    sessions = _Sessions(paths)

    class Handler(BaseHTTPRequestHandler):
        timeout = 10
        server_version, sys_version = "WebStatus", ""

        def do_GET(self):
            path = self.path.partition("?")[0]
            if not host_allowed(self.headers.get("Host"), computer):
                self._send(403, "text/plain", b"Unknown host name. Use the IP address.")
            elif path == "/":
                self._send(200, "text/html; charset=utf-8", page)
            elif path == "/api/sessions":
                try:
                    status, data = 200, sessions.read()
                except (sqlite3.Error, OSError) as error:
                    log(paths, f"{type(error).__name__} in server")
                    status, data = 503, {"error": "The data cannot be read right now."}
                self._send(status, "application/json", json.dumps(data).encode())
            else:
                self._send(404, "text/plain", b"Not found")

        def _send(self, status, kind, body):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    try:
        server = _Server((host, port), Handler)
    except OSError as error:
        if error.errno in (errno.EADDRINUSE, errno.EACCES):
            raise PortInUse(f"port {port} is already in use") from error
        raise
    close_socket, closing = server.server_close, threading.Event()

    def keep_watching():
        while not closing.wait(watch):
            try:
                sessions.read()
            except (sqlite3.Error, OSError) as error:
                log(paths, f"{type(error).__name__} in server")

    if watch is not None:
        threading.Thread(target=keep_watching, daemon=True).start()

    def server_close():
        closing.set()
        close_socket()
        sessions.close()

    server.server_close = server_close
    return server


def serve(paths, port, script):
    """Runs the server in a process of its own and starts it again when it ends."""
    def run():
        command = [sys.executable, str(script), "serve", "--port", str(port), "--child-of", str(os.getpid())]
        child = subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW)
        remember_server(paths, os.getpid(), child.pid)
        code = child.wait()
        if code == EXIT_PORT_IN_USE:
            raise PortInUse(f"port {port} is already in use")
        raise RuntimeError(f"server ended with code {code}")

    supervise(run, time.sleep, lambda message: log(paths, message))


def remember_server(paths, *pids):
    """The first one starts the others again, so it has to be stopped first."""
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.server.write_text("".join(f"{pid} {registry.process_started(pid)}\n" for pid in pids))


def stop_server(paths):
    """Stops the server that was started last and waits for its end. Returns whether one was running."""
    try:
        remembered = [line.split() for line in paths.server.read_text().splitlines()]
    except OSError:
        return False
    running = []
    for pid, started in remembered:
        # If the start time differs, that process ended and another program has its pid.
        if started.isdecimal() and registry.process_started(int(pid)) == int(started):
            os.kill(int(pid), signal.SIGTERM)
            running.append((int(pid), int(started)))
    deadline = time.monotonic() + 5
    while any(registry.process_started(pid) == started for pid, started in running) and time.monotonic() < deadline:
        time.sleep(0.05)
    return bool(running)


def serve_child(paths, port, parent):
    started = registry.process_started(parent)

    def watch_parent():
        while started is not None and registry.process_started(parent) == started:
            time.sleep(2)
        server.shutdown()

    try:
        server = make_server(paths, port)
    except PortInUse:
        return EXIT_PORT_IN_USE
    threading.Thread(target=watch_parent, daemon=True).start()
    server.serve_forever()
    server.server_close()
    return 0


def supervise(run, sleep, log, clock=time.monotonic):
    pause = 5
    while True:
        started = clock()
        try:
            run()
        except Exception as error:
            log(str(error))
        if clock() - started >= LONG_RUN:
            pause = 5
        sleep(pause)
        pause = min(pause * 2, 60)
