"""Installs or removes WebStatus for the current Windows user.

python install.py               install or update, then start the server
python install.py --uninstall   remove everything except the recorded data
python install.py --uninstall --delete-data
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import winreg
from pathlib import Path

from webstatuslib.paths import Paths
from webstatuslib.server import PORT, stop_server

EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PermissionRequest", "PostToolBatch", "SubagentStop", "Stop",
          "StopFailure", "Interrupt", "SessionEnd")
MATCHERS = {"PreToolUse": "AskUserQuestion|ExitPlanMode"}
BEGIN, END = "<!-- webstatus:begin -->", "<!-- webstatus:end -->"
RULE = BEGIN + """
## Session status page

Only the main session reports its status, never a subagent. Run in Bash:

- Work starts, or a noticeable plan step is finished: `COMMAND set working --task "TASK" --percent N --left 40m`
- Before ending EVERY turn, also a turn started by a background task, exactly one of:
  - `COMMAND set waiting --note "WHAT YOU NEED"`: the user must answer, check, choose or approve anything. In doubt, this one.
  - `COMMAND set done`: the task is complete and the user has nothing left to do.
  - `COMMAND set working --background --note "WHAT RUNS"`: only background work remains, and it will wake this session.

TASK and notes: English, one short line. Percent: finished steps out of all; leave out percent and time if there is no basis.
Do not mention these reports to the user.
""" + END
FIREWALL = ('New-NetFirewallRule -DisplayName "WebStatus" -Direction Inbound -Action Allow -Protocol TCP '
            f"-LocalPort {PORT} -Profile Private -RemoteAddress LocalSubnet")
BLOCK = re.compile(r"(?:\r?\n)?" + re.escape(BEGIN) + ".*?" + re.escape(END) + r"(?:\r?\n)?", re.DOTALL)


class InstallError(Exception):
    pass


class Autostart:
    KEY, NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "WebStatus"

    def enable(self, command):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.KEY) as key:
            winreg.SetValueEx(key, self.NAME, 0, winreg.REG_SZ, command)

    def disable(self):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.KEY) as key:
            try:
                winreg.DeleteValue(key, self.NAME)
            except FileNotFoundError:
                pass


def install(paths, source, python, autostart):
    settings, rules = _read_settings(paths), _read(paths.claude_md)
    new_settings = _add_to_settings(_remove_from_settings(settings, paths), paths)
    new_rules = _add_rule(rules, RULE.replace("COMMAND", _command(paths)))

    _copy_program(source, paths.app)
    if new_settings != settings:
        if _remove_from_settings(settings, paths) == settings:
            _back_up(paths.settings)
        _write_settings(paths, new_settings)
    if new_rules != rules:
        if BEGIN not in rules:
            _back_up(paths.claude_md)
        _write(paths.claude_md, new_rules)
    autostart.enable(server_command(paths, python))

    lines = [
        "WebStatus is installed. Sessions that are already open may need a restart to follow the new rule.",
        f"Page: http://{_own_address()}:{PORT}",
        "To let the phone in, run this once in PowerShell as administrator:",
        "  " + FIREWALL,
    ]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        lines.append("Warning: CLAUDE_CONFIG_DIR is set. Sessions that use that folder are not shown.")
    return lines


def uninstall(paths, autostart, delete_data=False):
    settings, rules = _read_settings(paths), _read(paths.claude_md)
    new_settings, new_rules = _remove_from_settings(settings, paths), BLOCK.sub("", rules)
    if new_settings != settings:
        _write_settings(paths, new_settings)
    if new_rules != rules:
        if new_rules.strip():
            _write(paths.claude_md, new_rules)
        else:
            paths.claude_md.unlink()
    autostart.disable()
    shutil.rmtree(paths.data if delete_data else paths.app, ignore_errors=True)
    lines = ["WebStatus is removed. If you added the firewall rule, remove it as administrator:",
             '  Remove-NetFirewallRule -DisplayName "WebStatus"']
    if not delete_data and paths.data.exists():
        lines.append(f"The recorded data is still in {paths.data}")
    return lines


def server_command(paths, python):
    return f'"{Path(python).with_name("pythonw.exe")}" "{_script(paths)}" serve'


def _script(paths):
    return paths.app / "webstatus.py"


def _command(paths):
    script = _script(paths).as_posix()
    return f'python "{script}"' if " " in script else f"python {script}"


def _permission(paths):
    return f"Bash({_command(paths)} set:*)"


def _read(path):
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError as error:
        raise InstallError(f"{path} is not UTF-8 text. Nothing was changed.") from error


def _read_settings(paths):
    text = _read(paths.settings).removeprefix("\ufeff")
    try:
        settings = json.loads(text) if text.strip() else {}
    except ValueError as error:
        raise InstallError(f"{paths.settings} is not valid JSON: {error}. Nothing was changed.") from error
    if not _expected_shape(settings):
        raise InstallError(f"{paths.settings} has an unexpected structure. Nothing was changed.")
    return settings


def _expected_shape(settings):
    if not isinstance(settings, dict):
        return False
    hooks, permissions = settings.get("hooks", {}), settings.get("permissions", {})
    if not isinstance(hooks, dict) or not isinstance(permissions, dict):
        return False
    groups = [group for groups in hooks.values() for group in (groups if isinstance(groups, list) else [None])]
    return isinstance(permissions.get("allow", []), list) and all(
        isinstance(group, dict) and isinstance(group.get("hooks"), list) for group in groups)


def _add_to_settings(settings, paths):
    hook = {"type": "command", "command": "python", "args": [_script(paths).as_posix(), "hook"], "timeout": 5}
    hooks = dict(settings.get("hooks", {}))
    for event in EVENTS:
        matcher = {"matcher": MATCHERS[event]} if event in MATCHERS else {}
        hooks[event] = [*hooks.get(event, []), {**matcher, "hooks": [hook]}]
    permissions = dict(settings.get("permissions", {}))
    permissions["allow"] = [*permissions.get("allow", []), _permission(paths)]
    return {**settings, "hooks": hooks, "permissions": permissions}


def _remove_from_settings(settings, paths):
    script = _script(paths).as_posix()
    result, hooks, permissions = dict(settings), {}, dict(settings.get("permissions", {}))
    for event, groups in settings.get("hooks", {}).items():
        kept = []
        for group in groups:
            others = [hook for hook in group["hooks"] if script not in (hook.get("args") or [])]
            if others or not group["hooks"]:
                kept.append(group if len(others) == len(group["hooks"]) else {**group, "hooks": others})
        if kept or not groups:
            hooks[event] = kept
    if _permission(paths) in permissions.get("allow", []):
        permissions["allow"] = [rule for rule in permissions["allow"] if rule != _permission(paths)]
        if not permissions["allow"]:
            del permissions["allow"]
    for key, value in (("hooks", hooks), ("permissions", permissions)):
        if value or not settings.get(key, True):
            result[key] = value
        else:
            result.pop(key, None)
    return result


def _add_rule(text, rule):
    newline = "\r\n" if "\r\n" in text else "\n"
    rule = rule.replace("\n", newline)
    if BEGIN in text and END in text:
        start, end = text.index(BEGIN), text.index(END) + len(END)
        return text[:start] + rule + text[end:]
    if text and not text.endswith("\n"):
        text += newline
    return text + (newline if text else "") + rule + newline


def _copy_program(source, app):
    new, old = app.with_name("app.new"), app.with_name("app.old")
    for folder in (new, old):
        shutil.rmtree(folder, ignore_errors=True)
    new.mkdir(parents=True)
    shutil.copy2(source / "webstatus.py", new)
    shutil.copytree(source / "webstatuslib", new / "webstatuslib", ignore=shutil.ignore_patterns("__pycache__"))
    if app.exists():
        app.rename(old)
    new.rename(app)
    shutil.rmtree(old, ignore_errors=True)


def _back_up(path):
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".webstatus-backup"))


def _write_settings(paths, settings):
    _write(paths.settings, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")


def _write(path, text):
    path = path.resolve()  # keep a link a link
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".webstatus-new")
    temporary.write_bytes(text.encode("utf-8"))
    os.replace(temporary, path)


def _own_address():
    """The address of the default route. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
        except OSError:
            return "THIS-PC"


def main():
    parser = argparse.ArgumentParser(description="Install or remove WebStatus.")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--delete-data", action="store_true", help="with --uninstall: also delete the recorded data")
    args = parser.parse_args()
    paths, python = Paths(Path.home()), Path(sys.executable)
    try:
        if args.uninstall:
            stop_server(paths)
            lines = uninstall(paths, Autostart(), args.delete_data)
        else:
            lines = install(paths, Path(__file__).resolve().parent, python, Autostart())
            stop_server(paths)
            subprocess.Popen(server_command(paths, python), cwd=paths.data, close_fds=True,
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    except InstallError as error:
        print(error, file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
