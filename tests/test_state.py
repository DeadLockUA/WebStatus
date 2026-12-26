import unittest
from dataclasses import replace

from webstatuslib.state import MAIN, Mark, Row, State, on_event, prompt_digest, report

NOW = 1_000_000.0
FORECAST = {"percent": 40, "eta": NOW + 600, "estimated_at": NOW - 60}
AGENT = {"type": "subagent", "id": "a1", "status": "running"}
SHELL = {"type": "shell", "id": "s1", "status": "running"}
AGENT_WAITS = ("<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n"
               '<summary>Agent "Tests" is waiting on its own background work</summary>\n</task-notification>')
AGENT_ENDED = '<task-notification>\n<summary>Agent "Tests" finished</summary>\n</task-notification>'


def row(**fields):
    return Row(**{"session_id": "s", "project": "Demo", "changed_at": 1.0, **fields})


def state(marks=None, **fields):
    return State(row(**fields), marks or {})


def mark(kind="permission"):
    return Mark(kind, "text", 5.0)


def event(name, **fields):
    return {"hook_event_name": name, "session_id": "s", "cwd": "d:\\git\\Demo", **fields}


def prompt(text="Please go on"):
    return event("UserPromptSubmit", prompt=text)


def stop(tasks=(), crons=()):
    return event("Stop", background_tasks=list(tasks), session_crons=[{"id": "c", "prompt": c} for c in crons])


class EventTest(unittest.TestCase):
    def test_session_start_creates_no_row(self):
        self.assertIsNone(on_event(State(None, {}), event("SessionStart"), NOW).row)

    def test_session_start_reopens(self):
        after = on_event(state(status="waiting", closed_at=9.0, closed_by="hook"), event("SessionStart"), NOW).row
        self.assertEqual((after.closed_at, after.closed_by, after.status), (None, "", "waiting"))

    def test_first_prompt_creates_row(self):
        after = on_event(State(None, {}), prompt(), NOW).row
        self.assertEqual((after.session_id, after.status, after.project, after.changed_at), ("s", "working", "Demo", NOW))

    def test_prompt_reopens(self):
        self.assertIsNone(on_event(state(closed_at=9.0, closed_by="server"), prompt(), NOW).row.closed_at)

    def test_prompt_after_done_clears(self):
        after = on_event(state(status="done", task="T", note="N", **FORECAST), prompt(), NOW).row
        self.assertEqual((after.status, after.task, after.note), ("working", "", ""))
        self.assertEqual((after.percent, after.eta, after.estimated_at), (None, None, None))

    def test_prompt_after_waiting_keeps_task(self):
        before = state({MAIN: mark(), "a1": mark()}, status="waiting", status_by="session", task="T", note="N",
                       background=True, **FORECAST)
        after = on_event(before, prompt(), NOW)
        self.assertEqual((after.row.status, after.row.task, after.row.note), ("working", "T", ""))
        self.assertEqual((after.row.percent, after.row.eta), (40, NOW + 600))
        self.assertFalse(after.row.background)
        self.assertEqual(set(after.marks), {"a1"})

    def test_wake_up_keeps_question(self):
        before = state({MAIN: mark()}, status="waiting", status_by="session", note="A or B?")
        for text in ("<task-notification>\n<task-id>x", '<agent-message from="a1">', '<cross-session-message from="uds:x">',
                     "Another Claude session sent a message:", '[Cross-session idle notice] "Demo", which you asked',
                     "[Cross-session delivery notice] Held"):
            with self.subTest(text):
                self.assertEqual(on_event(before, prompt(text), NOW), before)

    def test_wake_up_keeps_done(self):
        before = state(status="done", status_by="session", task="T")
        self.assertEqual(on_event(before, prompt("<task-notification>"), NOW), before)

    def test_wake_up_removes_background(self):
        after = on_event(state(background=True), prompt("<task-notification>"), NOW).row
        self.assertEqual((after.status, after.background), ("working", False))

    def test_pending_survives_stop(self):
        before = state(status="pending", status_by="session", dependency="Engine")
        self.assertEqual(on_event(before, stop(), NOW), before)

    def test_wake_up_ends_pending(self):
        before = state(status="pending", status_by="session", dependency="Engine", note="Tests")
        after = on_event(before, prompt("Another Claude session sent a message:"), NOW)
        self.assertEqual((after.row.status, after.row.dependency, after.row.changed_at), ("working", "", NOW))
        self.assertEqual(on_event(after, stop(), NOW).row.status, "waiting")

    def test_other_changes_end_pending(self):
        before = state(status="pending", status_by="session", dependency="Engine")
        for happened, status in ((prompt(), "working"), (event("Interrupt"), "waiting"), (event("StopFailure"), "waiting")):
            with self.subTest(happened["hook_event_name"]):
                after = on_event(before, happened, NOW).row
                self.assertEqual((after.status, after.dependency), (status, ""))

    def test_report_sets_and_clears_dependency(self):
        before = report(State(None, {}), "s", "Demo", NOW, "pending", dependency=" Engine\nsound ")
        self.assertEqual((before.row.status, before.row.dependency), ("pending", "Engine sound"))
        for status in ("working", "waiting", "done"):
            with self.subTest(status):
                self.assertEqual(report(before, "s", "Demo", NOW, status).row.dependency, "")

    def test_wake_up_creates_no_row(self):
        self.assertIsNone(on_event(State(None, {}), prompt("<task-notification>"), NOW).row)

    def test_timer_is_a_wake_up(self):
        before = on_event(state(status="done", status_by="session", task="T"), stop(crons=[" Ping the cache\n"]), NOW)
        self.assertEqual(on_event(before, prompt("Ping the cache"), NOW), before)
        self.assertEqual(on_event(before, prompt("Something else"), NOW).row.status, "working")

    def test_timer_prompt_is_not_stored(self):
        after = on_event(state(), stop(crons=["Ping the cache"]), NOW)
        self.assertNotIn("Ping", repr(after))

    def test_long_timer_prompt(self):
        clipped = "x" * 1000 + "\u2026 [+500 chars]"
        self.assertEqual(prompt_digest(clipped), prompt_digest("x" * 1500))

    def test_user_prompt_with_a_tag(self):
        after = on_event(state(status="done"), prompt("<browser_instruction># Claude in Chrome"), NOW)
        self.assertEqual(after.row.status, "working")

    def test_permission_mark(self):
        after = on_event(state(), event("PermissionRequest", tool_name="Bash"), NOW)
        self.assertEqual(after.marks, {MAIN: Mark("permission", "needs permission: Bash", NOW)})
        self.assertEqual(after.row, row())

    def test_question_mark(self):
        for name in ("PreToolUse", "PermissionRequest"):
            for tool in ("AskUserQuestion", "ExitPlanMode"):
                with self.subTest(name=name, tool=tool):
                    after = on_event(state(), event(name, tool_name=tool), NOW)
                    self.assertEqual(after.marks, {MAIN: Mark("question", "question for you", NOW)})

    def test_other_pre_tool_use_ignored(self):
        self.assertEqual(on_event(state(), event("PreToolUse", tool_name="Bash"), NOW), state())

    def test_batch_clears_own_mark_only(self):
        after = on_event(state({MAIN: mark(), "a1": mark()}), event("PostToolBatch"), NOW)
        self.assertEqual(set(after.marks), {"a1"})

    def test_answered_question_resumes(self):
        after = on_event(state({MAIN: mark("question")}, status="waiting", status_by="session"), event("PostToolBatch"), NOW)
        self.assertEqual((after.row.status, after.marks), ("working", {}))

    def test_permission_does_not_undo_report(self):
        after = on_event(state({MAIN: mark()}, status="waiting", status_by="session"), event("PostToolBatch"), NOW)
        self.assertEqual((after.row.status, after.marks), ("waiting", {}))

    def test_activity_undoes_hook_waiting(self):
        after = on_event(state(status="waiting", note="interrupted"), event("PostToolBatch"), NOW).row
        self.assertEqual((after.status, after.note), ("working", ""))

    def test_subagent_activity_does_not_undo(self):
        after = on_event(state(status="waiting"), event("PostToolBatch", agent_id="a1"), NOW).row
        self.assertEqual(after.status, "waiting")

    def test_subagent_stop(self):
        self.assertEqual(on_event(state({"a1": mark()}), event("SubagentStop", agent_id="a1"), NOW).marks, {})

    def test_stop_keeps_reported(self):
        for status in ("done", "waiting"):
            with self.subTest(status):
                before = state(status=status, status_by="session", note="N")
                self.assertEqual(on_event(before, stop(), NOW), before)

    def test_stop_clears_main_mark(self):
        self.assertEqual(on_event(state({MAIN: mark()}, status="done"), stop(), NOW).marks, {})

    def test_stop_without_report(self):
        after = on_event(state(), stop(), NOW).row
        self.assertEqual((after.status, after.status_by, after.note), ("waiting", "hook", "status not reported"))
        self.assertEqual(after.changed_at, NOW)

    def test_stop_keeps_earlier_note(self):
        self.assertEqual(on_event(state(note="Building"), stop(), NOW).row.note, "Building (status not reported)")

    def test_stop_dev_server_is_not_enough(self):
        self.assertEqual(on_event(state(), stop([SHELL]), NOW).row.status, "waiting")

    def test_stop_with_background(self):
        for given in (stop([SHELL]), stop(crons=["later"])):
            self.assertEqual(on_event(state(background=True), given, NOW).row.status, "working")

    def test_stop_background_flag_but_no_work(self):
        for given in (stop(), event("Stop")):
            self.assertEqual(on_event(state(background=True), given, NOW).row.status, "waiting")

    def test_wake_up_keeps_green_while_agents_run(self):
        after = state(status="working", status_by="session", background=True, note="Three reviewers")
        for _ in range(2):  # a session can be woken many times
            after = on_event(after, prompt("Another Claude session sent a message:"), NOW)
            after = on_event(after, stop([AGENT, SHELL]), NOW)
            self.assertEqual((after.row.status, after.row.note), ("working", "Three reviewers"))
        after = on_event(after, prompt("<task-notification>"), NOW)
        self.assertEqual(on_event(after, stop([SHELL], crons=["later"]), NOW).row.status, "waiting")

    def test_agent_that_waits_for_its_own_work_keeps_green(self):
        before = state(status_by="session", background=True, note="Tests run")
        for tasks in ((), (SHELL,)):  # the agent itself is no longer listed as running
            with self.subTest(tasks=tasks):
                after = on_event(on_event(before, prompt(AGENT_WAITS), NOW), stop(tasks), NOW)
                self.assertEqual((after.row.status, after.row.note), ("working", "Tests run"))
                after = on_event(on_event(after, prompt("Another Claude session sent a message:"), NOW), stop(tasks), NOW)
                self.assertEqual(after.row.status, "working")
                after = on_event(on_event(after, prompt(AGENT_ENDED), NOW), stop(tasks), NOW)
                self.assertEqual((after.row.status, after.row.note), ("waiting", "Tests run (status not reported)"))

    def test_message_from_another_session_keeps_green(self):
        before = state(status_by="session", background=True, note="Tests run", question="A or B?")
        after = on_event(before, prompt('<cross-session-message from="uds:x" from-name="Demo">'), NOW)
        after = on_event(after, stop([AGENT]), NOW).row
        self.assertEqual((after.status, after.note, after.question), ("working", "Tests run", "A or B?"))

    def test_waiting_agent_alone_does_not_keep_green(self):
        woken = on_event(state(background=True), prompt(AGENT_WAITS), NOW)
        for name, before in (
            ("never in the background", on_event(state(), prompt(AGENT_WAITS), NOW)),
            ("the user wrote", on_event(woken, prompt(), NOW)),
            ("the user quoted it", on_event(state(background=True), prompt("Why? " + AGENT_WAITS), NOW)),
        ):
            with self.subTest(name):
                self.assertEqual(on_event(before, stop([SHELL]), NOW).row.status, "waiting")

    def test_running_agents_alone_do_not_keep_green(self):
        woken = on_event(state(background=True), prompt("<task-notification>"), NOW)
        for name, before in (
            ("never in the background", on_event(state(), prompt("<task-notification>"), NOW)),
            ("the user wrote", on_event(woken, prompt(), NOW)),
            ("other work was reported", report(woken, "s", "Demo", NOW, "working")),
        ):
            with self.subTest(name):
                self.assertEqual(on_event(before, stop([AGENT]), NOW).row.status, "waiting")

    def test_question_stays_until_the_user_writes(self):
        before = state(background=True, question="Full run?")
        after = on_event(on_event(before, prompt("<task-notification>"), NOW), stop([AGENT]), NOW)
        self.assertEqual((after.row.status, after.row.question), ("working", "Full run?"))
        self.assertEqual(on_event(after, prompt(), NOW).row.question, "")

    def test_stop_without_report_names_the_question(self):
        after = on_event(state(note="Tests run", question="Full run?"), stop(), NOW).row
        self.assertEqual((after.status, after.note), ("waiting", "Full run? (status not reported)"))

    def test_stop_and_subagent_marks(self):
        before = state({"a1": mark()}, status="done")
        self.assertEqual(set(on_event(before, stop([AGENT]), NOW).marks), {"a1"})
        self.assertEqual(set(on_event(before, stop([{**AGENT, "type": "workflow"}]), NOW).marks), {"a1"})
        self.assertEqual(on_event(before, stop([SHELL]), NOW).marks, {})

    def test_stop_failure(self):
        after = on_event(state(), event("StopFailure", error="rate_limit"), NOW).row
        self.assertEqual((after.status, after.status_by, after.note), ("waiting", "hook", "stopped: rate_limit"))

    def test_interrupt(self):
        after = on_event(state({MAIN: mark(), "a1": mark()}), event("Interrupt"), NOW)
        self.assertEqual((after.row.status, after.row.status_by, after.row.note), ("waiting", "hook", "interrupted"))
        self.assertEqual(set(after.marks), {"a1"})  # the background agent may still be blocked

    def test_every_event_but_the_end_reopens(self):
        given = [event("SessionStart"), prompt(), prompt("<task-notification>"), event("PermissionRequest", tool_name="Bash"),
                 event("PreToolUse", tool_name="AskUserQuestion"), event("PostToolBatch"), stop(),
                 event("StopFailure", error="x"), event("Interrupt")]
        for each in given:
            with self.subTest(each):
                after = on_event(state(closed_at=9.0, closed_by="hook"), each, NOW).row
                self.assertEqual((after.closed_at, after.closed_by), (None, ""))

    def test_blocked_session_without_row_is_shown(self):
        for given, status, marks in (
            (event("PermissionRequest", tool_name="Bash", agent_id="a1"), "working", {"a1"}),
            (event("PreToolUse", tool_name="AskUserQuestion"), "working", {MAIN}),
            (stop(), "waiting", set()),
            (event("StopFailure", error="rate_limit"), "waiting", set()),
        ):
            with self.subTest(given):
                after = on_event(State(None, {}), given, NOW)
                self.assertEqual((after.row.project, after.row.status, set(after.marks)), ("Demo", status, marks))

    def test_clear_deletes(self):
        after = on_event(state({"a1": mark()}), event("SessionEnd", reason="clear"), NOW)
        self.assertEqual(after, State(None, {}))

    def test_session_end_closes(self):
        after = on_event(state(), event("SessionEnd", reason="other"), NOW).row
        self.assertEqual((after.closed_at, after.closed_by), (NOW, "hook"))

    def test_events_without_row(self):
        for name in ("SessionStart", "PreToolUse", "PostToolBatch", "SubagentStop", "Interrupt", "SessionEnd", "Unknown"):
            with self.subTest(name):
                given = event(name, tool_name="Bash", reason="other", agent_id="a1")
                self.assertEqual(on_event(State(None, {}), given, NOW), State(None, {}))


class ReportTest(unittest.TestCase):
    def send(self, before, status, **options):
        return report(before, "s", "Demo", NOW, status, **options)

    def test_report_creates_row(self):
        after = self.send(State(None, {}), "working", task="T").row
        self.assertEqual((after.session_id, after.project, after.task, after.status_by), ("s", "Demo", "T", "session"))

    def test_report_keeps_omitted(self):
        after = self.send(state(task="T", **FORECAST), "waiting", note="Pick").row
        self.assertEqual((after.status, after.task, after.note, after.percent, after.eta),
                         ("waiting", "T", "Pick", 40, NOW + 600))

    def test_report_clears_note(self):
        self.assertEqual(self.send(state(note="N"), "working").row.note, "")

    def test_report_estimate(self):
        after = self.send(state(), "working", percent=40, left=2400).row
        self.assertEqual((after.percent, after.eta, after.estimated_at), (40, NOW + 2400, NOW))

    def test_time_alone_keeps_the_moment_of_the_percentage(self):
        after = self.send(state(**FORECAST), "working", left=60).row
        self.assertEqual((after.percent, after.eta, after.estimated_at), (40, NOW + 60, NOW - 60))

    def test_new_task_drops_the_old_forecast(self):
        for before in (state(task="A", **FORECAST), state(status="done", task="B", **FORECAST)):
            after = self.send(before, "working", task="B").row
            self.assertEqual((after.percent, after.eta, after.estimated_at), (None, None, None))
        after = self.send(state(task="A", **FORECAST), "working", task="B", percent=5).row
        self.assertEqual((after.percent, after.eta, after.estimated_at), (5, None, NOW))

    def test_repeated_done_keeps_the_task(self):
        after = self.send(state(status="done", task="B", **FORECAST), "done").row
        self.assertEqual((after.task, after.percent), ("B", 40))

    def test_report_background(self):
        self.assertTrue(self.send(state(), "working", background=True).row.background)
        self.assertFalse(self.send(state(background=True), "working").row.background)

    def test_report_question(self):
        asked = self.send(state(), "working", question=" Full\nrun? ")
        self.assertEqual(asked.row.question, "Full run?")
        self.assertEqual(self.send(asked, "working", percent=50).row.question, "Full run?")
        self.assertEqual(self.send(asked, "working", question="").row.question, "")
        for status in ("waiting", "pending", "done"):
            with self.subTest(status):
                self.assertEqual(self.send(asked, status).row.question, "")

    def test_report_clears_main_mark(self):
        self.assertEqual(set(self.send(state({MAIN: mark(), "a1": mark()}), "working").marks), {"a1"})

    def test_report_cuts_text(self):
        after = self.send(state(), "working", task="ab\n" * 100, note="x" * 300).row
        self.assertNotIn("\n", after.task)
        self.assertLessEqual(len(after.task), 120)
        self.assertEqual(len(after.note), 120)

    def test_changed_at(self):
        first = self.send(state(status="done"), "working")
        again = report(first, "s", "Demo", NOW + 50, "working")
        self.assertEqual(again.row.changed_at, NOW)

    def test_report_reopens(self):
        self.assertIsNone(self.send(state(closed_at=1.0, closed_by="server"), "working").row.closed_at)

    def test_report_does_not_change_its_input(self):
        before = state({MAIN: mark()})
        self.send(before, "done")
        self.assertEqual(before, state({MAIN: mark()}))
        self.assertEqual(replace(before.row), row())


if __name__ == "__main__":
    unittest.main()
