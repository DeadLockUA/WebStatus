"""What the page shows: which sessions are closed, in which order, with which fields."""
from dataclasses import replace

from webstatuslib.state import State, one_line

CLOSED_AFTER = 30  # seconds without a live process
LONGEST_GAP = 15  # after a longer pause between two looks, absences are counted anew
KEEP_CLOSED = 7 * 24 * 3600
ORDER = ("waiting", "pending", "working", "done", "closed")


class Reconciler:
    """Brings the stored rows in line with the sessions that are really open."""

    def __init__(self, store):
        self._store = store
        self._missing = {}  # session id -> when it was first missed
        self._last_run = None

    def run(self, snapshot, now):
        if self._last_run is None or not 0 <= now - self._last_run <= LONGEST_GAP:
            self._missing.clear()
        self._last_run = now
        for state in self._store.all():
            session_id = state.row.session_id
            name = snapshot.names.get(session_id)
            missed = None
            if name is not None or not snapshot.complete or state.row.closed_at is not None:
                self._missing.pop(session_id, None)
            else:
                missed = self._missing.setdefault(session_id, now)

            def settle(current):
                return _settle(current, name, missed, now)

            if settle(state) != state:
                self._store.update(session_id, settle)
            if missed is not None and now - missed >= CLOSED_AFTER:
                self._missing.pop(session_id)  # closed; if it is opened again, it gets a new 30 seconds


def _settle(state, name, missed, now):
    row = state.row
    if row is None:
        return state
    if name:
        row = replace(row, name=name)
    if name is not None and row.closed_by == "server":
        row = replace(row, closed_at=None, closed_by="")
    if missed is not None and now - missed >= CLOSED_AFTER and row.closed_at is None:
        row = replace(row, closed_at=missed, closed_by="server")
    if row.closed_at is not None and (row.status == "done" or now - row.closed_at >= KEEP_CLOSED):
        return State(None, {})
    return replace(state, row=row)


def payload(states, now):
    sessions = sorted((_session(state) for state in states), key=_position)
    awaited = {_key(s["dependency"]) for s in sessions if s["dependency"]}
    for session in sessions:
        session["awaited"] = _key(session["name"]) in awaited
        session["awaits"] = [other["id"] for other in sessions if session["dependency"] and other is not session
                             and _key(other["name"]) == _key(session["dependency"])]
    return {"now": now, "waiting": sum(s["status"] == "waiting" for s in sessions),
            "questions": sum(bool(s["question"]) for s in sessions), "sessions": sessions}


def _key(name):
    return one_line(name).casefold()  # a stored dependency is one line too


def _session(state):
    row = state.row
    status, note, since = row.status, row.note, row.changed_at
    if row.closed_at is not None:
        status, since = "closed", row.closed_at
    elif state.marks:
        oldest = min(state.marks.values(), key=lambda mark: mark.created)
        since = since if status == "waiting" else oldest.created
        status, note = "waiting", oldest.text
    return {
        "id": row.session_id[:8], "project": row.project, "name": row.name or row.session_id[:8], "task": row.task,
        "note": note, "status": status, "last_status": row.status, "percent": row.percent, "eta": row.eta,
        "estimated_at": row.estimated_at, "since": since,
        "dependency": row.dependency if status == "pending" else "",
        "question": row.question if status == "working" else "",
    }


def _position(session):
    since = session["since"]
    return ORDER.index(session["status"]), not session["question"], since if session["status"] in ("waiting", "pending") else -since
