"""The `set` command: a session reports its own status."""
import argparse
import re
import sqlite3
import sys

from webstatuslib import state
from webstatuslib.hook import is_headless
from webstatuslib.store import Store

MAX_LEFT = 365 * 24 * 3600
HINT = "add a rough estimate for the whole task, waiting for tests included, unless it would be a pure guess"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def main(argv, env, paths, cwd, now):
    parser = _Parser(prog="webstatus set", add_help=False)
    parser.add_argument("status", choices=("working", "pending", "waiting", "done"))
    parser.add_argument("--task")
    parser.add_argument("--note")
    parser.add_argument("--percent", type=int)
    parser.add_argument("--left")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--on", default="")
    parser.add_argument("--ask")
    try:
        args = parser.parse_args(argv)
        if args.percent is not None and not 0 <= args.percent <= 100:
            raise ValueError("--percent must be from 0 to 100")
        if args.background and args.status != "working":
            raise ValueError("--background only goes with working")
        if args.ask is not None and args.status != "working":
            raise ValueError("--ask only goes with working; a question that stops the work is waiting")
        if (args.status == "pending") != bool(args.on.strip()):
            raise ValueError("pending needs --on with the name of the other session; no other status takes it")
        left = None if args.left is None else parse_left(args.left)
        session_id = env.get("CLAUDE_CODE_SESSION_ID")
        if not session_id:
            raise ValueError("CLAUDE_CODE_SESSION_ID is not set; run this inside a Claude Code session")
    except ValueError as error:
        print("webstatus:", " ".join(str(error).split()), file=sys.stderr)
        return 2
    if is_headless(env):
        return 0
    try:
        store = Store(paths.db)
        try:
            after = store.update(session_id, lambda before: state.report(
                before, session_id, cwd.name, now, args.status, background=args.background,
                dependency=args.on, task=args.task, note=args.note, percent=args.percent, left=left,
                question=args.ask))
        finally:
            store.close()
    except (sqlite3.Error, OSError) as error:
        # A broken status page must not stop the work of the session.
        print(f"webstatus: not saved ({type(error).__name__})", file=sys.stderr)
        return 0
    print(args.status)
    missing = [option for option, value in (("--percent", after.row.percent), ("--left", after.row.eta)) if value is None]
    if args.status == "working" and missing:
        print(f"No {' and '.join(missing)} yet: {HINT}")
    return 0


def parse_left(text):
    """'1h30m' -> seconds"""
    found = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?", text.strip())
    if not found or not any(found.groups()):
        raise ValueError("--left must look like 40m, 2h or 1h30m")
    seconds = int(found[1] or 0) * 3600 + int(found[2] or 0) * 60
    if seconds > MAX_LEFT:
        raise ValueError("--left is too long")
    return float(seconds)
