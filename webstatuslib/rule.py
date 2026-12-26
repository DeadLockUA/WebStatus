"""What sessions are told about reporting. The installer puts it into CLAUDE.md, the hook repeats it to silent sessions."""

TEXT = """## Session status page

Only the main session reports its status, never a subagent. Run in Bash:

- Work starts, or a noticeable plan step is finished: `COMMAND set working --task "TASK" --percent N --left 40m`
- Before ending EVERY turn, also a turn started by a background task or another session, exactly one of:
  - `COMMAND set waiting --note "WHAT YOU NEED"`: the user must answer, check, choose or approve anything, and
    no work goes on until then. In doubt, this one.
  - `COMMAND set done`: the task is complete and the user has nothing left to do.
  - `COMMAND set working --background --percent N --left 40m --note "WHAT RUNS"`: only background work remains, and it will wake this session.
    If the user also has to answer something meanwhile, add `--ask "QUESTION"`: the session stays in progress and blinks. The question
    stays until the user writes; `--ask ""` withdraws it. When that work ends and the answer is still needed, report `waiting`.
  - `COMMAND set pending --on "SESSION" --percent N --note "WHAT FOR"`: the user is not needed, but the work cannot go on until another
    session finishes or answers. SESSION: the name of that session, exactly as it is shown, in any language.

TASK, notes and questions: English, one short line. Give percent and time left in EVERY `working` report, also a rough
estimate; leave them out only if it would be a pure guess. Percent: finished steps out of all. Time left: until the whole task is
finished, with the waiting for tests and other runs; it goes into `--left`, not into the note.
Do not mention these reports to the user.
"""


REQUEST = """This turn ended without a status report. Report now with exactly one of these, by what is true at this moment:

- `COMMAND set waiting --note "WHAT YOU NEED"`: the work is stopped until the user answers, checks or chooses. In doubt, this one.
- `COMMAND set done`: the task is complete and the user has nothing left to do.
- `COMMAND set working --background --percent N --left 40m --note "WHAT RUNS"`: background work goes on and will wake this session.
  Add `--ask "QUESTION"` if the user also has a question to answer.
- `COMMAND set pending --on "SESSION" --note "WHAT FOR"`: the work waits for another session.

Then end the turn. Do not repeat your answer and do not mention this report to the user.
"""


def text(paths):
    return TEXT.replace("COMMAND", command(paths))


def request(paths, known):
    """What a session is told that stops without a report. `known`: it has reported before, so it knows the whole rule."""
    return REQUEST.replace("COMMAND", command(paths)) + ("" if known else "\n" + text(paths))


def command(paths):
    path = script(paths).as_posix()
    return f'python "{path}"' if " " in path else f"python {path}"


def script(paths):
    return paths.app / "webstatus.py"
