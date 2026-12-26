import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.helpers import HomeTest
from webstatuslib import hook

ROOT = Path(__file__).resolve().parent.parent
VSCODE = {"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}


def raw(name, **fields):
    return json.dumps({"hook_event_name": name, "session_id": "s", "cwd": "d:\\git\\Demo", **fields}).encode()


class HookTest(HomeTest):
    def run_hook(self, data, env=VSCODE):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = hook.main(data, env, self.paths, 1_000_000.0)
        self.assertEqual((code, out.getvalue(), err.getvalue()), (0, "", ""))

    def test_never_fails(self):
        for data in (b"", b"not json", b"[]", b"\xff\xfe", raw("Unknown"), b'{"hook_event_name": "UserPromptSubmit"}'):
            with self.subTest(data):
                self.run_hook(data)

    def test_locked_database(self):
        self.lock_database()
        self.run_hook(raw("UserPromptSubmit", prompt="Hi"))
        self.assertIn("OperationalError in UserPromptSubmit", self.paths.log.read_text())

    def test_headless_ignored(self):
        self.run_hook(raw("UserPromptSubmit", prompt="Hi"), {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
        self.assertFalse(self.paths.db.exists())

    def test_unknown_kind_is_shown(self):
        self.run_hook(raw("UserPromptSubmit", prompt="Hi"), {})
        self.assertEqual(len(self.states()), 1)

    def test_irrelevant_tool_does_not_open_database(self):
        self.run_hook(raw("PreToolUse", tool_name="Bash"))
        self.assertFalse(self.paths.db.exists())

    def test_prompt_not_stored(self):
        self.run_hook(raw("UserPromptSubmit", prompt="SECRET-123"))
        self.run_hook(raw("PermissionRequest", tool_name="Bash", tool_input={"command": "SECRET-123"}))
        self.run_hook(raw("Stop", last_assistant_message="SECRET-123", session_crons=[{"prompt": "SECRET-123"}]))
        self.run_hook(b"SECRET-123")
        files = [path for path in self.paths.data.rglob("*") if path.is_file()]
        self.assertTrue(files)
        for path in files:
            self.assertNotIn(b"SECRET-123", path.read_bytes(), path.name)

    def test_error_is_logged(self):
        self.paths.data.mkdir(parents=True)
        self.paths.db.write_bytes(b"this is not a database" * 100)
        self.run_hook(raw("UserPromptSubmit", prompt="Hi"))
        self.assertIn("DatabaseError in UserPromptSubmit", self.paths.log.read_text())

    def test_log_is_cut(self):
        self.paths.data.mkdir(parents=True)
        self.paths.log.write_text("old line\n" * 20_000)
        self.run_hook(b"not json")
        self.assertLess(self.paths.log.stat().st_size, 100_000)
        self.assertIn("JSONDecodeError", self.paths.log.read_text().splitlines()[-1])

    def test_end_to_end(self):
        env = {**os.environ, "WEBSTATUS_HOME": str(self.home), "CLAUDE_CODE_SESSION_ID": "s", **VSCODE}

        def run(*argv, data=b""):
            done = subprocess.run([sys.executable, ROOT / "webstatus.py", *argv], input=data, env=env, capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout

        self.assertEqual(run("hook", data=raw("UserPromptSubmit", prompt="Hi")), b"")
        self.assertEqual(run("set", "waiting", "--note", "A or B?").strip(), b"waiting")
        self.assertEqual(run("hook", data=raw("Stop", background_tasks=[], session_crons=[])), b"")
        row = self.states()[0].row
        self.assertEqual((row.status, row.status_by, row.note, row.project), ("waiting", "session", "A or B?", "Demo"))


if __name__ == "__main__":
    unittest.main()
