# WebStatus: what it is and what was built

This is the summary of the project. For installation and daily use, see the [README](../README.md).

## The problem

Several Claude Code sessions run at the same time, in different windows, projects and Claude accounts. A session that has a
question or needs a permission stops, and nobody notices until its window is opened. WebStatus puts all sessions on one page that
can be read from a phone. The sessions that need you are at the top, in red.
Sessions that only wait for another session are yellow.

## What was built

| Part | Files | What it does |
|---|---|---|
| Status command | `webstatus.py`, `webstatuslib/report.py` | A session reports its task, status, progress, remaining time, and the session it waits for. |
| Hooks | `webstatuslib/hook.py`, `webstatuslib/state.py` | Claude Code calls them on events such as a permission request, a question, an interruption or the end of a turn. They correct the status when a session cannot report or forgets to. A session that has never reported is reminded of the rule. |
| Rule | `webstatuslib/rule.py` | The text that tells sessions how to report, for both `CLAUDE.md` and the reminder. |
| Storage | `webstatuslib/store.py`, `webstatuslib/paths.py` | One SQLite file that many sessions can write to at once. |
| Closed sessions | `webstatuslib/registry.py`, `webstatuslib/view.py` | Compares the rows with the sessions that are really running, also after a crash or a reboot. |
| Page and server | `webstatuslib/server.py`, `webstatuslib/page.html` | A read-only page on port 8787, with a table and a [board](superpowers/specs/2026-12-26-board-tab-design.md). A supervisor process restarts the server if it fails. |
| Installer | `install.py` | Installs, updates and uninstalls. It changes only its own entries in the Claude Code settings and keeps backups. |
| Tests | `tests/` | Cover all parts above, and check that no tracked file contains Cyrillic. |

```
session --- status command ---+
                              +--> status.db --> server --> page on the phone
Claude Code --- hooks --------+                    ^
running sessions (~/.claude/sessions) -------------+
```

## Main decisions

- **Reports plus hooks.** Only the session knows its task and forecast. Only the hooks notice a permission dialog. Reading the chat
  logs with another model was rejected: it costs tokens all the time and has to guess.
- **In doubt, red.** A session that stops without a report is asked once for it. If it stays silent, it is shown as waiting. One exception: it had reported background work, a
  message or a finished agent woke it, and other agents still run. Then it stays green, because it only waits for them.
- **A question does not always stop the work.** A session that works on and has a question stays green and blinks. It is counted
  at the top separately.
- **Red only for you.** A session that waits for another session is `pending`: yellow, not counted at the top, with the name of
  the other session under Dependency. In the row of that other session, its name is bold and red, so you see what holds the
  rest up. Waiting for its own tests or agents is still `working`.
- **Progress and forecast are separate.** Progress is the last reported percentage with its time. Forecast is the approximate
  finish, shown only while the session works. The rule asks for both in every `working` report, and the command reminds a
  session that has given none.
- **Remind, not guess.** Sessions opened before the installation do not know the rule. A hook repeats it with each of your
  messages until the first report.
- **WebStatus must never disturb a session.** Every hook ends successfully, even if the program is damaged or missing.
- **Written on change only.** A row changes with the status and at plan steps, not on a timer. The page itself refreshes every 5
  seconds.
- **No password, home network only.** The page can change nothing. Prompts and tool inputs are never stored.
- **No packages.** Python standard library and plain HTML, CSS and JavaScript.

## How it was made

1. The requirements became an approved [design](superpowers/specs/2026-12-26-web-status-design.md).
2. A probe recorded which hook events VS Code really sends. The results are in [hook behavior](probe-results.md).
3. The work followed a [plan of seven tasks](superpowers/plans/2026-12-26-web-status.md), with the tests written first.
4. An independent review of the whole code found five important problems. All were fixed, each with a test.
5. It was installed on the target PC and tried from a phone.
6. First use on the same day showed sessions in red that only waited for another session. This led to the `pending` status, the
   Dependency column, the reminder and the separate Progress column.

Not yet tried in practice: the automatic start after a Windows logon.

## Known limits

- If a session is woken while its agents run, asks something in plain text and does not report it, it stays green until the agents
  finish.
- A session opened before an update does not know a new option such as `--ask` until it is told or a new one is started.
- After you grant a permission, the row stays red until that tool finishes.
- A yellow row stays yellow if the session it waits for was closed or is stopped itself.
- The awaited session is found by its name. If it is renamed, its name is not highlighted until the waiting session reports
  again.
- A percentage and a finish time are the session's own estimates. Sessions without a basis for one show none.
- Claude accounts that use their own `CLAUDE_CONFIG_DIR` folder are not seen.
- Closed sessions are found through files whose format Claude Code does not document. If a Claude Code update changes the
  process start time in them, all sessions would look closed.
- A damaged database shows as "No connection" on the page.
- If port 8787 is used by another program, the page does not open. The log says so.
