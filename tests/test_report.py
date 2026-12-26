import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.helpers import HomeTest
from webstatuslib import report
from webstatuslib.state import Row, State

NOW = 1_000_000.0
ENV = {"CLAUDE_CODE_SESSION_ID": "s", "CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}


class ParseLeftTest(unittest.TestCase):
    def test_good(self):
        for text, seconds in {"40m": 2400, "2h": 7200, "1h30m": 5400, "0m": 0}.items():
            self.assertEqual(report.parse_left(text), seconds)

    def test_bad(self):
        for text in ("soon", "", "-5m", "40", "m", "9999999h"):
            with self.subTest(text), self.assertRaises(ValueError):
                report.parse_left(text)


class ReportCommandTest(HomeTest):
    def run_set(self, *argv, env=ENV):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = report.main(list(argv), env, self.paths, Path("d:/git/Demo"), NOW)
        return code, out.getvalue(), err.getvalue()

    def test_success_prints_one_line(self):
        result = self.run_set("working", "--task", "Engine sound", "--percent", "40", "--left", "40m", "--note", "Mixing")
        self.assertEqual(result, (0, "working\n", ""))
        row = self.states()[0].row
        self.assertEqual((row.session_id, row.project, row.task, row.note, row.percent, row.eta),
                         ("s", "Demo", "Engine sound", "Mixing", 40, NOW + 2400))

    def test_background(self):
        self.assertEqual(self.run_set("working", "--background")[0], 0)
        self.assertTrue(self.states()[0].row.background)

    def test_question(self):
        self.assertEqual(self.run_set("working", "--background", "--ask", "Full run?")[0], 0)
        self.assertEqual((self.states()[0].row.status, self.states()[0].row.question), ("working", "Full run?"))

    def test_working_without_estimate_gets_a_hint(self):
        for argv, missing in ((["working"], "--percent and --left"), (["working", "--percent", "40"], "--left"),
                              (["working", "--background", "--left", "1h"], None), (["working"], None)):
            with self.subTest(argv):
                code, out, err = self.run_set(*argv)
                self.assertEqual((code, err, out.splitlines()[0]), (0, "", "working"))
                self.assertEqual(out.splitlines()[1:], [f"No {missing} yet: {report.HINT}"] if missing else [])

    def test_no_hint_for_stopped_work(self):
        for argv in (["pending", "--on", "Engine"], ["waiting"], ["done"]):
            self.assertEqual(self.run_set(*argv)[1], argv[0] + "\n")

    def test_pending(self):
        self.assertEqual(self.run_set("pending", "--on", "Engine")[:2], (0, "pending\n"))
        row = self.states()[0].row
        self.assertEqual((row.status, row.dependency), ("pending", "Engine"))

    def test_bad_input(self):
        before = State(Row(session_id="s", project="Demo", task="T"), {})
        self.put(before)
        for argv in (["working", "--percent", "150"], ["working", "--percent", "-1"], ["working", "--left", "soon"],
                     ["paused"], [], ["working", "--colour", "red"], ["done", "--background"],
                     ["waiting", "--ask", "A or B?"], ["done", "--ask", ""],
                     ["pending"], ["pending", "--on", " "], ["working", "--on", "Engine"], ["pending", "--on", "E", "--background"]):
            with self.subTest(argv):
                code, out, err = self.run_set(*argv)
                self.assertEqual((code, out, err.count("\n")), (2, "", 1), err)
        self.assertEqual(self.states(), [before])

    def test_no_session_id(self):
        code, _, err = self.run_set("working", env={})
        self.assertEqual((code, err.count("\n")), (2, 1))
        self.assertFalse(self.paths.db.exists())

    def test_headless(self):
        code, _, _ = self.run_set("working", env={**ENV, "CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
        self.assertEqual(code, 0)
        self.assertFalse(self.paths.db.exists())

    def test_locked_database(self):
        self.lock_database()
        code, out, err = self.run_set("working")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("not saved", err)


if __name__ == "__main__":
    unittest.main()
