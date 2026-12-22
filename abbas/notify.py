"""The timer's Windows side: a real notification, and a real system task.

Two things live here, both Windows-only and both without a new dependency:

* :func:`toast` raises a Windows notification through the WinRT API that ships
  with PowerShell, so nothing has to be installed.
* :func:`add_task` / :func:`remove_task` create a one-shot Task Scheduler entry.
  That is the only kind of timer that still fires when عباس is closed or the
  laptop restarted, because Windows owns it and not us.

Everything is written so that a failure is quiet: if any of it does not work on
a machine, the in-app timer still runs and still speaks.
"""

from __future__ import annotations

import ntpath
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

__all__ = [
    "TASK_PREFIX",
    "toast",
    "timer_toast",
    "add_task",
    "remove_task",
    "query_task",
    "task_name_for",
]

TASK_PREFIX = "AbbasTimer_"

# An unpackaged script has no app identity, and Windows drops a toast from an
# identity it does not know. This is the id Windows PowerShell already has on
# every Windows 10/11 machine, so the notification is accepted and shows up in
# the notification centre like any other app's.
_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
_FALLBACK_APP_ID = "Microsoft.Windows.Shell.RunDialog"


def _is_windows() -> bool:
    return os.name == "nt"


def _run(args: list[str], timeout: float = 25.0) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def _powershell(script: str, timeout: float = 25.0) -> subprocess.CompletedProcess:
    return _run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        timeout=timeout,
    )


def _ps_string(value) -> str:
    """A single-quoted PowerShell literal: nothing inside it is expanded."""
    return "'" + str(value).replace("'", "''") + "'"


def _toast_script(title: str, body: str, app_id: str) -> str:
    return (
        "$ErrorActionPreference='Stop';"
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] > $null;"
        "$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$texts = $xml.GetElementsByTagName('text');"
        f"$texts.Item(0).AppendChild($xml.CreateTextNode({_ps_string(title)})) > $null;"
        f"$texts.Item(1).AppendChild($xml.CreateTextNode({_ps_string(body)})) > $null;"
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        f"{_ps_string(app_id)}).Show($toast);"
    )


def toast(title: str, body: str, timeout: float = 25.0) -> bool:
    """Show a Windows notification. True when Windows accepted it."""
    if not _is_windows():
        return False
    for app_id in (_APP_ID, _FALLBACK_APP_ID):
        try:
            if _powershell(_toast_script(title, body, app_id), timeout).returncode == 0:
                return True
        except Exception:
            return False
    return False


def timer_toast(spoken: str) -> bool:
    """The timer's notification: the title names the timer, the body says it is done."""
    spoken = str(spoken).strip() or "المؤقت"
    return toast(f"مؤقت {spoken}", f"خلص مؤقت {spoken}")


def task_name_for(when: float) -> str:
    return f"{TASK_PREFIX}{int(when)}"


def _launcher() -> Path:
    return Path(__file__).resolve().parent.parent / "abbas.pyw"


def _pythonw() -> str:
    """The interpreter without a console, so a task never flashes a window.

    A venv on Windows always has pythonw.exe next to python.exe; if it somehow
    does not, the plain interpreter is used and the task is still correct, it
    just blinks for a moment.
    """
    exe = str(sys.executable)
    folder, name = ntpath.split(exe)
    if name.lower() != "python.exe":
        return exe
    quiet = ntpath.join(folder, "pythonw.exe") if folder else "pythonw.exe"
    if _is_windows() and not Path(quiet).exists():
        return exe
    return quiet


def _action_argument(spoken: str) -> str:
    """The arguments the task passes. Absolute paths only: a task starts in
    whatever directory Windows likes, so nothing may depend on the cwd."""
    return f'"{_launcher()}" --timer-toast "{spoken}"'


def _task_command(spoken: str) -> str:
    """What Windows runs, as one readable line."""
    return f'"{_pythonw()}" {_action_argument(spoken)}'


def _create_script(name: str, when: float, spoken: str) -> str:
    at = datetime.fromtimestamp(when).strftime("%Y-%m-%dT%H:%M:%S")
    return (
        "$ErrorActionPreference='Stop';"
        f"$action = New-ScheduledTaskAction -Execute {_ps_string(_pythonw())} "
        f"-Argument {_ps_string(_action_argument(spoken))};"
        "$trigger = New-ScheduledTaskTrigger -Once -At "
        f"([datetime]::ParseExact({_ps_string(at)}, 'yyyy-MM-ddTHH:mm:ss', $null));"
        f"Register-ScheduledTask -TaskName {_ps_string(name)} -Action $action "
        "-Trigger $trigger -Force | Out-Null;"
    )


def add_task(when: float, spoken: str, timeout: float = 25.0) -> str | None:
    """Schedule a one-shot task. Returns its name, or None if it did not stick.

    The PowerShell ScheduledTasks cmdlets are used rather than ``schtasks
    /create`` because a date given to schtasks has to be in the machine's own
    short-date format, which is a guess on any machine that is not en-US.
    The task is read back afterwards: if Windows did not accept it, it is
    removed, so a failed attempt never leaves an orphan behind.
    """
    if not _is_windows():
        return None
    target = datetime.fromtimestamp(when)
    if target <= datetime.now() + timedelta(seconds=60):
        return None
    name = task_name_for(when)
    try:
        created = _powershell(_create_script(name, when, spoken), timeout)
    except Exception:
        return None
    if created.returncode != 0:
        return None
    if query_task(name) is None:
        remove_task(name)
        return None
    return name


def query_task(name: str, timeout: float = 20.0) -> str | None:
    """The task as Windows reports it, or None when it is not there.

    Presence is decided by schtasks' exit code, not by the text: the field
    names in its output are localised, and his Windows may not be English.
    """
    if not _is_windows():
        return None
    try:
        result = _run(
            ["schtasks", "/query", "/tn", name, "/fo", "LIST", "/v"],
            timeout=timeout,
        )
    except Exception:
        return None
    if result.returncode != 0:
        return None
    for line in (result.stdout or "").splitlines():
        if line.strip():
            return line.strip()
    return "(بدون تفاصيل)"


def remove_task(name: str, timeout: float = 20.0) -> bool:
    if not _is_windows():
        return False
    try:
        result = _run(["schtasks", "/delete", "/tn", name, "/f"], timeout=timeout)
    except Exception:
        return False
    return result.returncode == 0
