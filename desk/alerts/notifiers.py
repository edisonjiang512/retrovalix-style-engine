"""Pluggable notifiers. Console and file work now; ntfy / Pushover / Telegram bot are ready-made
stubs that only send when their credentials are present in environment variables (none are set
in V1, and nothing in the tests or the backtest calls them).
"""
from __future__ import annotations

import json
import os


class NotConfigured(RuntimeError):
    pass


class Notifier:
    name = "base"

    def send(self, alert: dict) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    @staticmethod
    def text(alert: dict) -> str:
        return f"[{alert['time']}] {alert['ticker']} {alert['rule']}: {alert['message']}"


class ConsoleNotifier(Notifier):
    name = "console"

    def __init__(self, quiet: bool = False):
        self.quiet = quiet

    def send(self, alert):
        if not self.quiet:
            print(self.text(alert))


class FileNotifier(Notifier):
    name = "file"

    def __init__(self, path: str = "results/alerts.jsonl"):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    def send(self, alert):
        with open(self.path, "a") as f:
            f.write(json.dumps(alert, default=str) + "\n")


class _HttpNotifier(Notifier):
    env: tuple[str, ...] = ()

    def creds(self) -> dict:
        missing = [e for e in self.env if not os.environ.get(e)]
        if missing:
            raise NotConfigured(f"{self.name}: set {', '.join(missing)} to enable")
        return {e: os.environ[e] for e in self.env}


class NtfyNotifier(_HttpNotifier):
    """Phone push via the free ntfy app: subscribe to a private topic name on your phone."""
    name, env = "ntfy", ("NTFY_TOPIC",)

    def send(self, alert):
        import requests
        c = self.creds()
        server = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
        requests.post(f"{server}/{c['NTFY_TOPIC']}", data=self.text(alert).encode(),
                      headers={"Title": f"Desk alert {alert['ticker']}", "Priority": alert.get("priority", "default")},
                      timeout=5)


class PushoverNotifier(_HttpNotifier):
    name, env = "pushover", ("PUSHOVER_TOKEN", "PUSHOVER_USER")

    def send(self, alert):
        import requests
        c = self.creds()
        requests.post("https://api.pushover.net/1/messages.json",
                      data={"token": c["PUSHOVER_TOKEN"], "user": c["PUSHOVER_USER"], "message": self.text(alert)},
                      timeout=5)


class TelegramBotNotifier(_HttpNotifier):
    name, env = "telegram", ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")

    def send(self, alert):
        import requests
        c = self.creds()
        requests.post(f"https://api.telegram.org/bot{c['TELEGRAM_BOT_TOKEN']}/sendMessage",
                      data={"chat_id": c["TELEGRAM_CHAT_ID"], "text": self.text(alert)}, timeout=5)


REGISTRY = {"console": ConsoleNotifier, "file": FileNotifier, "ntfy": NtfyNotifier,
            "pushover": PushoverNotifier, "telegram": TelegramBotNotifier}


def build(names: list[str], alert_log: str = "results/alerts.jsonl", quiet_console: bool = False) -> list[Notifier]:
    out = []
    for n in names:
        if n == "file":
            out.append(FileNotifier(alert_log))
        elif n == "console":
            out.append(ConsoleNotifier(quiet_console))
        else:
            out.append(REGISTRY[n]())
    return out
