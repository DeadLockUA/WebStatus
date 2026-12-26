"""All sessions in one SQLite file. Many processes may write at the same time."""
import json
import sqlite3
from dataclasses import astuple, fields

from webstatuslib.state import Mark, Row, State

COLUMNS = [field.name for field in fields(Row)]
SCHEMA = f"""
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS sessions ({", ".join(COLUMNS)}, PRIMARY KEY (session_id));
CREATE TABLE IF NOT EXISTS marks (session_id, agent_id, kind, text, created, PRIMARY KEY (session_id, agent_id));
PRAGMA user_version = 4;
COMMIT;
"""

UPGRADES = {  # version of an older file -> the columns that the next version added
    1: ("dependency DEFAULT ''", "reported DEFAULT 0"),
    2: ("woken DEFAULT 0", "question DEFAULT ''"),
    3: ("agent_waits DEFAULT 0",),
}


class Store:
    lock_timeout = 4  # seconds; less than the hook timeout

    def __init__(self, db):
        db.parent.mkdir(parents=True, exist_ok=True)
        # The server uses one store from several threads and does its own locking.
        self._db = sqlite3.connect(db, timeout=self.lock_timeout, isolation_level=None, check_same_thread=False)
        try:
            # No wait for the disk on every write: a long queue of writers would lose a status.
            self._db.execute("PRAGMA synchronous = NORMAL")
            if self._db.execute("PRAGMA user_version").fetchone()[0] == 0:
                self._db.execute("PRAGMA journal_mode = WAL")
                self._db.executescript(SCHEMA)
            self._upgrade()
        except BaseException:
            self._db.close()
            raise

    def _upgrade(self):
        if self._db.execute("PRAGMA user_version").fetchone()[0] not in UPGRADES:
            return
        self._db.execute("BEGIN IMMEDIATE")
        try:
            version = self._db.execute("PRAGMA user_version").fetchone()[0]  # another process may have been faster
            while version in UPGRADES:
                for column in UPGRADES[version]:
                    self._db.execute(f"ALTER TABLE sessions ADD COLUMN {column}")
                version += 1
                self._db.execute(f"PRAGMA user_version = {version}")
            self._db.execute("COMMIT")
        except BaseException:
            self._db.execute("ROLLBACK")
            raise

    def close(self):
        self._db.close()

    def all(self):
        self._db.execute("BEGIN")
        try:
            return [self._load(key) for (key,) in self._db.execute("SELECT session_id FROM sessions").fetchall()]
        finally:
            self._db.execute("COMMIT")

    def update(self, session_id, change):
        """Replace the state of one session with change(state), as one step. Returns the new state."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            before = self._load(session_id)
            after = change(before)
            if after != before:
                self._save(session_id, after)
            self._db.execute("COMMIT")
            return after
        except BaseException:
            self._db.execute("ROLLBACK")
            raise

    def delete(self, session_id):
        self.update(session_id, lambda _: State(None, {}))

    def _load(self, session_id):
        found = self._db.execute(f"SELECT {', '.join(COLUMNS)} FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if found is None:
            return State(None, {})
        values = dict(zip(COLUMNS, found))
        values["background"] = bool(values["background"])
        values["reported"] = bool(values["reported"])
        values["woken"] = bool(values["woken"])
        values["agent_waits"] = bool(values["agent_waits"])
        values["timers"] = tuple(json.loads(values["timers"]))
        marks = self._db.execute("SELECT agent_id, kind, text, created FROM marks WHERE session_id = ?", (session_id,))
        return State(Row(**values), {agent: Mark(*rest) for agent, *rest in marks})

    def _save(self, session_id, state):
        self._db.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        self._db.execute("DELETE FROM marks WHERE session_id = ?", (session_id,))
        if state.row is None:
            return
        values = [json.dumps(value) if isinstance(value, tuple) else value for value in astuple(state.row)]
        self._db.execute(f"INSERT INTO sessions ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(values))})", values)
        self._db.executemany(
            "INSERT INTO marks VALUES (?, ?, ?, ?, ?)",
            [(session_id, agent, mark.kind, mark.text, mark.created) for agent, mark in state.marks.items()],
        )
