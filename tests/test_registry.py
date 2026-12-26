import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from webstatuslib.registry import Snapshot, process_started, read

STARTED = {100: 555}.get  # only process 100 lives


class ProcessTest(unittest.TestCase):
    def test_own_process(self):
        self.assertGreater(process_started(os.getpid()), 130_000_000_000_000_000)
        self.assertEqual(process_started(os.getpid()), process_started(os.getpid()))

    def test_ended_process(self):
        process = subprocess.Popen([sys.executable, "-c", ""])
        process.wait()  # the open handle keeps the pid from being reused
        self.assertIsNone(process_started(process.pid))

    def test_no_such_process(self):
        self.assertIsNone(process_started(3))  # Windows pids are multiples of 4


class ReadTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def put(self, pid, text=None, **fields):
        data = {"pid": pid, "sessionId": "s1", "procStart": "555", "name": "Engine", **fields}
        (self.folder / f"{pid}.json").write_text(json.dumps(data) if text is None else text, encoding="utf-8")

    def check(self, names, complete):
        self.assertEqual(read(self.folder, STARTED), Snapshot(names, complete))

    def test_live_session(self):
        self.put(100, name="\u0417\u0432\u0443\u043a")
        self.check({"s1": "\u0417\u0432\u0443\u043a"}, True)

    def test_ended_session(self):
        self.put(200)
        self.check({}, True)

    def test_reused_pid(self):
        self.put(100, procStart="444")
        self.check({}, True)

    def test_unknown_start_time_counts_as_live(self):
        for value in (None, "soon"):
            self.put(100, procStart=value)
            self.check({"s1": "Engine"}, True)

    def test_missing_name(self):
        self.put(100, name=None)
        self.check({"s1": ""}, True)

    def test_damaged_file_live_pid(self):
        for text in ("", "{", "[]", "{}"):
            with self.subTest(text):
                self.put(100, text)
                self.check({}, False)

    def test_damaged_file_dead_pid(self):
        self.put(200, "")
        self.check({}, True)

    def test_other_files_ignored(self):
        (self.folder / "100.abc.key").write_text("secret")
        (self.folder / "notes.json").write_text("")
        self.check({}, True)

    def test_missing_folder(self):
        self.assertEqual(read(self.folder / "none", STARTED), Snapshot({}, False))


if __name__ == "__main__":
    unittest.main()
