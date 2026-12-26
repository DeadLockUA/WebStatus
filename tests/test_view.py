import json
import unittest
from dataclasses import replace

from tests.helpers import HomeTest
from webstatuslib.registry import Snapshot
from webstatuslib.state import Mark, Row, State, on_event, report
from webstatuslib.store import Store
from webstatuslib.view import Reconciler, payload

NOW = 1_000_000.0
DAY = 24 * 3600
GONE = Snapshot({}, True)
UNKNOWN = Snapshot({}, False)
LIVE = Snapshot({"session-1": "Engine"}, True)


def state(session_id="session-1", marks=None, **fields):
    return State(Row(**{"session_id": session_id, "project": "Demo", "changed_at": NOW - 100, **fields}), marks or {})


class ReconcilerTest(HomeTest):
    def setUp(self):
        super().setUp()
        self.store = Store(self.paths.db)
        self.addCleanup(self.store.close)
        self.reconciler = Reconciler(self.store)

    def watch(self, snapshot, start, stop):
        """Runs every 5 seconds, as the server does."""
        for now in range(int(start), int(stop) + 1, 5):
            self.reconciler.run(snapshot, now)

    def row_after(self, *steps):
        for snapshot, now in steps:
            self.reconciler.run(snapshot, now)
        rows = self.store.all()
        return rows[0].row if rows else None

    def test_closes_after_30_seconds(self):
        self.put(state())
        self.watch(GONE, NOW, NOW + 25)
        self.assertIsNone(self.row_after((GONE, NOW + 29)).closed_at)
        row = self.row_after((GONE, NOW + 30))
        self.assertEqual((row.closed_at, row.closed_by, row.status), (NOW, "server", "working"))

    def test_short_absence_does_not_add_up(self):
        self.put(state())
        self.watch(GONE, NOW, NOW + 20)
        self.watch(LIVE, NOW + 25, NOW + 25)
        self.watch(GONE, NOW + 30, NOW + 55)
        self.assertIsNone(self.store.all()[0].row.closed_at)

    def test_absences_with_a_pause_between_do_not_add_up(self):
        self.put(state(status="done"))
        self.assertIsNone(self.row_after((GONE, NOW), (GONE, NOW + 600)).closed_at)

    def test_incomplete_never_closes(self):
        self.put(state())
        self.assertIsNone(self.row_after(*[(UNKNOWN, NOW + step) for step in range(0, 600, 5)]).closed_at)

    def test_reappearing_heals(self):
        self.put(state(closed_at=NOW, closed_by="server"))
        row = self.row_after((LIVE, NOW + 5))
        self.assertEqual((row.closed_at, row.closed_by), (None, ""))

    def test_live_does_not_undo_session_end(self):
        self.put(state(closed_at=NOW, closed_by="hook"))
        self.assertEqual(self.row_after((LIVE, NOW + 1)).closed_at, NOW)

    def test_reopened_session_gets_a_new_30_seconds(self):
        self.put(state())
        self.watch(GONE, NOW, NOW + 30)
        self.assertIsNotNone(self.store.all()[0].row.closed_at)
        self.store.update("session-1", lambda s: on_event(s, {"hook_event_name": "SessionStart"}, NOW + 40))
        self.assertIsNone(self.row_after((GONE, NOW + 41)).closed_at)

    def test_closed_done_is_deleted(self):
        self.put(state(status="done", closed_at=NOW, closed_by="hook"))
        self.assertIsNone(self.row_after((LIVE, NOW)))

    def test_vanished_done_is_deleted(self):
        self.put(state(status="done"))
        self.watch(GONE, NOW, NOW + 30)
        self.assertEqual(self.store.all(), [])

    def test_closed_unfinished_kept_7_days(self):
        self.put(state(status="waiting", closed_at=NOW, closed_by="hook"))
        self.assertIsNotNone(self.row_after((GONE, NOW + 7 * DAY - 1)))
        self.assertIsNone(self.row_after((GONE, NOW + 7 * DAY)))

    def test_name_is_stored(self):
        self.put(state())
        self.assertEqual(self.row_after((LIVE, NOW)).name, "Engine")
        self.assertEqual(self.row_after((GONE, NOW + 1), (GONE, NOW + 40)).name, "Engine")

    def test_empty_name_does_not_replace(self):
        self.put(state(name="Old"))
        self.assertEqual(self.row_after((Snapshot({"session-1": ""}, True), NOW)).name, "Old")


class PayloadTest(unittest.TestCase):
    def one(self, given):
        return payload([given], NOW)["sessions"][0]

    def test_all_fields(self):
        given = state(status="waiting", task="T", note="N", percent=40, eta=NOW + 60, estimated_at=NOW - 60, name="Engine")
        self.assertEqual(payload([given], NOW), {"now": NOW, "waiting": 1, "questions": 0, "sessions": [{
            "id": "session-", "project": "Demo", "name": "Engine", "task": "T", "note": "N", "status": "waiting",
            "last_status": "waiting", "percent": 40, "eta": NOW + 60, "estimated_at": NOW - 60, "since": NOW - 100,
            "dependency": "", "question": "", "awaited": False, "awaits": []}]})

    def test_name_fallback(self):
        self.assertEqual(self.one(state("0123456789"))["name"], "01234567")

    def test_mark_is_waiting(self):
        marks = {"a1": Mark("question", "newer", NOW - 5), "main": Mark("permission", "older", NOW - 9)}
        data = payload([state(marks=marks, note="N")], NOW)
        shown = data["sessions"][0]
        self.assertEqual((data["waiting"], shown["status"], shown["last_status"]), (1, "waiting", "working"))
        self.assertEqual((shown["note"], shown["since"]), ("older", NOW - 9))

    def test_mark_on_waiting_row_keeps_since(self):
        self.assertEqual(self.one(state(status="waiting", marks={"a": Mark("question", "q", NOW)}))["since"], NOW - 100)

    def test_closed_ignores_marks(self):
        data = payload([state(marks={"main": Mark("question", "q", NOW)}, note="N", closed_at=NOW - 7)], NOW)
        shown = data["sessions"][0]
        self.assertEqual((data["waiting"], shown["status"], shown["last_status"]), (0, "closed", "working"))
        self.assertEqual((shown["note"], shown["since"]), ("N", NOW - 7))

    def test_dependency_only_while_pending(self):
        fields = {"status": "pending", "dependency": "Engine"}
        self.assertEqual(self.one(state(**fields))["dependency"], "Engine")
        self.assertEqual(payload([state(**fields)], NOW)["waiting"], 0)
        self.assertEqual(self.one(state(closed_at=NOW, **fields))["dependency"], "")
        self.assertEqual(self.one(state(marks={"a": Mark("question", "q", NOW)}, **fields))["dependency"], "")

    def test_question_only_while_working(self):
        asked = {"question": "Full run?", "note": "Tests run"}
        data = payload([state(**asked)], NOW)
        shown = data["sessions"][0]
        self.assertEqual((shown["status"], shown["question"], shown["note"]), ("working", "Full run?", "Tests run"))
        self.assertEqual((data["waiting"], data["questions"]), (0, 1))
        for name, given in (("waiting", state(status="waiting", **asked)), ("closed", state(closed_at=NOW, **asked)),
                            ("blocked", state(marks={"a": Mark("permission", "p", NOW)}, **asked))):
            with self.subTest(name):
                data = payload([given], NOW)
                self.assertEqual((data["sessions"][0]["question"], data["questions"]), ("", 0))

    def test_awaited(self):
        long = "Long  name " * 20
        given = [state("a", name="Engine"), state("b", name=long), state("c", name="Other"),
                 report(state("d", name="D"), "d", "Demo", NOW, "pending", dependency="engine"),
                 report(state("e", name="E"), "e", "Demo", NOW, "pending", dependency=long),
                 state("f", name="F", status="pending", dependency="Other", closed_at=NOW)]
        self.assertEqual({s["id"] for s in payload(given, NOW)["sessions"] if s["awaited"]}, {"a", "b"})

    def test_awaits(self):
        def pending(session_id, dependency, **fields):
            return state(session_id, name=session_id.upper(), status="pending", dependency=dependency, **fields)

        given = [state("a", name="Engine"), state("b1", name="Twin"), state("b2", name="Twin", closed_at=NOW),
                 pending("c", "engine "), pending("d", "Twin"), pending("e", "Unknown"), pending("f", "F"),
                 pending("g", "Engine", closed_at=NOW)]
        awaits = {s["id"]: sorted(s["awaits"]) for s in payload(given, NOW)["sessions"] if s["awaits"]}
        self.assertEqual(awaits, {"c": ["a"], "d": ["b1", "b2"]})

    def test_order(self):
        given = [
            state("closed-old", closed_at=NOW - 90), state("closed-new", closed_at=NOW - 10),
            state("done-old", status="done", changed_at=1), state("done-new", status="done", changed_at=2),
            state("work-old", changed_at=1), state("work-new", changed_at=2),
            state("work-asks", changed_at=0, question="A or B?"),
            state("wait-new", status="waiting", changed_at=2), state("wait-old", status="waiting", changed_at=1),
            state("pend-new", status="pending", changed_at=2), state("pend-old", status="pending", changed_at=1),
        ]
        given = [replace(s, row=replace(s.row, name=s.row.session_id)) for s in given]
        self.assertEqual([s["name"] for s in payload(given, NOW)["sessions"]],
                         ["wait-old", "wait-new", "pend-old", "pend-new", "work-asks", "work-new", "work-old", "done-new", "done-old",
                          "closed-new", "closed-old"])

    def test_eta_after_midnight(self):
        late = 1_800_055_800.0
        given = report(State(None, {}), "s", "Demo", late, "working", left=3 * 3600)
        self.assertEqual(self.one(given)["eta"], late + 3 * 3600)

    def test_no_internal_data(self):
        event = {"hook_event_name": "UserPromptSubmit", "session_id": "0123456789abcdef", "cwd": "d:\\git\\Demo", "prompt": "x"}
        text = json.dumps(payload([on_event(State(None, {}), event, NOW)], NOW))
        self.assertNotIn("git", text)
        self.assertNotIn("0123456789", text)


if __name__ == "__main__":
    unittest.main()
