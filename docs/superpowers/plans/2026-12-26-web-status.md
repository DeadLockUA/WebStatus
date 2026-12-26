# WebStatus Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One phone-friendly page that shows the live status of every Claude Code session on this PC.

**Architecture:** Sessions report through a short command, and Claude Code hooks cover what sessions cannot report. Both feed
one pure state machine whose result is stored in SQLite. A small web server joins those rows with Claude Code's own session
files and serves one read-only page.

**Tech Stack:** Python 3.12 standard library (`sqlite3`, `http.server`, `ctypes`, `winreg`, `unittest`), plain HTML/CSS/JS.

**Spec:** [2026-12-26-web-status-design.md](../specs/2026-12-26-web-status-design.md)

## Global Constraints

- Everything in the repository is in English and contains no Cyrillic; tests that need such text use `\u` escapes.
- Python 3.12, standard library only, tests included. Run tests with `python -m unittest discover -s tests`.
- Hooks print nothing, always exit with code 0, never block a tool or a turn. Hook timeout: 5 seconds.
- Prompt text and tool input are never stored or logged.
- Tests never touch the real `~/.claude`: every path comes from `paths.Paths(home)`, and tests pass a temporary folder.
- Port 8787 by default. Data in `~/.claude/web-status/`, program in `~/.claude/web-status/app`.
- No AI credits in commits, code or documents. Work on the branch `feature/web-status`; push only when the user asks.

## Review Focus

1. A forecast that crosses midnight: the page shows the date, and "late" is computed from the full time. (Task 4)
2. A phone whose clock differs from the PC: all durations use the server's `now`, never the phone's clock. (Task 5)
3. `settings.json` that is invalid JSON or has a BOM: the installer handles the BOM, and refuses invalid JSON without changing
   any file. (Task 6)
4. A mistyped report, such as `--percent 150` or `--left soon`: a one-line error, exit code 2, the row unchanged. (Task 3)
5. Port 8787 already in use: one clear log line and a slow retry, no fast restart loop. (Task 5)

## File Structure

| File | Responsibility |
|---|---|
| `webstatus.py` | Entry point: `set`, `hook`, `serve` |
| `webstatuslib/paths.py` | All locations, derived from one home folder |
| `webstatuslib/state.py` | `Row`, `Mark`, `State` and the pure transitions |
| `webstatuslib/store.py` | SQLite reading and writing |
| `webstatuslib/report.py` | The `set` command |
| `webstatuslib/hook.py` | Hook JSON to a transition |
| `webstatuslib/registry.py` | Claude Code's session files, live processes |
| `webstatuslib/view.py` | Closing rules, sorting, the JSON for the page |
| `webstatuslib/server.py`, `webstatuslib/page.html` | Web server and page |
| `install.py` | Install and uninstall |
| `probe/probe.py` | Task 1 only: records which events arrive |

---

### Task 1: Probe the real VS Code behavior (gate)

Nothing else starts until the result is written down. The user does the clicks; never automate their mouse or keyboard.

**Files:**
- Create: `probe/probe.py`, `.gitignore`, `.gitattributes` (`* text=auto eol=lf`), `tests/test_repository.py`,
  `docs/probe-results.md`
- Local, ignored by git: `.claude/settings.local.json`

**Interfaces:**
- Produces: `docs/probe-results.md` with four facts later tasks use: the wake-up prefixes, the `CLAUDE_CODE_ENTRYPOINT` value of
  headless runs, whether `PermissionRequest` fires, and whether `PreToolUse`/`PostToolBatch` surround a question dialog.

- [ ] **Step 1:** Write `tests/test_repository.py::test_no_cyrillic`: for each file from `git ls-files -co --exclude-standard`,
  decode as UTF-8 (skip undecodable files) and assert that `re.search("[\u0400-\u052f]", text)` is `None`. Write the range with
  `\u` escapes. Prove it fails on a temporary untracked file with such a character, then passes without it.
- [ ] **Step 2:** Write `probe/probe.py`. It appends one JSON line per hook call to `%TEMP%/webstatus-probe.jsonl`: time,
  `hook_event_name`, first 8 characters of `session_id`, `agent_id`, `tool_name`, `notification_type`, `reason`, `source`,
  the types and ids in `background_tasks`, the environment value `CLAUDE_CODE_ENTRYPOINT`, and `prompt_class`. The prompt text is
  not stored: `prompt_class` is the first 40 characters only if the prompt starts with `<`, `[` or `Another Claude session`,
  otherwise `"plain"`.
- [ ] **Step 3:** Register it in this repository's `.claude/settings.local.json` for `SessionStart`, `UserPromptSubmit`,
  `PreToolUse`, `PermissionRequest`, `PostToolBatch`, `Notification`, `SubagentStop`, `Stop`, `StopFailure`, `Interrupt` and
  `SessionEnd`. Only sessions of this project are affected.
- [ ] **Step 4:** Ask the user to open a new Claude tab in this project and do, in order: get a permission prompt and allow it; get
  a question dialog and answer it; let the session start a background agent and wait for its report; press Esc during an
  answer; run `/clear`; close the tab. Give them the exact messages to paste.
- [ ] **Step 5:** Without the user: run one `claude -p "say ok"` in this folder, and send the probe session a message from another
  session, if the user allows it.
- [ ] **Step 6:** Write `docs/probe-results.md`: one row per question of the spec's probe table, with the observed events. Compare
  subagent ids in `background_tasks` with `agent_id`. For the idle tab, record how long live idle sessions have existed
  (`startedAt` in `~/.claude/sessions/*.json`).
- [ ] **Step 7:** Decide by the spec's table. On "stop and return to the user", stop. On another "no", use the listed fallback and
  change the affected tests in Tasks 2 and 3 first.
- [ ] **Step 8:** Remove the probe from `.claude/settings.local.json`. Commit: `test: record how Claude Code hooks behave in VS Code`.

### Task 2: State machine and storage

**Files:**
- Create: `webstatuslib/__init__.py`, `webstatuslib/paths.py`, `webstatuslib/state.py`, `webstatuslib/store.py`
- Test: `tests/test_state.py`, `tests/test_store.py`

**Interfaces:**
- Produces, in `paths.py`: `Paths(home: Path)` with `claude`, `data`, `db`, `log`, `app`, `sessions`, `settings`, `claude_md`.
- Produces, in `state.py`:

```python
@dataclass(frozen=True)
class Row:
    session_id: str
    project: str
    status: str = "working"        # working | waiting | done
    status_by: str = "hook"        # hook | session
    background: bool = False
    task: str = ""
    note: str = ""
    percent: int | None = None
    eta: float | None = None       # Unix time
    estimated_at: float | None = None
    changed_at: float = 0.0        # last change of `status`
    closed_at: float | None = None
    closed_by: str = ""            # "" | hook | server
    name: str = ""

@dataclass(frozen=True)
class Mark:
    kind: str                      # permission | question
    text: str
    created: float

@dataclass(frozen=True)
class State:
    row: Row | None
    marks: dict[str, Mark]         # agent id -> mark; the main agent is MAIN = "main"

def report(state: State, session_id: str, project: str, now: float, status: str, *, background: bool = False,
           task: str | None = None, note: str | None = None, percent: int | None = None,
           left: float | None = None) -> State      # left in seconds
def on_event(state: State, event: dict, now: float) -> State   # event = hook input; row None = no row
def is_wake_up(prompt: str) -> bool                 # prefixes from docs/probe-results.md
```

- Produces, in `store.py`: `Store(db: Path)` with `update(session_id: str, change: Callable[[State], State]) -> None`,
  `all() -> list[State]`, `delete(session_id: str) -> None`, `close() -> None`.

- [ ] **Step 1: Write the failing tests** in `tests/test_state.py`, one per line. "Row" means a stored row; the status is the
  reported one.

| Test | Given, then event | Assert |
|---|---|---|
| `test_session_start_creates_no_row` | no row, `SessionStart` | `row is None` |
| `test_session_start_reopens` | closed row, `SessionStart` | `closed_at is None`, status unchanged |
| `test_first_prompt_creates_row` | no row, user prompt, `cwd` `d:\\git\\Demo` | `working`, project `Demo` |
| `test_prompt_after_done_clears` | `done` with task, note, forecast; user prompt | `working`; task, note, forecast empty |
| `test_prompt_after_waiting_keeps_task` | `waiting` with task, note, forecast; user prompt | `working`; task and forecast kept, note empty |
| `test_wake_up_keeps_question` | `waiting` by session, note `A or B?`; wake-up | status and note unchanged |
| `test_wake_up_keeps_done` | `done`; wake-up | `done`, task kept |
| `test_wake_up_removes_background` | `working`, background; wake-up | `working`, `background is False` |
| `test_permission_mark` | `PermissionRequest`, tool `Bash` | `marks["main"].text == "needs permission: Bash"`, status unchanged |
| `test_question_mark` | `PreToolUse` or `PermissionRequest`, tool `AskUserQuestion` | kind `question`, text `question for you` |
| `test_other_pre_tool_use_ignored` | `PreToolUse`, tool `Bash` | state unchanged |
| `test_batch_clears_own_mark_only` | marks of `main` and `a1`; `PostToolBatch` without `agent_id` | only `a1` left |
| `test_answered_question_resumes` | `waiting` by session, main question mark; `PostToolBatch` | `working`, no marks |
| `test_permission_does_not_undo_report` | `waiting` by session, main permission mark; `PostToolBatch` | `waiting`, no marks |
| `test_activity_undoes_hook_waiting` | `waiting` by hook; main `PostToolBatch` | `working`, note empty |
| `test_subagent_activity_does_not_undo` | `waiting` by hook; `PostToolBatch` with `agent_id` | `waiting` |
| `test_subagent_stop` | mark of `a1`; `SubagentStop` of `a1` | no marks |
| `test_stop_keeps_reported` | `done`, then `waiting`, by session; `Stop` | unchanged |
| `test_stop_without_report` | `working`; `Stop` | `waiting` by hook, note `status not reported` |
| `test_stop_keeps_earlier_note` | `working`, note `Building`; `Stop` | note `Building (status not reported)` |
| `test_stop_dev_server_is_not_enough` | `working`, no flag, one shell in `background_tasks`; `Stop` | `waiting` |
| `test_stop_with_background` | flag set, one task or one cron; `Stop` | `working` |
| `test_stop_background_flag_but_no_work` | flag set, both lists empty or missing; `Stop` | `waiting` |
| `test_stop_and_subagent_marks` | mark of `a1`; `Stop` with, then without, a `subagent` task | kept, then removed |
| `test_stop_failure` | `StopFailure`, error `rate_limit` | `waiting` by hook, note `stopped: rate_limit` |
| `test_interrupt` | marks, `working`; `Interrupt` | `waiting` by hook, note `interrupted`, no marks |
| `test_clear_deletes` | `SessionEnd`, reason `clear` | `row is None`, no marks |
| `test_session_end_closes` | `SessionEnd`, reason `other` | `closed_at == now`, `closed_by == "hook"` |
| `test_events_without_row` | no row; each event except a prompt | `row is None`, no exception |
| `test_report_keeps_omitted` | row with task and forecast; `report(waiting, note="Pick")` | task and forecast kept, note `Pick` |
| `test_report_clears_note` | row with note; `report(working)` | note empty |
| `test_report_estimate` | `report(working, percent=40, left=2400)` | `eta == now + 2400`, `estimated_at == now` |
| `test_report_clears_main_mark` | marks of `main` and `a1`; `report(working)` | only `a1` left |
| `test_report_cuts_text` | task of 300 characters with a line break | one line, at most 120 characters |
| `test_changed_at` | `report(working)` twice | `changed_at` stays at the first time |

  In `tests/test_store.py`: `test_round_trip` (a row with all fields and two marks); `test_name_any_language` (name
  `"\u0417\u0432\u0443\u043a"`); `test_parallel_updates` (8 processes, 25 updates each on one row, each adding 1 to `percent`:
  the result is 200); `test_delete_removes_marks`; `test_missing_database_is_created`.
- [ ] **Step 2:** Run them. Expected: failures because the modules do not exist.
- [ ] **Step 3:** Implement `state.py`. Pure functions: no clock, files or environment.
- [ ] **Step 4:** Implement `store.py`: WAL mode, `busy_timeout` 2000 ms, `PRAGMA user_version = 1`. `update` reads and writes inside
  one `BEGIN IMMEDIATE` transaction and deletes the row when the new state has none.
- [ ] **Step 5:** Run all tests. Expected: `OK`.
- [ ] **Step 6:** Commit: `feat: add session state machine and storage`.

### Task 3: The `set` command and the hook

**Files:**
- Create: `webstatus.py`, `webstatuslib/report.py`, `webstatuslib/hook.py`
- Test: `tests/test_report.py`, `tests/test_hook.py`

**Interfaces:**
- Consumes: `state.report`, `state.on_event`, `store.Store`, `paths.Paths`.
- Produces: `report.main(argv: list[str], env: Mapping[str, str], paths: Paths, cwd: Path, now: float) -> int`;
  `hook.main(raw: bytes, env: Mapping[str, str], paths: Paths, now: float) -> int`;
  `hook.is_headless(env: Mapping[str, str]) -> bool`, using the entry point values from `docs/probe-results.md`;
  `report.parse_left(text: str) -> float`.
- `webstatus.py` uses `WEBSTATUS_HOME` as the home folder if set (for tests), otherwise `Path.home()`.

- [ ] **Step 1: Write the failing tests.**

```python
# tests/test_report.py
parse_left("40m") == 2400; parse_left("2h") == 7200; parse_left("1h30m") == 5400
# each of these raises ValueError: "soon", "", "-5m", "40"
# test_bad_input: ["set","working","--percent","150"], ["set","working","--left","soon"], ["set","paused"]
#   -> exit code 2, exactly one line on stderr, stored row unchanged
# test_no_session_id: env without CLAUDE_CODE_SESSION_ID -> exit code 2, one line on stderr, no database file
# test_background_only_with_working: ["set","done","--background"] -> exit code 2
# test_headless: headless env -> exit code 0, no row
# test_locked_database: another connection holds BEGIN IMMEDIATE -> exit code 0, stderr contains "not saved"
# test_success_prints_one_line: stdout == "working\n"

# tests/test_hook.py
# test_never_fails: b"", b"not json", b"[]", b'{"hook_event_name":"Unknown"}', locked database -> 0, nothing printed
# test_headless_ignored: UserPromptSubmit with headless env -> no row
# test_unknown_kind_is_shown: UserPromptSubmit with empty env -> one row
# test_prompt_not_stored: prompt "SECRET-123" -> these bytes are in no file under paths.data
# test_error_is_logged: broken database file -> 0, log has the error type and event name; a log over 100 KB is cut
# test_end_to_end: run webstatus.py as a process: prompt, set waiting, Stop -> row waiting with its note
```

- [ ] **Step 2:** Run them. Expected: failures because the modules do not exist.
- [ ] **Step 3:** Implement `report.py`, `hook.py` and `webstatus.py`. The hook reads stdin as UTF-8 bytes. It returns without
  opening the database for `PreToolUse` of tools other than `AskUserQuestion` and `ExitPlanMode`.
- [ ] **Step 4:** Run all tests. Expected: `OK`.
- [ ] **Step 5:** Measure 20 runs of `python webstatus.py hook` with a `PostToolBatch` input. Record the median in the commit
  message. If it is over 200 ms, reduce imports before going on.
- [ ] **Step 6:** Commit: `feat: add status command and hook`.

### Task 4: Session files, closing rules and page data

**Files:**
- Create: `webstatuslib/registry.py`, `webstatuslib/view.py`
- Test: `tests/test_registry.py`, `tests/test_view.py`

**Interfaces:**
- Produces, in `registry.py`: `Snapshot(names: dict[str, str], complete: bool)`, where `names` maps the ids of live sessions to
  names; `read(folder: Path, started: Callable[[int], int | None] = process_started) -> Snapshot`;
  `process_started(pid: int) -> int | None`, the Windows creation time as FILETIME, `None` if there is no such process.
- Produces, in `view.py`: `Reconciler(store: Store)` with `run(snapshot: Snapshot, now: float) -> None`;
  `payload(states: list[State], now: float) -> dict`.

`payload` returns `{"now": float, "waiting": int, "sessions": [...]}`. Each session has `id` (8 characters), `project`, `name`,
`task`, `note`, `status` (`waiting`, `working`, `done`, `closed`), `last_status`, `percent`, `eta`, `estimated_at`, `since`.
With marks, `status` is `waiting`, `note` is the text of the oldest mark, and `since` is its time, unless the row was already
`waiting`. For a closed row `since` is the closing time.

- [ ] **Step 1: Write the failing tests.**

| Test | Assert |
|---|---|
| `test_own_process` | `process_started(os.getpid())` is a number; that of an unused pid is `None` |
| `test_live_session` | file with a live pid and matching `procStart`: name returned, `complete` |
| `test_reused_pid` | live pid, other `procStart`: session not live |
| `test_empty_file_live_pid` | `complete is False` |
| `test_empty_file_dead_pid` | ignored, `complete is True` |
| `test_missing_folder` | `complete is False` |
| `test_closes_after_30_seconds` | missing at 0 and 29: open; at 30: `closed_at` is the time first missed, `closed_by == "server"` |
| `test_incomplete_never_closes` | incomplete snapshots for 10 minutes: open |
| `test_reappearing_heals` | closed by server, seen live again: open |
| `test_live_does_not_undo_session_end` | closed by hook, still seen live: stays closed |
| `test_closed_done_is_deleted` | row deleted at once |
| `test_closed_unfinished_kept_7_days` | present at 7 days minus 1 s, deleted at 7 days |
| `test_closed_ignores_marks` | closed row with a mark: status `closed`, not counted in `waiting` |
| `test_name_is_stored` | name from the snapshot is kept after closing |
| `test_name_fallback` | no name: first 8 characters of the id |
| `test_order` | waiting (longest first), working, done, closed (latest change first) |
| `test_mark_is_waiting` | working row with a mark: `waiting`, counted, mark text as note |
| `test_eta_after_midnight` | reported at 23:30 with `left` 3 h: `eta` is the full Unix time on the next day |
| `test_no_internal_data` | the JSON contains no folder path and no full session id |

- [ ] **Step 2:** Run them. Expected: failures because the modules do not exist.
- [ ] **Step 3:** Implement `registry.py`. The pid is the file name (`18692.json`); `.key` files are never opened. Use
  `OpenProcess` with `PROCESS_QUERY_LIMITED_INFORMATION`, `GetExitCodeProcess` and `GetProcessTimes`.
- [ ] **Step 4:** Implement `view.py`. `Reconciler` keeps the time first missed in memory.
- [ ] **Step 5:** Run all tests, then `registry.read` on the real sessions folder and compare the count with the open tabs.
- [ ] **Step 6:** Commit: `feat: detect closed sessions and build page data`.

### Task 5: Server and page

**Files:**
- Create: `webstatuslib/server.py`, `webstatuslib/page.html`
- Modify: `webstatus.py` (`serve [--port N]`)
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: `registry.read`, `view.Reconciler`, `view.payload`, `store.Store`.
- Produces: `make_server(paths: Paths, port: int, host: str = "0.0.0.0") -> ThreadingHTTPServer`;
  `host_allowed(header: str | None, computer: str) -> bool`; `supervise(run: Callable[[], None], sleep: Callable[[float], None],
  log: Callable[[str], None]) -> None`.

- [ ] **Step 1: Write the failing tests.** `GET /` returns 200 and HTML; `GET /api/sessions` returns the payload with
  `Cache-Control: no-store`; other paths return 404; `POST` returns 501 or 405. `host_allowed` accepts IP addresses, `localhost`,
  the computer name and that name plus `.local`, with or without a port; it refuses `evil.example`, an empty and a missing
  header, and the server then answers 403. A missing database gives an empty list; a locked one gives 503. HTML responses carry
  `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'` and
  `X-Content-Type-Options: nosniff`. `supervise` waits 5, 10, 20, 40, then 60 seconds between failures and starts again at 5
  after a run of 10 minutes; for a port in use it logs `port 8787 is already in use`.
- [ ] **Step 2:** Run them. Expected: failures because the module does not exist.
- [ ] **Step 3:** Implement `server.py`. `serve` is a supervisor: its `run` starts `webstatus.py serve --child` as a separate
  process without a window and waits for it, so that a killed server comes back. The child ends when the supervisor ends. On Windows set `allow_reuse_address = False`, otherwise two servers can share the port. One
  lock around reconcile and read. No request log.
- [ ] **Step 4:** Build `page.html` as one file, following the sketch in the spec: cards below 700 px, above it a table with the
  columns Project, Session, Task, Status, Forecast. Fetch every 5 seconds. Insert text only with `textContent`. Compute
  durations from the payload's `now`. Texts: `N waiting` or `Nothing waits for you`; `~14:30 | 40% done at 13:50`;
  `expected 14:30, 25 min late`; `was: working, 60% at 18:20`; `No connection. Data from 14:02.`; `No sessions yet`. Add the date
  to a time that is not today. Show the waiting count in the tab title too. Status is always written as a word. Support light
  and dark themes with a text contrast of at least 4.5:1, long words that wrap, and no sideways scrolling at 360 px.
- [ ] **Step 5:** Run all tests. Then serve sample data from a temporary `WEBSTATUS_HOME` with one session of each status, a late
  one, an HTML tag as a name and a 120-character task. Check in a browser at 360 px and 1200 px, light and dark. Stop the server
  and check the no-connection text. Show the user screenshots.
- [ ] **Step 6:** Commit: `feat: add web page and server`.

### Task 6: Installer

**Files:**
- Create: `install.py`
- Test: `tests/test_install.py`

**Interfaces:**
- Produces: `install(paths: Paths, source: Path, python: Path, autostart: Autostart) -> list[str]` (lines to print);
  `uninstall(paths: Paths, autostart: Autostart, delete_data: bool = False) -> list[str]`; `Autostart` with `enable(command: str)`
  and `disable()`, for the registry value `WebStatus` in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. Tests use a fake.

The rule block, with COMMAND replaced by `python C:/Users/NAME/.claude/web-status/app/webstatus.py`:

```markdown
<!-- webstatus:begin -->
## Session status page

Only the main session reports its status, never a subagent. Run in Bash:

- Work starts, or a noticeable plan step is finished: `COMMAND set working --task "TASK" --percent N --left 40m`
- Before ending EVERY turn, also a turn started by a background task, exactly one of:
  - `COMMAND set waiting --note "WHAT YOU NEED"`: the user must answer, check, choose or approve anything. In doubt, this one.
  - `COMMAND set done`: the task is complete and the user has nothing left to do.
  - `COMMAND set working --background --note "WHAT RUNS"`: only background work remains, and it will wake this session.

TASK and notes: English, one short line. Percent: finished steps out of all; leave out percent and time if there is no basis.
Do not mention these reports to the user.
<!-- webstatus:end -->
```

- [ ] **Step 1: Write the failing tests.** All use a temporary home.
  - `test_keeps_existing_settings`: settings with other hooks and permissions keep every entry, in the same order.
  - `test_twice_is_same`: a second install leaves `settings.json` and `CLAUDE.md` byte-identical.
  - `test_uninstall_restores`: after install and uninstall, both files equal the originals (settings compared as JSON).
  - `test_changes_by_others_survive`: a hook added between install and uninstall is still there.
  - `test_backup`: `settings.json.webstatus-backup` and `CLAUDE.md.webstatus-backup` hold the originals and are not overwritten by a
    second install.
  - `test_invalid_settings`: invalid JSON gives a clear error, and no file is changed or created.
  - `test_bom_and_non_ascii`: a BOM is accepted; `\u0417` in a value stays a readable character.
  - `test_line_endings`: a `CLAUDE.md` with CRLF keeps CRLF and its other text unchanged.
  - `test_hook_events`: exactly the events of the spec's hook table; `PreToolUse` has the matcher `AskUserQuestion|ExitPlanMode`;
    each entry is `{"type": "command", "command": "python", "args": [APP_PATH, "hook"], "timeout": 5}`.
  - `test_permission_rule`: `Bash(COMMAND set:*)` is added once.
  - `test_uninstall_keeps_data`: `status.db` stays unless `delete_data` is set.
  - `test_config_dir_warning`: a set `CLAUDE_CONFIG_DIR` gives a warning line.
- [ ] **Step 2:** Run them. Expected: failures because the module does not exist.
- [ ] **Step 3:** Implement `install.py`. Check everything before the first write; write through a temporary file and `os.replace`. The
  start at logon runs `pythonw.exe webstatus.py serve`. The program is copied to a new folder, then swapped in.
- [ ] **Step 4:** The installer prints `http://IP:8787` for the address of the default route, and this command for an administrator
  PowerShell, without running it:

```powershell
New-NetFirewallRule -DisplayName "WebStatus" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8787 -Profile Private -RemoteAddress LocalSubnet
```

- [ ] **Step 5:** Run all tests. Expected: `OK`. Commit: `feat: add installer`.

### Task 7: Live installation and README

**Files:**
- Create: `README.md`

- [ ] **Step 1:** Write `README.md`: what the page shows, the statuses, install, uninstall, phone setup (home Wi-Fi, firewall command,
  a fixed address in the router), who can see the page, and what to check when a row is wrong (the log file).
- [ ] **Step 2:** Show the user a diff of what will change in `~/.claude/settings.json` and `~/.claude/CLAUDE.md`, and ask before
  installing. These files affect all their projects.
- [ ] **Step 3:** Install and start the server. Ask the user to run the firewall command and to open the page on the phone.
- [ ] **Step 4:** With the user, in a new session, check on the phone: working, a permission request, a question dialog, a background
  agent, done, `/clear`, a closed tab with unfinished work. Expected: as in the spec's tables. Any difference becomes a failing
  test first, then a fix.
- [ ] **Step 5:** Restart check: end the server process and see it come back. After the next Windows logon, the page works again.
- [ ] **Step 6:** Delete `probe/`. Run all tests. Commit: `docs: add README`. Ask the user whether to merge and push.
