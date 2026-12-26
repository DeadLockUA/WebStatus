"""Turns a Claude Code hook call into a status change. Must never disturb the session: prints nothing, always returns 0."""
import json
import time

from webstatuslib.state import QUESTION_TOOLS, on_event
from webstatuslib.store import Store

LOG_LIMIT = 100_000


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
        try:
            store.update(event["session_id"], lambda state: on_event(state, event, now))
        finally:
            store.close()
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
