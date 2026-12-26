import http.client
import json
import socket
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

from tests.helpers import HomeTest
from webstatuslib.server import PortInUse, host_allowed, make_server, remember_server, stop_server, supervise
from webstatuslib.state import Row, State


class HostTest(unittest.TestCase):
    def test_allowed(self):
        for host in ("192.168.1.5:8787", "192.168.1.5", "localhost:8787", "LOCALHOST", "[::1]:8787", "MyPC:8787", "mypc",
                     "mypc.local:8787"):
            self.assertTrue(host_allowed(host, "MYPC"), host)

    def test_refused(self):
        for host in ("evil.example", "evil.example:8787", "192.168.1.5.evil.example", "mypc.evil.example", "", ":8787", "[", None):
            self.assertFalse(host_allowed(host, "MYPC"), host)


class ServerTest(HomeTest):
    def setUp(self):
        super().setUp()
        self.shorten_lock_timeout()
        self.server = make_server(self.paths, 0, "127.0.0.1", watch=None)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, method="GET", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, headers=headers or {})
        response = connection.getresponse()
        return response, response.read()

    def test_page(self):
        response, body = self.request("/")
        self.assertEqual((response.status, response.getheader("Content-Type")), (200, "text/html; charset=utf-8"))
        self.assertIn(b"<title>", body)
        self.assertEqual(response.getheader("Content-Security-Policy"),
                         "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'")
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")

    def test_missing_database_is_an_empty_list(self):
        response, body = self.request("/api/sessions")
        self.assertEqual((response.status, response.getheader("Cache-Control")), (200, "no-store"))
        self.assertEqual(json.loads(body)["sessions"], [])

    def test_sessions(self):
        self.put(State(Row(session_id="s", project="Demo", name="\u0417\u0432\u0443\u043a"), {}))
        _, body = self.request("/api/sessions")
        self.assertEqual(json.loads(body)["sessions"][0]["name"], "\u0417\u0432\u0443\u043a")

    def test_closing_rules_are_applied(self):
        self.put(State(Row(session_id="s", project="Demo", status="done", closed_at=1.0, closed_by="hook"), {}))
        self.assertEqual(json.loads(self.request("/api/sessions")[1])["sessions"], [])

    def test_rules_are_applied_while_nobody_looks(self):
        self.put(State(Row(session_id="s", project="Demo", status="done", closed_at=1.0, closed_by="hook"), {}))
        self.addCleanup(make_server(self.paths, 0, "127.0.0.1", watch=0.05).server_close)
        deadline = time.monotonic() + 5
        while self.states() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.states(), [])

    def test_locked_database_then_recovery(self):
        self.request("/api/sessions")
        self.put(State(Row(session_id="s", project="Demo", status="done", closed_at=1.0, closed_by="hook"), {}))
        other = self.lock_database()
        response, _ = self.request("/api/sessions")
        self.assertEqual(response.status, 503)
        other.execute("ROLLBACK")
        self.assertEqual(self.request("/api/sessions")[0].status, 200)

    def test_other_requests(self):
        self.assertEqual(self.request("/other")[0].status, 404)
        self.assertEqual(self.request("/../install.py")[0].status, 404)
        self.assertIn(self.request("/api/sessions", "POST")[0].status, (405, 501))

    def test_foreign_host_is_refused(self):
        for path in ("/", "/api/sessions"):
            self.assertEqual(self.request(path, headers={"Host": "evil.example"})[0].status, 403)

    def test_port_in_use(self):
        with self.assertRaises(PortInUse):
            make_server(self.paths, self.server.server_port, "127.0.0.1")

    def test_silent_client_does_not_block_others(self):
        with socket.create_connection(("127.0.0.1", self.server.server_port)):
            self.assertEqual(self.request("/")[0].status, 200)


class StopTest(HomeTest):
    def start(self):
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def test_stops_the_remembered_server(self):
        process = self.start()
        remember_server(self.paths, process.pid)
        self.assertTrue(stop_server(self.paths))
        self.assertIsNotNone(process.poll())
        self.assertFalse(stop_server(self.paths))

    def test_nothing_is_left_of_a_real_server(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        script = Path(__file__).resolve().parent.parent / "webstatus.py"
        supervisor = subprocess.Popen([sys.executable, script, "serve", "--port", str(port)],
                                      env={**os.environ, "WEBSTATUS_HOME": str(self.home)})
        self.addCleanup(supervisor.wait)
        self.addCleanup(supervisor.kill)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                connection.request("GET", "/api/sessions")
                connection.getresponse().read()
                break
            except OSError:
                time.sleep(0.1)
            finally:
                connection.close()
        self.assertTrue(self.paths.db.exists())
        self.assertTrue(stop_server(self.paths))
        self.paths.db.unlink()  # fails while a process has it open
        make_server(self.paths, port, "127.0.0.1").server_close()

    def test_never_stops_another_program(self):
        process = self.start()
        remember_server(self.paths, process.pid)
        self.paths.server.write_text(f"{process.pid} 1\n")  # the pid was reused
        self.assertFalse(stop_server(self.paths))
        self.assertIsNone(process.poll())

    def test_nothing_remembered(self):
        self.assertFalse(stop_server(self.paths))


class Enough(BaseException):
    pass


class SuperviseTest(unittest.TestCase):
    def waits(self, durations):
        """The pauses after runs that last this long."""
        clock, pauses, logged = [0.0], [], []
        left = list(durations)

        def run():
            clock[0] += left.pop(0)
            raise PortInUse("port 8787 is already in use")

        def sleep(seconds):
            pauses.append(seconds)
            if not left:
                raise Enough

        with self.assertRaises(Enough):
            supervise(run, sleep, logged.append, lambda: clock[0])
        self.assertEqual(logged, ["port 8787 is already in use"] * len(durations))
        return pauses

    def test_waits_longer_each_time(self):
        self.assertEqual(self.waits([1] * 6), [5, 10, 20, 40, 60, 60])

    def test_starts_again_after_a_long_run(self):
        self.assertEqual(self.waits([1, 1, 600, 1]), [5, 10, 5, 10])


if __name__ == "__main__":
    unittest.main()
