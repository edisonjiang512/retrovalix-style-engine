"""Exercise every office panel over HTTP against a running office (use a scratch --data-dir:
this places and closes paper orders and changes alert settings).

    python -m desk office --no-browser --data-dir /tmp/office_smoke &
    python scripts/office_smoke.py --url http://127.0.0.1:8050
"""
from __future__ import annotations

import argparse
import time

import httpx


def main(url):
    c = httpx.Client(base_url=url, timeout=60)
    ok = []

    def step(name, cond, info=""):
        ok.append(bool(cond))
        print(f"[{'PASS' if cond else 'FAIL'}] {name}  {info}")

    s = c.post("/api/tick", json={"strategy": True}).json()
    step("state + live quotes", all(q.get("price") for q in s["watchlist"]),
         f"{s['clock']['status']} {s['clock'].get('window')} | " + ", ".join(f"{q['symbol']} {q['price']:.2f}" for q in s["watchlist"]))
    st = s["strategy"]
    step("strategy checklist", len(st.get("checks", [])) == 8, f"{st.get('decision')} {st.get('score')}/8 ({st.get('reason')}), "
         f"SOXL plan {st['plans']['SOXL']['shares']} sh stop {st['plans']['SOXL']['stop']}")
    step("watchlist add", "NVDA" in c.post("/api/watchlist", json={"symbol": "NVDA"}).json()["watchlist"])
    step("watchlist remove", "NVDA" not in c.delete("/api/watchlist/NVDA").json()["watchlist"])
    big = c.post("/api/orders/preview", json={"ticker": "SOXL", "side": "buy", "type": "market", "qty": 2000}).json()
    step("risk gate blocks oversize", not big["ok"], big["blocks"][:2])
    pos = c.get("/api/state").json()["positions"]
    if pos:
        r = c.post(f"/api/positions/{pos[0]['ticker']}/stop", json={"stop": pos[0]["stop"] - 1})
        step("stop cannot be lowered", r.status_code == 422, r.json().get("error"))
    sz = c.post("/api/orders/preview", json={"ticker": "SOXX", "side": "buy", "type": "limit", "limit": 100, "qty": 1}).json()
    step("sizing preview", "max_qty" in sz["plan"], f"max {sz['plan'].get('max_qty')} sh; blocks {sz['blocks']}")
    r = c.post("/api/alerts/settings", json={"muted": ["soxx_vwap_cross", "soxx_rvol"], "cooldown_min": 15}).json()
    step("alert mutes saved", r["muted"] == ["soxx_vwap_cross", "soxx_rvol"])
    e = c.post("/api/alerts/estimate", json={}).json()
    step("alert noise estimate", e["days"] > 0, f"{e['total_per_day']}/day -> {e['kept_per_day']}/day with mutes")
    t = c.post("/api/alerts/test-push").json()
    step("phone push test", "channels" in t, t["message"])
    j = c.get("/api/journal", params={"kind": "reject,fill,exit,order"}).json()["rows"]
    step("journal query", isinstance(j, list), f"{len(j)} trading rows")
    csv = c.get("/api/journal.csv")
    step("journal CSV export", csv.text.startswith("id,ts,kind"), f"{len(csv.text.splitlines()) - 1} rows")
    jid = c.post("/api/lab/run", json={"values": {"signal.required_points": 7, "stops.SOXL.time_stop_min": 60}}).json()["job"]
    for _ in range(120):
        jj = c.get(f"/api/lab/jobs/{jid}").json()
        if jj["status"] != "running":
            break
        time.sleep(0.5)
    base = c.get("/api/lab/baseline").json()["summary"]
    v = jj.get("result", {}).get("summary", {})
    step("lab backtest", jj["status"] == "done", f"baseline {base['net_return']:+.2%} ({base['trades']} tr) vs variant "
         f"{v.get('net_return', 0):+.2%} ({v.get('trades')} tr)")
    c.post("/api/presets", json={"name": "smoke-7of8", "values": {"signal.required_points": 7}, "note": "smoke test"})
    step("preset saved", "smoke-7of8" in c.get("/api/presets").json()["presets"])
    c.post("/api/presets/smoke-7of8/apply")
    step("preset applied live", c.get("/api/state").json()["preset"] == "smoke-7of8")
    c.post("/api/presets/baseline/apply")
    step("preset deleted", c.delete("/api/presets/smoke-7of8").status_code == 200)
    step("telegram placeholder", "NOT CONFIGURED" in c.get("/api/telegram").json()["status"])
    step("telegram parser", c.post("/api/telegram/parse", json={"text": "pause"}).json()["action"] == "pause")
    step("replay tab", c.get("/replay").status_code == 200)
    print(f"\n{sum(ok)}/{len(ok)} checks passed")
    return all(ok)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8050")
    raise SystemExit(0 if main(ap.parse_args().url) else 1)
