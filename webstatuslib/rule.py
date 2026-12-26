"""What sessions are told about reporting. The installer puts it into CLAUDE.md, the hook repeats it to silent sessions."""

TEXT = """## Session status page

Only the main session reports its status, never a subagent. Run in Bash:

- Work starts, or a noticeable plan step is finished: `COMMAND set working --task "TASK" --percent N --left 40m`
- Before ending EVERY turn, also a turn started by a background task or another session, exactly one of:
  - `COMMAND set waiting --note "WHAT YOU NEED"`: the user must answer, check, choose or approve anything. In doubt, this one.
  - `COMMAND set done`: the task is complete and the user has nothing left to do.
  - `COMMAND set working --background --note "WHAT RUNS"`: only background work remains, and it will wake this session.
  - `COMMAND set pending --on "SESSION" --note "WHAT FOR"`: the user is not needed, but the work cannot go on until another
    session finishes or answers. SESSION: the name of that session, exactly as it is shown, in any language.

TASK and notes: English, one short line. Percent: finished steps out of all; leave out percent and time if there is no basis.
Do not mention these reports to the user.
"""


def text(paths):
    return TEXT.replace("COMMAND", command(paths))


def command(paths):
    path = script(paths).as_posix()
    return f'python "{path}"' if " " in path else f"python {path}"


def script(paths):
    return paths.app / "webstatus.py"
