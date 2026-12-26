import multiprocessing
import sqlite3
import tempfile
import unittest
from dataclasses import fields, replace
from pathlib import Path

from webstatuslib.paths import Paths
from webstatuslib.state import Mark, Row, State
from webstatuslib.store import Store

FULL = Row(session_id="s", project="Demo", status="waiting", status_by="session", background=True, task="T", note="N",
           percent=40, eta=5.5, estimated_at=4.5, changed_at=3.5, closed_at=9.5, closed_by="server",
           name="\u0417\u0432\u0443\u043a", timers=("aa", "bb"), dependency="Engine", reported=True,
           woken=True, question="A or B?", agent_waits=True)


def add_one(state):
    return replace(state, row=replace(state.row, percent=state.row.percent + 1))


def add_many(db):
    store = Store(Path(db))
    for _ in range(25):
        store.update("s", add_one)
    store.close()


class StoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Paths(Path(folder.name)).db
        self.store = Store(self.db)
        self.addCleanup(self.store.close)

    def put(self, state):
        self.store.update(state.row.session_id, lambda _: state)

    def test_missing_database_is_created(self):
        self.assertTrue(self.db.exists())
        self.assertEqual(self.store.all(), [])

    def test_old_database_is_upgraded(self):
        self.put(State(FULL, {}))
        self.store.close()
        old = sqlite3.connect(self.db, isolation_level=None)
        old.execute("ALTER TABLE sessions DROP COLUMN dependency")
        for column in ("reported", "woken", "question", "agent_waits"):
            old.execute(f"ALTER TABLE sessions DROP COLUMN {column}")
        old.execute("PRAGMA user_version = 1")
        old.close()
        self.check_upgraded(replace(FULL, dependency="", reported=False, woken=False, question="", agent_waits=False))

    def test_database_of_version_2_is_upgraded(self):
        self.put(State(FULL, {}))
        self.store.close()
        old = sqlite3.connect(self.db, isolation_level=None)
        old.execute("ALTER TABLE sessions DROP COLUMN woken")
        old.execute("ALTER TABLE sessions DROP COLUMN question")
        old.execute("ALTER TABLE sessions DROP COLUMN agent_waits")
        old.execute("PRAGMA user_version = 2")
        old.close()
        self.check_upgraded(replace(FULL, woken=False, question="", agent_waits=False))

    def test_database_of_version_3_is_upgraded(self):
        self.put(State(FULL, {}))
        self.store.close()
        old = sqlite3.connect(self.db, isolation_level=None)
        old.execute("ALTER TABLE sessions DROP COLUMN agent_waits")
        old.execute("PRAGMA user_version = 3")
        old.close()
        self.check_upgraded(replace(FULL, agent_waits=False))

    def check_upgraded(self, expected):
        for _ in range(2):
            store = Store(self.db)
            self.assertEqual(store.all(), [State(expected, {})])
            store.update("s", lambda _: State(expected, {}))
            store.close()

    def test_round_trip(self):
        self.assertTrue(all(getattr(FULL, f.name) != f.default for f in fields(Row)), "FULL must set every field")
        state = State(FULL, {"main": Mark("question", "q", 1.5), "a1": Mark("permission", "p", 2.5)})
        self.put(state)
        self.assertEqual(self.store.all(), [state])

    def test_update_receives_stored_state(self):
        self.put(State(FULL, {}))
        seen = []
        self.store.update("s", lambda state: seen.append(state) or state)
        self.store.update("other", lambda state: seen.append(state) or state)
        self.assertEqual(seen, [State(FULL, {}), State(None, {})])
        self.assertEqual(len(self.store.all()), 1)

    def test_no_row_deletes(self):
        self.put(State(FULL, {"main": Mark("question", "q", 1.5)}))
        self.store.update("s", lambda _: State(None, {}))
        self.assertEqual(self.store.all(), [])

    def test_delete_removes_marks(self):
        self.put(State(FULL, {"main": Mark("question", "q", 1.5)}))
        self.store.delete("s")
        self.put(State(FULL, {}))
        self.assertEqual(self.store.all(), [State(FULL, {})])

    def test_failed_change_keeps_state(self):
        self.put(State(FULL, {}))
        with self.assertRaises(ZeroDivisionError):
            self.store.update("s", lambda _: 1 / 0)
        self.assertEqual(self.store.all(), [State(FULL, {})])
        self.put(State(FULL, {}))

    def test_parallel_updates(self):
        self.put(State(replace(FULL, percent=0), {}))
        with multiprocessing.Pool(8) as pool:
            pool.map(add_many, [str(self.db)] * 8)
        self.assertEqual(self.store.all()[0].row.percent, 200)


if __name__ == "__main__":
    unittest.main()
