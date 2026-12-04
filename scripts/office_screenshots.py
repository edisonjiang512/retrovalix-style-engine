"""Screenshots of the running office (results/office_*.png) through headless Chrome's DevTools
protocol, so the page can be clicked through (tabs, settings, a lab run) before each capture.

    python -m desk office --no-browser &      # in another terminal
    python scripts/office_screenshots.py [--url http://127.0.0.1:8050] [--out results]

Uses the Chrome binary directly (the google-chrome wrapper can hang in headless VMs).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request

import websockets

CHROME = next((p for p in ("/opt/google/chrome/chrome", shutil.which("chromium"), shutil.which("chromium-browser"),
                           shutil.which("google-chrome")) if p and os.path.exists(p)), None)

# (file, hash/tab, javascript to run first, seconds to wait after the JS, width)
SHOTS = [
    ("office_desk.png", "#desk", "", 4, 1600),
    ("office_ticket_check.png", "#desk",
     "document.querySelector('#o-tk').value='SOXL';document.querySelector('#o-qty').value='900';"
     "document.querySelector('#o-note').value='too big on purpose: the governor blocks it';"
     "if(window.setTradeMore)setTradeMore(true);preview();"
     "document.querySelector('#p-ticket').scrollIntoView();", 3, 1600),
    ("office_alert_settings.png", "#desk",
     "document.querySelector('#al-set-b').click();setTimeout(()=>document.querySelector('#al-est').click(),300);"
     "setTimeout(()=>document.querySelector('#p-alerts').scrollIntoView(),2500);", 6, 1600),
    ("office_journal.png", "#journal", "", 3, 1600),
    ("office_lab.png", "#lab",
     "setTimeout(()=>{const e=document.querySelector('[data-k=\"signal.required_points\"]');e.value=7;e.dispatchEvent(new Event('input'));"
     "const r=document.querySelector('[data-k=\"stops.SOXL.time_stop_min\"]');r.value=60;r.dispatchEvent(new Event('input'));"
     "document.querySelector('#lab-run').click();},2500);", 9, 1600),
    ("office_replay.png", "#replay", "", 8, 1600),
    ("office_watchlist.png", "#watchlist", "", 7, 1600),
    ("office_watchlist_chart.png", "#watchlist",
     "setTimeout(()=>{const c=document.querySelector('.wc[data-s=\"SOXX\"]');if(c)c.click();},2500);"
     "setTimeout(()=>{const l=document.querySelector('#wlm-cv');if(!l)return;const r=l.getBoundingClientRect();"
     "l.dispatchEvent(new MouseEvent('mousemove',{clientX:r.left+r.width*0.58,clientY:r.top+r.height*0.4,bubbles:true}));},6500);", 9, 1600),
]


class Page:
    def __init__(self, ws):
        self.ws, self.i = ws, 0

    async def call(self, method, **params):
        self.i += 1
        mid = self.i
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == mid:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})


async def shoot(url, out, port=9333, only=None):
    prof = tempfile.mkdtemp(prefix="office-shot-")
    proc = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir={prof}", "--window-size=1600,1200",
                             "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list"))
                ws_url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        async with websockets.connect(ws_url, max_size=2 ** 28) as ws:
            p = Page(ws)
            await p.call("Page.enable")
            await p.call("Runtime.enable")
            for name, frag, js, wait, width in SHOTS:
                if only and not any(o in name for o in only):
                    continue
                await p.call("Emulation.setDeviceMetricsOverride", width=width, height=1200, deviceScaleFactor=1, mobile=False)
                await p.call("Page.navigate", url=url + "/?shot=" + name + frag)
                await asyncio.sleep(3.5)
                if js:
                    await p.call("Runtime.evaluate", expression=js)
                await asyncio.sleep(wait)
                h = (await p.call("Runtime.evaluate", expression="Math.max(document.body.scrollHeight, 900)",
                                  returnByValue=True))["result"]["value"]
                h = min(int(h), 4000)
                await p.call("Emulation.setDeviceMetricsOverride", width=width, height=h, deviceScaleFactor=1, mobile=False)
                await asyncio.sleep(1.5)
                shot = await p.call("Page.captureScreenshot", format="png")
                path = os.path.join(out, name)
                with open(path, "wb") as f:
                    f.write(base64.b64decode(shot["data"]))
                print(os.path.abspath(path), f"{width}x{h}")
    finally:
        proc.terminate()
        shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8050")
    ap.add_argument("--out", default="results")
    ap.add_argument("--only", nargs="*", help="only shots whose file name contains one of these, e.g. --only watchlist")
    a = ap.parse_args()
    if not CHROME:
        raise SystemExit("no Chrome/Chromium binary found")
    os.makedirs(a.out, exist_ok=True)
    asyncio.run(shoot(a.url.rstrip("/"), a.out, only=a.only))
