"""Work without a client: scheduled sends and the daily digest. Windows Task Scheduler runs `mailhub tick` every 5 minutes."""
import os
import subprocess
import sys
from pathlib import Path

from .errors import MailHubError
from .i18n import tr

TASK = "MailHub"


def _ps(script, **env):
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], env={**os.environ, **env},
                          capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def install():
    exe = Path(sys.executable).with_name("pythonw.exe")
    r = _ps("""$ErrorActionPreference='Stop'
$a = New-ScheduledTaskAction -Execute $env:MH_EXE -Argument '-X utf8 -m mailhub tick'
$t = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName $env:MH_TASK -Action $a -Trigger $t -Settings $s -Description 'MailHub scheduled sends and daily digest' -Force | Out-Null""",
            MH_EXE=str(exe), MH_TASK=TASK)
    if r.returncode:
        raise MailHubError(tr("无法创建 Windows 计划任务。"))


def remove():
    _ps("Unregister-ScheduledTask -TaskName $env:MH_TASK -Confirm:$false -ErrorAction SilentlyContinue", MH_TASK=TASK)


def toast(text):
    """Show a Windows notification. Callers pass counts only, never mail contents."""
    if os.name != "nt" or os.environ.get("MAILHUB_NO_TOAST"):
        return
    try:
        _ps("""[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime] | Out-Null
$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$n=$x.GetElementsByTagName('text'); $n.Item(0).AppendChild($x.CreateTextNode('MailHub'))|Out-Null; $n.Item(1).AppendChild($x.CreateTextNode($env:MH_TEXT))|Out-Null
$id='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))""", MH_TEXT=text)
    except (OSError, subprocess.SubprocessError):
        pass


def open_login_window(alias):
    if os.name != "nt":
        raise MailHubError(tr("只能在 Windows 上打开登录窗口。"))
    cmd = Path(__file__).resolve().parent.parent / "login.cmd"
    subprocess.Popen(["cmd.exe", "/c", str(cmd), alias], creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True)
