"""Turns a Claude Code hook call into a status change. Must never disturb the session: always returns 0.

It prints two things. A session that has never reported its status gets a reminder: Claude Code adds what a UserPromptSubmit
hook prints to the context of the session. A session that ends its turn without a report is sent back once to report.
"""
import json
import time

from webstatuslib import rule
from webstatuslib.state import QUESTION_TOOLS, is_unreported, is_wake_up, on_event
from webstatuslib.store import Store

LOG_LIMIT = 100_000
REMINDER = "This session has not reported its status yet. Follow this rule from now on, in this turn too.\n\n"


def main(raw, env, paths, now):
    name = "unread input"
    try:
        if is_headless(env):
            return 0
        event = json.loads(raw.decode("utf-8"))
        name = str(event["hook_event_name"])
        if name == "PreToolUse" and event.get("tool_name") not in QUESTION_TOOLS:
            return 0
        store = Store(paths.db)
        silent = False

        def change(state):
            nonlocal silent
            after = on_event(state, event, now)
            silent = name == "Stop" and not event.get("stop_hook_active") and is_unreported(after)
            return state if silent else after  # it goes on, so it does not turn red yet

        try:
            after = store.update(event["session_id"], change)
        finally:
            store.close()
        if silent:
            known = after.row is not None and after.row.reported
            print(json.dumps({"decision": "block", "reason": rule.request(paths, known)}))
        if name == "UserPromptSubmit" and not is_wake_up(str(event.get("prompt") or "")) and not after.row.reported:
            print(REMINDER + rule.text(paths))
    except Exception as error:
        # The error text could quote the input, so only its type is logged.
        log(paths, f"{type(error).__name__} in {name[:40]}")
    return 0


def is_headless(env):
    """Runs without a window, such as `claude -p`, are not shown."""
    return env.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk-")


def log(paths, message):
    try:
        paths.data.mkdir(parents=True, exist_ok=True)
        if paths.log.exists() and paths.log.stat().st_size > LOG_LIMIT:
            paths.log.write_bytes(paths.log.read_bytes()[-LOG_LIMIT // 2:])
        with open(paths.log, "a", encoding="utf-8") as file:
            file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass
