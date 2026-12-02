"""Telegram instruction feed (V1 = parser + stub transport).

Reading a Telegram channel live needs one of:
  * Bot API: a bot you create with @BotFather, added to a group/channel you control; poll
    getUpdates (env TELEGRAM_BOT_TOKEN). Cannot read channels where you can't add the bot.
  * User API (Telethon): your own account's api_id/api_hash from my.telegram.org; can read any
    channel you've joined. Requires a one-time login code on your phone.
Messages become *hints* (catalyst flags, pause/resume) - never direct orders in V1.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass


@dataclass
class Instruction:
    action: str          # "pause" | "resume" | "catalyst" | "block_day" | "note" | "watch"
    arg: str = ""
    raw: str = ""


PATTERNS = [
    (re.compile(r"^\s*(pause|stop trading)\b", re.I), "pause"),
    (re.compile(r"^\s*(resume|start trading)\b", re.I), "resume"),
    (re.compile(r"^\s*catalyst\s+(\d{1,2}:\d{2})\s*(.*)$", re.I), "catalyst"),
    (re.compile(r"^\s*block\s+(today|\d{4}-\d{2}-\d{2})", re.I), "block_day"),
    (re.compile(r"^\s*watch\s+([A-Z.^]{1,6})", re.I), "watch"),
]


def parse(text: str) -> Instruction:
    for rx, action in PATTERNS:
        m = rx.search(text)
        if m:
            arg = "" if action in ("pause", "resume") else " ".join(g for g in m.groups() if g)
            return Instruction(action, arg.strip(), text)
    return Instruction("note", "", text)


class TelegramBotFeed:
    """Stub: polls Bot API getUpdates when TELEGRAM_BOT_TOKEN is set. Not used in V1."""

    def __init__(self):
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN")
        self.offset = 0

    def poll(self) -> list[Instruction]:
        if not self.token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN not set; Telegram reading is not configured in V1")
        import requests
        r = requests.get(f"https://api.telegram.org/bot{self.token}/getUpdates",
                         params={"offset": self.offset, "timeout": 0}, timeout=10).json()
        out = []
        for u in r.get("result", []):
            self.offset = u["update_id"] + 1
            msg = u.get("message") or u.get("channel_post") or {}
            if msg.get("text"):
                out.append(parse(msg["text"]))
        return out
