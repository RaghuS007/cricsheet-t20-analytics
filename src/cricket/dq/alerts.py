"""Alerting for unattended runs: always logged, plus optional desktop toast and webhook.

  * logs/alerts.log   : one line per alert (always)
  * Windows toast     : alerts.toast = true (native WinRT API via PowerShell; no extra module)
  * webhook           : alerts.webhook_url = Slack/Teams/Discord-style URL, JSON {"text": ...}
                        (keep the URL in .env: it's a secret)
Alerting must never crash the pipeline: every channel is best-effort.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from datetime import UTC, datetime

import httpx

from cricket.config import Settings

log = logging.getLogger(__name__)

# Title/message are passed via environment variables, never interpolated into the script,
# so alert text can't inject PowerShell.
_TOAST_PS = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $xml.GetElementsByTagName('text')
$t.Item(0).AppendChild($xml.CreateTextNode($env:CA_ALERT_TITLE)) > $null
$t.Item(1).AppendChild($xml.CreateTextNode($env:CA_ALERT_BODY)) > $null
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def notify(settings: Settings, title: str, message: str, *, severity: str = "error") -> dict[str, bool]:
    sent = {"log": False, "toast": False, "webhook": False}
    if severity == "warn" and not settings.alerts.notify_on_warn:
        log.warning("%s: %s", title, message)
        return sent

    try:
        path = settings.path(settings.paths.logs_dir) / "alerts.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now(UTC).isoformat(timespec='seconds')} [{severity.upper()}] {title}: {message}\n")
        sent["log"] = True
    except OSError:
        log.exception("could not write alerts.log")
    log.error("ALERT %s: %s", title, message)

    if settings.alerts.toast and sys.platform == "win32":
        try:
            env = {**os.environ, "CA_ALERT_TITLE": title[:120], "CA_ALERT_BODY": message[:300]}
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _TOAST_PS],
                           env=env, timeout=20, check=True, capture_output=True)
            sent["toast"] = True
        except (OSError, subprocess.SubprocessError):
            log.warning("desktop notification failed (non-fatal)", exc_info=True)

    if settings.alerts.webhook_url:
        try:
            httpx.post(settings.alerts.webhook_url, json={"text": f"*{title}*\n{message}"},
                       timeout=15).raise_for_status()
            sent["webhook"] = True
        except httpx.HTTPError:
            log.warning("webhook alert failed (non-fatal)", exc_info=True)
    return sent
