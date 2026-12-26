"""Temporary: records which hook events arrive. Never records prompt text or tool input."""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path


def digest(prompt):
    return hashlib.sha256(prompt.strip()[:900].encode("utf-8")).hexdigest()[:16]


def main():
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    line = {"time": round(time.time(), 2), "event": event.get("hook_event_name"), "session": str(event.get("session_id"))[:8]}
    for key in ("agent_id", "tool_name", "notification_type", "reason", "source", "error"):
        if event.get(key) is not None:
            line[key] = event[key]
    if "background_tasks" in event:
        line["tasks"] = [[t.get("type"), t.get("id"), t.get("status")] for t in event["background_tasks"]]
        line["crons"] = [digest(c.get("prompt", "")) for c in event.get("session_crons") or []]
    if "prompt" in event:
        prompt = event["prompt"].lstrip()
        wrapped = prompt.startswith(("<", "[", "Another Claude session"))
        line["digest"] = digest(event["prompt"])
        line["prompt_class"] = prompt[:40] if wrapped else "plain"
    line["entrypoint"] = os.environ.get("CLAUDE_CODE_ENTRYPOINT")
    with open(Path(tempfile.gettempdir()) / "webstatus-probe.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps(line) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
