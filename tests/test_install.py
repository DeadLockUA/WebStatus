import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from install import BEGIN, END, InstallError, install, uninstall
from tests.helpers import HomeTest

ROOT = Path(__file__).resolve().parent.parent
PYTHON = Path("C:/Python312/python.exe")
EVENTS = {"SessionStart", "UserPromptSubmit", "PreToolUse", "PermissionRequest", "PostToolBatch", "SubagentStop", "Stop",
          "StopFailure", "Interrupt", "SessionEnd"}
SETTINGS = {
    "model": "opus",
    "permissions": {"allow": ["Bash(ls:*)"], "deny": ["Read(.env)"]},
    "hooks": {
        "Stop": [{"hooks": [{"type": "command", "command": "other-stop"}]}],
        "PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other-post"}]}],
    },
    "text": "\u0417\u0432\u0443\u043a",
}
RULES = "# My rules\n\nBe brief.\n"


class FakeAutostart:
    command = None

    def enable(self, command):
        self.command = command

    def disable(self):
        self.command = None


class InstallTest(HomeTest):
    def setUp(self):
        super().setUp()
        self.paths.claude.mkdir()
        self.write(self.paths.settings, json.dumps(SETTINGS, indent=2, ensure_ascii=False))
        self.write(self.paths.claude_md, RULES)
        self.autostart = FakeAutostart()
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)

    def write(self, path, text):
        path.write_bytes(text.encode("utf-8"))

    def install(self):
        return "\n".join(install(self.paths, ROOT, PYTHON, self.autostart))

    def uninstall(self, **options):
        return uninstall(self.paths, self.autostart, **options)

    def settings(self):
        return json.loads(self.paths.settings.read_text(encoding="utf-8"))

    def files(self):
        return {path.relative_to(self.home): path.read_bytes() for path in self.home.rglob("*") if path.is_file()}

    def app(self):
        return (self.paths.app / "webstatus.py").as_posix()

    def test_keeps_existing_settings(self):
        self.install()
        after = self.settings()
        self.assertEqual(after["hooks"]["Stop"][0], SETTINGS["hooks"]["Stop"][0])
        self.assertEqual(after["hooks"]["PostToolUse"], SETTINGS["hooks"]["PostToolUse"])
        self.assertEqual(after["permissions"]["allow"][0], "Bash(ls:*)")
        self.assertEqual(after["permissions"]["deny"], ["Read(.env)"])
        self.assertEqual((list(after), after["model"]), (list(SETTINGS), "opus"))

    def test_hook_events(self):
        self.install()
        found = {}
        for name, groups in self.settings()["hooks"].items():
            for group in groups:
                hook = group["hooks"][0]
                if self.paths.app.as_posix() in str(hook.get("args")):
                    self.assertEqual((hook["type"], hook["command"], hook["timeout"]), ("command", "python", 5))
                    found[name] = group.get("matcher")
        self.assertEqual(found, {name: "AskUserQuestion|ExitPlanMode" if name == "PreToolUse" else None for name in EVENTS})

    def run_hook(self, event="UserPromptSubmit"):
        """Runs the registered hook the way Claude Code does, in a folder with a file named like a standard module."""
        (self.home / "json.py").write_text("raise SystemExit(2)")
        hook = self.settings()["hooks"][event][-1]["hooks"][0]
        data = json.dumps({"hook_event_name": event, "session_id": "s", "cwd": str(self.home), "prompt": "Hi"}).encode()
        env = {**os.environ, "WEBSTATUS_HOME": str(self.home), "CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}
        done = subprocess.run([sys.executable, *hook["args"]], input=data, env=env, cwd=self.home, capture_output=True)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        return done.stdout

    def test_registered_hook_works(self):
        self.install()
        self.assertIn(b"not reported its status yet", self.run_hook())
        self.assertEqual(self.states()[0].row.status, "working")

    def test_registered_hook_never_blocks(self):
        self.install()
        (self.paths.app / "webstatus.py").write_text("raise SystemExit(2)")
        self.assertEqual(self.run_hook(), b"")
        shutil.rmtree(self.paths.app)
        self.assertEqual(self.run_hook(), b"")

    def test_failed_update_keeps_the_old_program(self):
        self.install()
        before = self.files()
        rename = Path.rename

        def failing(path, target):
            if path.name == "app.new":
                raise PermissionError("held by another program")
            return rename(path, target)

        with mock.patch.object(Path, "rename", failing), self.assertRaises(OSError):
            self.install()
        after = self.files()
        self.assertEqual({path: after.get(path) for path in before}, before)

    def test_damaged_rule_block(self):
        for text in (f"{BEGIN}\nx\n", f"x\n{END}\n", f"{END}\nmine\n{BEGIN}\n", f"{BEGIN}\n{BEGIN}\n{END}\n"):
            with self.subTest(text):
                self.write(self.paths.claude_md, text)
                before = self.files()
                for action in (self.install, self.uninstall):
                    with self.assertRaisesRegex(InstallError, "CLAUDE.md"):
                        action()
                self.assertEqual(self.files(), before)

    def test_permission_rule(self):
        self.install()
        self.install()
        self.assertEqual(self.settings()["permissions"]["allow"], ["Bash(ls:*)", f"Bash(python {self.app()} set:*)"])

    def test_rule_block(self):
        self.install()
        text = self.paths.claude_md.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(RULES))
        self.assertIn(f'`python {self.app()} set working --task "TASK" --percent N --left 40m`', text)
        self.assertNotIn("COMMAND", text)

    def test_twice_is_same(self):
        self.install()
        first = self.files()
        self.install()
        self.assertEqual(self.files(), first)

    def test_uninstall_restores(self):
        self.install()
        self.uninstall()
        self.assertEqual(self.settings(), SETTINGS)
        self.assertEqual(self.paths.claude_md.read_bytes(), RULES.encode())
        self.assertFalse(self.paths.app.exists())

    def test_uninstall_without_earlier_files(self):
        self.paths.settings.unlink()
        self.paths.claude_md.unlink()
        self.install()
        self.uninstall()
        self.assertEqual(self.settings(), {})
        self.assertFalse(self.paths.claude_md.exists())

    def test_uninstall_when_not_installed(self):
        before = self.files()
        self.uninstall()
        self.assertEqual(self.files(), before)

    def test_changes_by_others_survive(self):
        self.install()
        settings = self.settings()
        settings["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "later"}]})
        self.write(self.paths.settings, json.dumps(settings))
        self.write(self.paths.claude_md, self.paths.claude_md.read_text(encoding="utf-8") + "\nLater rule.\n")
        self.uninstall()
        self.assertEqual([group["hooks"][0]["command"] for group in self.settings()["hooks"]["Stop"]], ["other-stop", "later"])
        self.assertEqual(self.paths.claude_md.read_text(encoding="utf-8"), RULES + "\nLater rule.\n")

    def test_backup(self):
        original = self.paths.settings.read_bytes()
        self.install()
        self.install()
        self.assertEqual((self.paths.claude / "settings.json.webstatus-backup").read_bytes(), original)
        self.assertEqual((self.paths.claude / "CLAUDE.md.webstatus-backup").read_bytes(), RULES.encode())

    def test_invalid_settings(self):
        for text in ('{"hooks": ', "[]", '{"hooks": []}', '{"permissions": {"allow": "all"}}', '{"hooks": {"Stop": {}}}'):
            with self.subTest(text):
                self.write(self.paths.settings, text)
                before = self.files()
                with self.assertRaisesRegex(InstallError, "settings.json"):
                    self.install()
                self.assertEqual(self.files(), before)
                self.assertIsNone(self.autostart.command)

    def test_bom_and_non_ascii(self):
        self.write(self.paths.settings, "\ufeff" + json.dumps(SETTINGS))
        self.install()
        self.assertIn("\u0417\u0432\u0443\u043a", self.paths.settings.read_text(encoding="utf-8"))

    def test_line_endings(self):
        self.write(self.paths.claude_md, RULES.replace("\n", "\r\n"))
        self.install()
        data = self.paths.claude_md.read_bytes()
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.uninstall()
        self.assertEqual(self.paths.claude_md.read_bytes(), RULES.replace("\n", "\r\n").encode())

    def test_autostart(self):
        self.install()
        self.assertEqual(self.autostart.command,
                         f'"{PYTHON.with_name("pythonw.exe")}" "{self.paths.app / "webstatus.py"}" serve')
        self.uninstall()
        self.assertIsNone(self.autostart.command)

    def test_uninstall_keeps_data(self):
        self.install()
        self.paths.db.write_bytes(b"data")
        self.uninstall()
        self.assertTrue(self.paths.db.exists())
        self.uninstall(delete_data=True)
        self.assertFalse(self.paths.data.exists())

    def test_uninstall_says_what_it_could_not_delete(self):
        self.install()
        with open(self.paths.data / "held", "w"):
            lines = "\n".join(self.uninstall(delete_data=True))
        self.assertIn(f"Not everything could be deleted: {self.paths.data}", lines)

    def test_config_dir_warning(self):
        self.assertNotIn("CLAUDE_CONFIG_DIR", self.install())
        os.environ["CLAUDE_CONFIG_DIR"] = "d:/other"
        self.assertIn("CLAUDE_CONFIG_DIR", self.install())

    def test_printed_help(self):
        text = self.install()
        self.assertRegex(text, r"http://\S+:8787")
        self.assertIn('New-NetFirewallRule -DisplayName "WebStatus" -Direction Inbound -Action Allow -Protocol TCP '
                      "-LocalPort 8787 -Profile Private -RemoteAddress LocalSubnet", text)

    def test_installed_program_runs(self):
        self.install()
        self.assertFalse(list(self.paths.app.rglob("__pycache__")))
        env = {**os.environ, "WEBSTATUS_HOME": str(self.home), "CLAUDE_CODE_SESSION_ID": "s", "CLAUDE_CODE_ENTRYPOINT": ""}
        done = subprocess.run([sys.executable, self.app(), "set", "done"], env=env, cwd=self.home, capture_output=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, b"done"), done.stderr)


if __name__ == "__main__":
    unittest.main()
