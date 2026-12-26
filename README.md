# WebStatus

One web page that shows every Claude Code session on this PC, whatever its project, window or Claude account. Open it on your
phone and see which sessions wait for you.

![The page on a phone](docs/images/page.png)

| Status | Meaning |
|---|---|
| **Waiting** (red) | The work is stopped and needs you: a question, a permission, a review, an error. |
| **Working** (green) | The work goes on. Nothing is needed from you. |
| **Done** (blue) | The task is complete. The row disappears when you close the session. |
| **Closed** (grey) | The session was closed before the task was done. The row stays for 7 days. |

The forecast shows the expected finish, how much was done, and when that estimate was made.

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

## How it works

Sessions report with a short command:

```
webstatus.py set working --task "Checkout page" --percent 40 --left 40m
webstatus.py set working --background --note "Two reviewers are running"
webstatus.py set waiting --note "Pick a sound: A or B?"
webstatus.py set done
```

Claude Code hooks cover the rest: permission requests, question dialogs, interruptions, errors, and sessions that stop without a
report. Texts of prompts and tool calls are never stored. The data is in `%USERPROFILE%\.claude\web-status\status.db`.

Details: [design](docs/superpowers/specs/2026-12-26-web-status-design.md), [hook behavior](docs/probe-results.md).

## When something looks wrong

- **"status not reported"**: the session stopped without saying why. Open it and look.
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
