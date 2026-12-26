"""The status of one session and how it changes. Pure functions: no clock, files or environment.

The facts about Claude Code's events are recorded in docs/probe-results.md.
"""
import hashlib
from dataclasses import dataclass, replace
from pathlib import PureWindowsPath

MAIN = "main"  # agent id of the main agent
QUESTION_TOOLS = ("AskUserQuestion", "ExitPlanMode")
WAKE_UP_PREFIXES = ("<task-notification>", "<agent-message from=", "<cross-session-message from=",
                    "Another Claude session sent a message", "[Cross-session idle notice]", "[Cross-session delivery notice]")
AGENT_WAITS = "is waiting on its own background work</summary>"  # in a task notification: the agent has not finished yet
NOT_REPORTED = "status not reported"
TEXT_LIMIT = 120


@dataclass(frozen=True)
class Row:
    session_id: str
    project: str
    status: str = "working"  # working | pending | waiting | done
    status_by: str = "hook"  # hook | session
    background: bool = False  # the session said that background work will wake it
    task: str = ""
    note: str = ""
    percent: int | None = None
    eta: float | None = None
    estimated_at: float | None = None
    changed_at: float = 0.0  # last change of `status`
    closed_at: float | None = None
    closed_by: str = ""  # "" | hook | server
    name: str = ""
    timers: tuple[str, ...] = ()  # digests of the prompts that timers will send
    dependency: str = ""  # the session that a `pending` one waits for; empty in every other status
    reported: bool = False  # the session has reported its status at least once
    woken: bool = False  # it said that background work goes on, was woken since, and has not reported again
    question: str = ""  # for the user, while the work goes on; stays until the user writes or the session reports
    agent_waits: bool = False  # the last task notification said that an agent waits for its own background work


@dataclass(frozen=True)
class Mark:
    """One agent of the session is blocked on the user."""

    kind: str  # permission | question
    text: str
    created: float


@dataclass(frozen=True)
class State:
    row: Row | None
    marks: dict[str, Mark]  # agent id -> mark


def report(state, session_id, project, now, status, *, background=False, dependency="", task=None, note=None,
           percent=None, left=None, question=None):
    """The session reports its own status. `left` is in seconds. A question stays if the next `working` omits it."""
    row = state.row or Row(session_id=session_id, project=project, changed_at=now)
    other_task = task is not None and row.task and one_line(task) != row.task
    if other_task or (row.status == "done" and status != "done"):
        row = replace(row, percent=None, eta=None, estimated_at=None)  # it belonged to the previous task
    changes = {"background": background, "dependency": one_line(dependency), "note": one_line(note or ""),
               "closed_at": None, "closed_by": "", "reported": True, "woken": False}
    if question is not None or status != "working":
        changes["question"] = one_line(question or "")
    if task is not None:
        changes["task"] = one_line(task)
    if percent is not None:
        changes["percent"] = percent
    if left is not None:
        changes["eta"] = now + left
    if percent is not None or (left is not None and row.percent is None):
        changes["estimated_at"] = now
    return State(_set(replace(row, **changes), status, "session", now), _without(state.marks, MAIN))


def on_event(state, event, now):
    """A Claude Code hook event happened. A result without a row means that the session has no row."""
    name = event.get("hook_event_name")
    if name == "UserPromptSubmit":
        return _on_prompt(state, event, now)
    handler = _HANDLERS.get(name)
    if handler is None:
        return state
    if state.row is None:
        if name not in _NEEDS_USER or (name == "PreToolUse" and event.get("tool_name") not in QUESTION_TOOLS):
            return state
        state = State(_new_row(event, now), {})  # it was open before WebStatus was installed
    if name != "SessionEnd":
        state = replace(state, row=replace(state.row, closed_at=None, closed_by=""))  # it is evidently running
    return handler(state, event, now)


def is_wake_up(prompt):
    return prompt.lstrip().startswith(WAKE_UP_PREFIXES)


def is_unreported(state):
    """After a `Stop`: a hook made the row red, the session itself did not say why it stopped."""
    return state.row is not None and state.row.status == "waiting" and state.row.status_by == "hook"


def prompt_digest(prompt):
    # Claude Code shortens the prompts in session_crons to 1000 characters.
    return hashlib.sha256(prompt.strip()[:900].encode("utf-8", "replace")).hexdigest()[:16]


def _on_prompt(state, event, now):
    row, prompt = state.row, str(event.get("prompt") or "")
    if is_wake_up(prompt) or (row and prompt_digest(prompt) in row.timers):
        if row is None:
            return state
        row = replace(row, woken=row.woken or row.background, background=False, closed_at=None, closed_by="")
        if prompt.lstrip().startswith("<task-notification>"):
            row = replace(row, agent_waits=AGENT_WAITS in prompt)
        if row.status == "pending":  # it runs again, so it has to say anew what it waits for
            row = _set(row, "working", "hook", now)
        return replace(state, row=row)
    if row is None:
        row = _new_row(event, now)
    elif row.status == "done":
        row = replace(row, task="", percent=None, eta=None, estimated_at=None)
    row = replace(row, note="", question="", background=False, woken=False, closed_at=None, closed_by="")
    return State(_set(row, "working", "hook", now), _without(state.marks, MAIN))


def _new_row(event, now):
    cwd = str(event.get("cwd") or "")
    return Row(session_id=event["session_id"], project=PureWindowsPath(cwd).name or cwd, changed_at=now)


def _on_session_start(state, event, now):
    return state


def _on_pre_tool_use(state, event, now):
    return _on_permission_request(state, event, now) if event.get("tool_name") in QUESTION_TOOLS else state


def _on_permission_request(state, event, now):
    tool = event.get("tool_name")
    if tool in QUESTION_TOOLS:
        mark = Mark("question", "question for you", now)
    else:
        mark = Mark("permission", one_line(f"needs permission: {tool}"), now)
    return replace(state, marks={**state.marks, _agent(event): mark})


def _on_post_tool_batch(state, event, now):
    agent, row = _agent(event), state.row
    if agent == MAIN:
        mark = state.marks.get(MAIN)
        answered = mark is not None and mark.kind == "question"
        if answered or (row.status == "waiting" and row.status_by == "hook"):
            row = _set(replace(row, note=""), "working", "hook", now)
    return State(row, _without(state.marks, agent))


def _on_subagent_stop(state, event, now):
    return replace(state, marks=_without(state.marks, _agent(event)))


def _on_stop(state, event, now):
    tasks, crons = event.get("background_tasks") or [], event.get("session_crons") or []
    agents_run = any(task.get("type") not in ("shell", "monitor") for task in tasks)
    marks = _without(state.marks, MAIN) if agents_run else {}
    row = replace(state.row, timers=tuple(prompt_digest(str(cron.get("prompt") or "")) for cron in crons))
    goes_on = (row.background and (tasks or crons)) or (row.woken and (agents_run or row.agent_waits))
    if row.status == "working" and not goes_on:
        known = row.question or row.note
        note = f"{known} ({NOT_REPORTED})" if known else NOT_REPORTED
        row = _set(replace(row, note=note), "waiting", "hook", now)
    return State(row, marks)


def _on_stop_failure(state, event, now):
    note = one_line(f"stopped: {event.get('error') or 'unknown'}")
    return replace(state, row=_set(replace(state.row, note=note), "waiting", "hook", now))


def _on_interrupt(state, event, now):
    return State(_set(replace(state.row, note="interrupted"), "waiting", "hook", now),
                 _without(state.marks, MAIN))


def _on_session_end(state, event, now):
    if event.get("reason") == "clear":
        return State(None, {})
    return replace(state, row=replace(state.row, closed_at=now, closed_by="hook"))


_NEEDS_USER = ("PreToolUse", "PermissionRequest", "Stop", "StopFailure")
_HANDLERS = {
    "SessionStart": _on_session_start,
    "PreToolUse": _on_pre_tool_use,
    "PermissionRequest": _on_permission_request,
    "PostToolBatch": _on_post_tool_batch,
    "SubagentStop": _on_subagent_stop,
    "Stop": _on_stop,
    "StopFailure": _on_stop_failure,
    "Interrupt": _on_interrupt,
    "SessionEnd": _on_session_end,
}


def _agent(event):
    return event.get("agent_id") or MAIN


def _without(marks, agent):
    return {key: mark for key, mark in marks.items() if key != agent}


def _set(row, status, by, now):
    return replace(row, status=status, status_by=by, changed_at=row.changed_at if row.status == status else now,
                   dependency=row.dependency if status == "pending" else "")


def one_line(text):
    text = " ".join(str(text).split())
    return text if len(text) <= TEXT_LIMIT else text[: TEXT_LIMIT - 3] + "..."
