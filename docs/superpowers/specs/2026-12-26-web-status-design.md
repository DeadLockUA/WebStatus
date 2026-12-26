# WebStatus: design

Date: 2026-12-26. Status: approved by the user.

Decisions are marked **[user]** when the user made them and **[proposed]** when they are the author's call and open to
correction.

## Intent

The user runs many Claude Code sessions at once: several VS Code windows, several projects, several Claude accounts, one
Windows PC. They want to open one web page on a phone and see the state of every session, above all which ones are
stopped and need them.

Success: a glance at the phone answers "does anything wait for me, and when will the rest be ready?"

## Goals

- One page with all sessions of this PC, whatever the project, window or Claude account. **[user]**
- Per session: project, session name, task, status, dependency, progress, forecast. **[user]**
- Red sessions are impossible to miss: they come first and are counted at the top. **[proposed]**

## Non-goals

- Access from outside the home network. It can be added later without changing the page. **[proposed]**
- Codex, other computers, other Windows users.
- Controlling or answering sessions from the page. It is read-only.
- Replacing the existing Windows toast notifications.
- A history or statistics of finished work.

## Anti-goals

- A session that waits for the user but is shown green or blue.
- A session slowed down or broken by WebStatus. If WebStatus fails, the session must not notice.
- Regular token spending on status reports beyond a few short calls per task.

## Constraints

- Everything in the repository is in English and contains no Cyrillic. **[user]** Session names may be in Russian, so they
  live only in the data file, outside the repository. Tests that need such text use `\u` escapes.
- Windows 11, Python 3.12, standard library only. No packages to install.
- Claude Code 2.1.358 in the VS Code extension is the main client.
- All Claude accounts use the one folder `~/.claude`. **[user]** An account with its own `CLAUDE_CONFIG_DIR` would not be
  seen; the installer warns if that variable is set.

## Approaches

1. **Short command plus hooks. Picked by the user.** The session reports with a command, as a global rule tells it to.
   Hooks cover the moments when a session cannot or forgets to report. Cost: a few visible calls per task.
2. Status line in the chat text, read by the server from the session log. No extra calls, but service lines clutter the
   chat and the log format is internal to Claude Code.
3. A separate cheap model that reads the logs and judges the status. No work for the sessions, but it spends limits all
   the time, guesses the forecast, and most easily confuses "waiting" with "done".

## Statuses

| Status | Color | Meaning |
|---|---|---|
| `working` | green | Work goes on. Nothing is needed from the user. **[user]** |
| `pending` | yellow | The session waits for another session. Nothing is needed from the user. **[user]** |
| `waiting` | red | Work is stopped and needs the user's attention. **[user]** |
| `done` | blue | The task is complete and no further action is needed. **[user]** |
| closed | grey | The window was closed before the task was done. **[user]** |

Rules:

- Any doubt means `waiting`. If the user is asked to check, choose or approve anything, the status is not `done`.
- A session that has a question for the user but works on is `working`, and its row blinks (see `--ask`). `waiting` is only for
  stopped work. **[user]**
- A session that waits for its own background agents or commands is `working`, but it has to say so (see `--background`).
- `pending` names the session it waits for. The name is shown only while the row is pending. In the
  row of the awaited session, the session name is bold and red. **[user]**
- Every status is also written as a word, so color is never the only signal.

## When a row is written

A row is written when the status changes and when a noticeable step of the plan is finished **[user]**, never on a timer.

### Reports by the session

```
webstatus set working --task "Engine sound" --percent 40 --left 40m
webstatus set working --background --percent 60 --left 1h30m --note "Two reviewers are running"
webstatus set working --background --percent 60 --left 35m --note "Test run" --ask "Run all tests afterwards?"
webstatus set pending --on "Main project" --note "Its test run"
webstatus set waiting --task "Engine sound" --note "Pick firing order: A or B?"
webstatus set done
```

- `webstatus` stands for the full installed command; the installer writes the exact form into the global rule.
- The session is identified by the environment variable `CLAUDE_CODE_SESSION_ID`.
- `--left` is the remaining time. The command turns it into a clock time using the PC clock, because a model does not
  reliably know the current time.
- `--background` means: this turn ends now, and background work will wake the session.
- `--ask` gives a question for the user that does not stop the work; it goes only with `working`. The question stays when the next
  `working` omits it, so that a progress report cannot hide it. It ends with a user prompt, with `--ask ""`, or with any other
  status.
- Omitted options keep their previous value, except `--note`, which is cleared by each report. A new task, or work after
  `done`, starts without a forecast.
- `--percent` also records the moment of the estimate; `--left` does so when there is no percentage.
- The percentage is based on finished steps. Percentage and remaining time belong in every
  `working` report, also as a rough estimate, and are left out only if they would be a pure guess. **[user]** If the row has
  none, the command says so in one more line of its output.
- Task and note are written in English and are one short line each. Longer text is cut at 120 characters.

### Global rule

The installer adds a marked block of a few lines to `~/.claude/CLAUDE.md`. It says: only the main session reports, never a
subagent; report `working` with a task and a forecast when work starts, again when a plan step is finished, and `waiting`,
`done`, `working --background` or `pending` before ending every turn, also a turn started by a background task or another
session; doubt means `waiting`.

### Hooks

A row has two parts: the **reported status**, and **marks**. A mark says that one agent of the session (the main one or a
subagent) is blocked on the user right now. Any mark makes the row red, whatever the reported status is.

Many prompts do not come from the user: `UserPromptSubmit` also fires when a background task reports, a timer fires, or
another session writes. In 15 recent logs on this PC such prompts were about 80% of all. Below, a **wake-up** is a prompt
recognized by its text as one of these. Every other prompt counts as a **user prompt**.

| Event | Effect |
|---|---|
| `SessionStart` | An existing row of this session is no longer closed. Creates no row. |
| User prompt | Creates the row if needed, sets `working`, removes the marks of the main agent, the question and the `--background` flag. After `done`, clears task, note and forecast. Otherwise keeps task and forecast. |
| Wake-up | Replaces the `--background` flag by "woken", which lasts until the next report or user prompt. Turns `pending` into `working`, so the session has to report again. Changes nothing else: an open question stays red, a finished task stays blue until the session reports. |
| `PermissionRequest` | Sets a mark for its agent: "needs permission: TOOL". |
| `PreToolUse` for `AskUserQuestion` and `ExitPlanMode` | Sets a mark for its agent: "question for you". |
| `PostToolBatch` | Removes the marks of its own agent only. If a question mark of the main agent was removed, the user has answered, so the reported status becomes `working`. In the main agent, also turns a `waiting` set by a hook back to `working`, because the session is evidently running. A `pending`, `waiting` or `done` reported by the session stays. |
| `SubagentStop` | Removes the marks of that subagent. |
| `Stop` | Removes the marks of the main agent, and those of subagents if `background_tasks` lists only shells and monitors. Keeps a reported `pending`, `waiting` or `done`. Keeps `working` only if `--background` was reported and `background_tasks` or `session_crons` is not empty, or if the session was woken from such a state and `background_tasks` still lists an agent or the last task notification said that an agent "is waiting on its own background work". Otherwise sets `waiting` with "status not reported", in addition to an open question or an earlier note, but first asks the session once (see below). |
| `StopFailure` | Sets `waiting` with the error type, for example "stopped: rate_limit". If Claude Code resumes by itself, the next tool activity makes the row green. |
| `Interrupt` | Removes the marks of the main agent; a background agent may still be blocked. Sets `waiting` with the note "interrupted". |
| `SessionEnd` | Reason `clear`: deletes the row, because the user dropped that conversation on purpose. Any other reason: records the closing time. |

- `PermissionRequest`, a question, `Stop` and `StopFailure` create a missing row: the session was open before the installation.
- Every event except `SessionEnd` proves that the session is open, so the row is no longer closed.
- The registered hook command always ends with code 0, even if the program is missing, because Claude Code treats code 2 as
  "block".
- Running background work alone never keeps a row green: a forgotten dev server would hide an unanswered question. After a
  wake-up, agents that still run do, because the session had said that it waits for them; shells and timers do not.
- A `set` call removes the marks of the main agent.
- Only interactive and background sessions get rows. Headless runs (`claude -p`, Agent SDK scripts) do not. If the kind of
  session is unknown, it is shown.
- Known limits: after a permission is granted, the row stays red until that tool finishes. A new kind of wake-up that is
  not recognized counts as a user prompt until the next `Stop`.
- A session that has never reported its status gets the rule as a reminder with each user prompt, until its first report.
  Sessions opened before the installation do not know the rule otherwise. **[user]**
- A session that ends its turn without a report is sent back once: `Stop` answers with `"decision": "block"` and asks for the
  report. Until then the row does not change. If `stop_hook_active` is set, the hook does not ask, so there is no loop, and
  a session that is still silent turns red. Each such request costs one short extra step of the model. **[user]**
- Hooks print nothing else, always exit with code 0, never block a tool, and have a short timeout. Errors go to a
  small log file with a size limit.
- Prompt text and tool input are never stored. A timer's prompt looks like a user prompt, so `Stop` stores a short hash of
  each prompt in `session_crons`, and a prompt with the same hash is a wake-up (see [probe results](../../probe-results.md)).

## Closed windows

- Claude Code keeps one JSON file per running session in `~/.claude/sessions/`, with process id, session id, folder and
  name. The server treats a session as closed when `SessionEnd` was recorded, or when no live process has had this session
  for 30 seconds. The second case covers crashes and reboots. The server checks this every 5 seconds, also while nobody has
  the page open.
- Closed and `done`: the row disappears at once. **[user]**
- Closed and not `done`: the row stays grey, with its last status, for 7 days after closing. **[user]** Then it is deleted.
- If the session is opened again, the row returns to its last reported status.
- The format of these files is undocumented. A file can be empty while it is being rewritten (observed), so an unreadable
  file means "unknown", never "closed". If the whole folder is unusable, only `SessionEnd` counts.

## Data

- One SQLite file for all sessions: `~/.claude/web-status/status.db`. SQLite lets many sessions write at the same time.
- One row per session: session id, project, reported status and who set it, `--background` flag, task, note, percent,
  expected finish, time of the estimate, time of the last status change, closing time, the session it waits
  for, whether it has ever reported, whether it was woken from background work, its question,
  whether an agent waits for its own background work.
- Marks are stored separately, one per blocked agent of a session.
- Project is the name of the folder where the session was first seen. A git worktree appears under its own folder name.
- The session name comes from Claude Code's session file and is stored with the row, so that a closed session keeps it.
  If there is none, the first 8 characters of the session id are shown. It is shown as is, in any language.

## Page

This section describes the Table tab. The Board tab has [its own design](2026-12-26-board-tab-design.md).

On a phone each session is a card; on a wide screen the same data is a table with the columns Project, Session, Task,
Status, Dependency, Progress, Forecast.

```
Sessions                    2 waiting
-------------------------------------
WAITING  space-game            12 min
         Engine sound
         Pick firing order: A or B?
-------------------------------------
WORKING  WebStatus
         Session status table
         Writing the spec
         Progress: 40% (13.50)
         Forecast: ~14.30
-------------------------------------
DONE     recipes
         Tray icon fix
-------------------------------------
CLOSED   home-server        2 days ago, was working
         Progress: 60% (24 Dec 18.20)
```

- Order: waiting, pending, working, done, closed. The longest waiting or pending comes first; in the other groups, the latest
  change, but working sessions with a question first. `waiting` sessions and questions are counted at the top, separately.
- A working session with a question has a blinking red frame and shows the question under the task. The frame does not blink if
  the device asks for reduced motion.
- Progress shows the last reported percentage and the time of that report, for example "40% (13.50)". Forecast shows only the
  approximate finish of a working session. **[user]** A date is added when
  it is not today.
- When the expected time has passed, a working row says "expected 14.30, 25 min late".
- The page refreshes itself every 5 seconds. If the server does not answer, it says so and shows the age of the data.
- The page text is in English. It follows the phone's light or dark theme.

## Server

- A Python process on this PC, port 8787 (configurable), started at Windows logon without a console window and restarted
  if it fails.
- It offers the page and one read-only JSON address. Nothing can be changed through it.
- No password: anyone on the home Wi-Fi can open the page. **[proposed]** The firewall rule allows only the private network
  profile and the local subnet. Full folder paths are not sent to the page.
- All text is escaped before display. Requests with an unknown `Host` header are refused, so that a foreign website cannot
  read the data through the browser.

## Installation

One installer command, safe to repeat, and an uninstaller that reverses it. The installer:

1. copies the program to `~/.claude/web-status/app`, so that moving the repository breaks nothing;
2. backs up `~/.claude/settings.json`, then adds the hooks and a permission rule for the `webstatus` command, leaving all
   existing hooks as they are;
3. adds the marked block to `~/.claude/CLAUDE.md`;
4. registers the start at logon;
5. prints the address for the phone, and the firewall command, which needs administrator rights and is run by the user.

Hooks apply to open sessions at once; the reminder gives them the rule.

## Checks

- Automated tests: every status transition in the tables above, the closing rules, late forecasts, simultaneous writes,
  damaged session files, a missing or locked database, repeated install and uninstall on a copy of the settings.
- An automated test that fails when any file tracked by git contains Cyrillic.
- First of all, before the rest is built, a small probe in VS Code records which events really arrive, because the
  documentation does not settle these points:

  | Question | If not |
  |---|---|
  | Does a permission request fire `PermissionRequest`? | Use `Notification` of type `permission_prompt`, about 6 seconds later. |
  | Does a question dialog fire `PreToolUse` when it opens and `PostToolBatch` after the answer? | Use the global rule: report `waiting` before a dialog and `working` after it. |
  | Can wake-ups be told from user prompts by their text? | Stop and return to the user: the status rules need another basis. |
  | Does closing a tab end its process, and does an idle open tab keep it? | Stop and return to the user: closed windows cannot be detected as designed. |

- By hand after installation: each of these cases again, on the real page.
- On the phone: the page opens over Wi-Fi and is readable without zooming.

## Left to the builder

File layout, function names, exact wording of the global rule, colors and spacing, and how the start at logon is
registered.
