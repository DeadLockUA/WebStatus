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
from webstatuslib.state import Row, State, report

ROOT = Path(__file__).resolve().parent.parent
VSCODE = {"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}


def raw(name, **fields):
    return json.dumps({"hook_event_name": name, "session_id": "s", "cwd": "d:\\git\\Demo", **fields}).encode()


class HookTest(HomeTest):
    def run_hook(self, data, env=VSCODE):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = hook.main(data, env, self.paths, 1_000_000.0)
        self.assertEqual((code, err.getvalue()), (0, ""))
        return out.getvalue()

    def test_reminder_until_first_report(self):
        for _ in range(2):
            text = self.run_hook(raw("UserPromptSubmit", prompt="Hi"))
            self.assertIn("not reported its status yet", text)
            self.assertIn("webstatus.py set pending --on", text)
            self.assertNotIn("COMMAND", text)
        self.put(report(self.states()[0], "s", "Demo", 1_000_001.0, "done"))
        self.assertEqual(self.run_hook(raw("UserPromptSubmit", prompt="Hi")), "")

    def test_reminder_only_for_user_prompts(self):
        self.put(State(Row(session_id="s", project="Demo"), {}))
        for data in (raw("UserPromptSubmit", prompt="<task-notification>"), raw("PostToolBatch"),
                     raw("Stop", stop_hook_active=True), raw("SessionStart"), raw("PermissionRequest", tool_name="Bash")):
            with self.subTest(data):
                self.assertEqual(self.run_hook(data), "")

    def test_silent_stop_asks_once(self):
        work = [{"type": "subagent", "id": "a1", "status": "running"}]
        self.put(State(Row(session_id="s", project="Demo", reported=True, background=True, note="Tests run"), {}))
        self.assertEqual(self.run_hook(raw("UserPromptSubmit", prompt="Do you need me?")), "")
        before = self.states()
        answer = json.loads(self.run_hook(raw("Stop", stop_hook_active=False, background_tasks=work)))
        self.assertEqual(answer["decision"], "block")
        self.assertIn("webstatus.py set working --background", answer["reason"])
        self.assertNotIn("COMMAND", answer["reason"])
        self.assertEqual(self.states(), before)  # no short red flash while the session answers

        self.assertEqual(self.run_hook(raw("Stop", stop_hook_active=True, background_tasks=work)), "")
        row = self.states()[0].row
        self.assertEqual((row.status, row.status_by), ("waiting", "hook"))

    def test_silent_stop_asks_a_red_session_again(self):
        self.put(State(Row(session_id="s", project="Demo", reported=True, status="waiting", note="status not reported"), {}))
        self.assertEqual(json.loads(self.run_hook(raw("Stop")))["decision"], "block")

    def test_silent_stop_gives_the_rule_to_a_session_that_never_reported(self):
        self.assertIn("Session status page", json.loads(self.run_hook(raw("Stop")))["reason"])

    def test_stop_after_a_report_asks_nothing(self):
        work = [{"type": "shell", "id": "s1", "status": "running"}]
        for status, fields in (("waiting", {}), ("done", {}), ("pending", {"dependency": "Engine"}),
                               ("working", {"background": True})):
            with self.subTest(status):
                self.put(report(State(None, {}), "s", "Demo", 1.0, status, **fields))
                self.assertEqual(self.run_hook(raw("Stop", background_tasks=work)), "")

    def test_never_fails(self):
        for data in (b"", b"not json", b"[]", b"\xff\xfe", raw("Unknown"), b'{"hook_event_name": "UserPromptSubmit"}'):
            with self.subTest(data):
                self.assertEqual(self.run_hook(data), "")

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
        self.run_hook(raw("Stop", stop_hook_active=True, last_assistant_message="SECRET-123",
                          session_crons=[{"prompt": "SECRET-123"}]))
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

        self.assertIn(b"not reported its status yet", run("hook", data=raw("UserPromptSubmit", prompt="Hi")))
        self.assertEqual(run("set", "waiting", "--note", "A or B?").strip(), b"waiting")
        self.assertEqual(run("hook", data=raw("Stop", background_tasks=[], session_crons=[])), b"")
        row = self.states()[0].row
        self.assertEqual((row.status, row.status_by, row.note, row.project), ("waiting", "session", "A or B?", "Demo"))


if __name__ == "__main__":
    unittest.main()
