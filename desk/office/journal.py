"""Office journal: every order, fill, rejection, stop change, alert and risk event in SQLite."""
from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import threading

import pandas as pd

from ..calendar import ET

COLUMNS = ["id", "ts", "kind", "ticker", "side", "qty", "price", "message", "data"]
KINDS = ["order", "fill", "reject", "cancel", "stop", "exit", "risk", "alert", "kill", "preset", "settings", "system"]


class Journal:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("""CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, ticker TEXT,
            side TEXT, qty REAL, price REAL, message TEXT, data TEXT)""")
        self._db.execute("CREATE INDEX IF NOT EXISTS ix_ev_ts ON events(ts)")
        self._db.commit()

    def log(self, kind: str, message: str, ts=None, ticker=None, side=None, qty=None, price=None, **data) -> dict:
        ts = pd.Timestamp(ts) if ts is not None else pd.Timestamp.now(tz=ET)
        ts = ts.tz_convert(ET) if ts.tzinfo else ts.tz_localize(ET)
        row = {"ts": ts.isoformat(timespec="seconds"), "kind": kind, "ticker": ticker, "side": side,
               "qty": None if qty is None else float(qty), "price": None if price is None else round(float(price), 4),
               "message": message, "data": json.dumps(data, default=str) if data else ""}
        with self._lock:
            cur = self._db.execute("INSERT INTO events(ts,kind,ticker,side,qty,price,message,data) VALUES (?,?,?,?,?,?,?,?)",
                                   tuple(row[c] for c in COLUMNS[1:]))
            self._db.commit()
            row["id"] = cur.lastrowid
        return row

    def query(self, kind: str | None = None, ticker: str | None = None, q: str | None = None,
              start: str | None = None, end: str | None = None, limit: int = 500) -> list[dict]:
        sql, args = "SELECT " + ",".join(COLUMNS) + " FROM events WHERE 1=1", []
        if kind:
            kinds = [k.strip() for k in kind.split(",") if k.strip()]
            sql += " AND kind IN (" + ",".join("?" * len(kinds)) + ")"
            args += kinds
        if ticker:
            sql += " AND ticker = ?"
            args.append(ticker.upper())
        if q:
            sql += " AND (message LIKE ? OR data LIKE ?)"
            args += [f"%{q}%", f"%{q}%"]
        if start:
            sql += " AND ts >= ?"
            args.append(start)
        if end:
            sql += " AND ts < ?"
            args.append(end + ("T99" if len(end) == 10 else ""))
        sql += " ORDER BY id DESC"
        if limit:
            sql += f" LIMIT {int(limit)}"
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(zip(COLUMNS, r)) for r in rows]

    def to_csv(self, **filters) -> str:
        rows = self.query(limit=0, **filters)
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=COLUMNS)
        w.writeheader()
        for r in reversed(rows):
            w.writerow(r)
        return buf.getvalue()

    def counts_today(self, day: str) -> dict:
        with self._lock:
            rows = self._db.execute("SELECT kind, COUNT(*) FROM events WHERE ts >= ? GROUP BY kind", (day,)).fetchall()
        return dict(rows)
