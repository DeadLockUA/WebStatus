# WebStatus

One web page that shows every Claude Code session on this PC, whatever its project, window or Claude account. Open it on your
phone and see which sessions wait for you.

![The page on a phone](docs/images/page.png)

| Status | Meaning |
|---|---|
| **Waiting** (red) | The work is stopped and needs you: a question, a permission, a review, an error. |
| **Pending** (yellow) | The session waits for another session, named under Dependency. Nothing is needed from you. |
| **Working** (green) | The work goes on. Nothing is needed from you, unless the row blinks: then it has a question for you. |
| **Done** (blue) | The task is complete. The row disappears when you close the session. |
| **Closed** (grey) | The session was closed before the task was done. The row stays for 7 days. |

Progress is the last reported percentage and the time of that report. Forecast is the approximate time when the work will be
finished.

## Requirements

Windows 11, Python 3.12 or newer in `PATH`, and Claude Code 2.1.335 or newer. No other packages are needed.

## Install

```
python install.py
```

Run it again to update. It:

- copies the program to `%USERPROFILE%\.claude\web-status\app`;
- adds hooks and one permission rule to `%USERPROFILE%\.claude\settings.json`;
- adds a short rule to `%USERPROFILE%\.claude\CLAUDE.md` that tells sessions to report their status;
- starts the server now and at every Windows logon.

The previous versions of both files are kept next to them as `*.webstatus-backup`. Everything applies to all your projects.

## Open it on the phone

1. The installer prints a firewall command. Run it once in PowerShell as administrator.
2. Connect the phone to the same home network as the PC. Windows must treat that network as private (Settings, Network &
   internet, network properties).
3. Open the address that the installer prints, for example `http://192.168.1.20:8787`, and add it to the home screen.
4. If the address changes from time to time, give the PC a fixed address in the settings of your router.

Windows may already have rules for Python, for example after a "Windows Defender Firewall has blocked" window. An Allow rule
there can make the page reachable on public networks too, and a Block rule overrides the rule above. You find them in "Windows
Defender Firewall with Advanced Security", Inbound Rules, under the names `python.exe` and `pythonw.exe`.

**There is no password.** Anyone on your home network can open the page and read project names, session names and tasks. The page
is read-only. Do not open the port to the internet.

## Everyday use

You do nothing special in the sessions: they report by themselves. Sessions that were open during the installation are
reminded of it with your next message.

1. Open the page and look at the top. The corner says how many sessions wait for you and how many have a question while they work. The next points describe
   the Table tab; the [Board](#board) is described below.
2. A red row says what is needed, for example "needs permission: Bash". Answer in that session on the PC. The page is only for
   reading.
3. A yellow row waits for another session. Dependency (on a phone: "Waits for") says which one, and the name of
   that session is bold and red in its own row. Look there if it takes too long: a yellow row stays yellow even if that
   session was closed.
4. A green row with progress `40% (13.18)` and forecast `~13.58` was 40% done at 13.18 and is expected to finish at about 13.58.
   The numbers change at the next plan step, not every minute.
5. A green row with a blinking red frame works, but has a question for you. The work does not stop, so answer when it suits you.
   The question is in the row. The blinking stops when you write in that session.
6. A blue row is finished. Close the session and the row disappears.
7. A grey row is unfinished work in a closed session. Open the session again to continue, or ignore the row: it disappears after
   7 days.

On a wide screen the same data is a table: Project, Session, Task, Status, Dependency, Progress, Forecast.

### Board

The page opens with the Board tab. It shows the same sessions as cards in four columns. Closed sessions are in Done, pale, with "closed, was working".

![The Board tab](docs/images/board.png)

- The color of a card is its project; the legend is at the top left. Each browser chooses and remembers its own colors.
- The percentage is at the top right of a card, the expected finish at the bottom right. It is red when that time has passed.
- An arrow points to the session that a pending one waits for. If that session is not on the board, the card names it.
- A blinking card in In progress has a question for you while it works.
- What a session needs from you is written only in the Table tab.
- On a phone the columns are in two rows: Waiting and Done at the top, In progress and Pending below.

## How it works

Sessions report with a short command:

```
webstatus.py set working --task "Checkout page" --percent 40 --left 40m
webstatus.py set working --background --percent 60 --left 1h30m --note "Two reviewers are running"
webstatus.py set working --background --percent 60 --left 35m --note "Test run" --ask "Run all tests afterwards?"
webstatus.py set pending --on "Main project" --note "Its test run"
webstatus.py set waiting --note "Pick a sound: A or B?"
webstatus.py set done
```

Claude Code hooks cover the rest: permission requests, question dialogs, interruptions, errors, and sessions that stop without a
report: such a session is asked once to report, and turns red if it still does not. Texts of prompts and tool calls are never stored. The data is in `%USERPROFILE%\.claude\web-status\status.db`.

More:

- [What was built and why](docs/project-overview.md)
- [Design](docs/superpowers/specs/2026-12-26-web-status-design.md)
- [Hook behavior](docs/probe-results.md)

## When something looks wrong

- **"status not reported"**: the session stopped without saying why, although a hook asked it once to report. (If it was woken while its background agents still run or
  wait for their own background work, it stays green.) Open it and look. A session that has never reported gets
  a reminder with your next message.
- **No progress or forecast:** the session has not given an estimate. The command asks it for one after each such report.
- **The page does not open:** check that the PC is awake, then the firewall command and the network type. On the PC itself,
  `http://localhost:8787` must work.
- **A session is missing:** it appears after your first message in it. Runs without a window (`claude -p`) are not shown.
- Errors are written to `%USERPROFILE%\.claude\web-status\webstatus.log`.

## Uninstall

```
python install.py --uninstall
```

Add `--delete-data` to delete the recorded data too. The command prints how to remove the firewall rule.

## Tests

```
python -m unittest discover -s tests
```
