"""WebStatus entry point: set | hook | serve"""
import os
import sys
import time
from pathlib import Path

from webstatuslib.paths import Paths


def main(argv):
    paths = Paths(Path(os.environ.get("WEBSTATUS_HOME") or Path.home()))
    command, rest = (argv[0] if argv else ""), argv[1:]
    if command == "hook":
        from webstatuslib import hook
        sys.stdout.reconfigure(encoding="utf-8")  # the reminder contains a path
        return hook.main(sys.stdin.buffer.read(), os.environ, paths, time.time())
    if command == "set":
        from webstatuslib import report
        return report.main(rest, os.environ, paths, Path.cwd(), time.time())
    if command == "serve":
        import argparse

        from webstatuslib import server
        parser = argparse.ArgumentParser(prog="webstatus.py serve")
        parser.add_argument("--port", type=int, default=server.PORT)
        parser.add_argument("--child-of", type=int, help=argparse.SUPPRESS)
        args = parser.parse_args(rest)
        if args.child_of:
            return server.serve_child(paths, args.port, args.child_of)
        return server.serve(paths, args.port, Path(__file__).resolve())
    print("usage: webstatus.py set|hook|serve", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
