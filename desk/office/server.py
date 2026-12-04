"""FastAPI app for the office: JSON API + server-sent events + the static single-page UI.

Run with `python -m desk office` (or `desk office`), then open http://127.0.0.1:8050.
It binds to 127.0.0.1 only: the office is for you on this computer, with no login.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import webbrowser
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import lab as L
from .engine import Office

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "assets")


def _bad(e: Exception, code=400):
    raise HTTPException(status_code=code, detail=str(e))


def create_app(office: Office, results_dir: str = "results", start_loop: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        if start_loop:
            office.start()
        yield
        office.stop()

    app = FastAPI(title="Fund Office (paper)", docs_url="/api/docs", redoc_url=None, lifespan=lifespan)
    app.state.office = office

    app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")
    app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")

    @app.get("/", response_class=HTMLResponse)
    def index():
        return FileResponse(os.path.join(HERE, "static", "index.html"))

    @app.get("/replay")
    def replay_page():
        p = os.path.join(results_dir, "dashboard.html")
        if not os.path.exists(p):
            return HTMLResponse("<body style='background:#060a12;color:#d3e2f1;font:13px monospace;padding:30px'>"
                                "No replay yet. Run <b>python -m desk backtest</b> to build results/dashboard.html.</body>")
        return FileResponse(p)

    # ---------- state ----------
    @app.get("/api/state")
    def state():
        return office.state()

    @app.get("/api/stream")
    async def stream():
        async def gen():
            last = -1
            n = 0
            while True:
                if office.version != last:
                    last = office.version
                    data = await asyncio.to_thread(office.state)
                    yield f"event: state\ndata: {json.dumps(data, default=str)}\n\n"
                elif n % 30 == 0:
                    yield ": keep-alive\n\n"
                n += 1
                await asyncio.sleep(0.5)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.post("/api/tick")
    def tick(body: dict = Body(default={})):
        office.tick(fetch_strategy=bool(body.get("strategy", True)))
        return office.state()

    @app.post("/api/strategy/refresh")
    def refresh():
        try:
            return office.refresh_strategy()
        except Exception as e:
            _bad(e, 503)

    # ---------- watchlist ----------
    @app.post("/api/watchlist")
    def add_watch(body: dict = Body(...)):
        try:
            wl = office.add_watch(str(body.get("symbol", "")))
        except ValueError as e:
            _bad(e)
        threading.Thread(target=lambda: office.tick(fetch_strategy=False), daemon=True).start()
        return {"watchlist": wl}

    @app.delete("/api/watchlist/{symbol}")
    def rm_watch(symbol: str):
        return {"watchlist": office.remove_watch(symbol)}

    # ---------- watchlist tab (separate list, extended-hours cards, charts, price alerts) ----------
    @app.get("/api/watchboard")
    def board_state():
        office.board.touch()
        return office.board.payload()

    @app.post("/api/watchboard/viewing")
    def board_viewing():
        office.board.touch()
        return {"ok": True}

    @app.post("/api/watchboard/refresh")
    def board_refresh():
        office.board.touch()
        office.board.refresh(force=True)
        return office.board.payload()

    @app.post("/api/watchboard/symbols")
    def board_add(body: dict = Body(...)):
        try:
            return {"symbols": office.board.add(str(body.get("symbol", "")))}
        except ValueError as e:
            _bad(e)

    @app.delete("/api/watchboard/symbols/{symbol}")
    def board_remove(symbol: str):
        try:
            return {"symbols": office.board.remove(symbol)}
        except ValueError as e:
            _bad(e)

    @app.put("/api/watchboard/order")
    def board_order(body: dict = Body(...)):
        try:
            return {"symbols": office.board.reorder(list(body.get("symbols", [])))}
        except (ValueError, TypeError) as e:
            _bad(e)

    @app.post("/api/watchboard/source")
    def board_source(body: dict = Body(...)):
        try:
            office.board.set_source(str(body.get("source", "")))
        except ValueError as e:
            _bad(e)
        return office.board.payload()

    @app.get("/api/watchboard/chart/{symbol}")
    def board_chart(symbol: str, range: str = "1D"):
        office.board.touch()
        try:
            return office.board.chart(symbol, range)
        except ValueError as e:
            _bad(e)
        except Exception as e:
            _bad(e, 503)

    @app.post("/api/watchboard/alerts")
    def board_alert_add(body: dict = Body(...)):
        try:
            return {"alert": office.board.add_alert(str(body.get("symbol", "")), body.get("level"), body.get("dir"))}
        except (ValueError, TypeError) as e:
            _bad(e)

    @app.delete("/api/watchboard/alerts/{aid}")
    def board_alert_del(aid: int):
        if not office.board.remove_alert(aid):
            raise HTTPException(404, "no such price alert")
        return {"ok": True}

    # ---------- orders / portfolio ----------
    @app.post("/api/orders/preview")
    def preview(body: dict = Body(...)):
        return office.preview(body)

    @app.post("/api/orders")
    def order(body: dict = Body(...)):
        r = office.place_order(body)
        return JSONResponse(r, status_code=200 if r["ok"] else (409 if r["status"] == "needs_ack" else 422))

    @app.delete("/api/orders/{oid}")
    def cancel(oid: str):
        o = office.cancel_order(oid)
        if not o:
            raise HTTPException(404, "no such working order")
        return {"ok": True, "canceled": o}

    @app.post("/api/positions/{ticker}/close")
    def close(ticker: str):
        r = office.close_position(ticker.upper())
        return JSONResponse(r, status_code=200 if r["ok"] else 422)

    @app.post("/api/positions/{ticker}/stop")
    def stop(ticker: str, body: dict = Body(...)):
        try:
            r = office.move_stop(ticker.upper(), float(body["stop"]))
        except (KeyError, ValueError, TypeError) as e:
            _bad(e)
        return JSONResponse(r, status_code=200 if r["ok"] else 422)

    @app.post("/api/flatten")
    def flatten():
        return {"fills": office.flatten("flatten all (manual)")}

    @app.post("/api/kill")
    def kill(body: dict = Body(...)):
        return office.set_kill(bool(body.get("engage", True)), bool(body.get("flatten", True)))

    @app.post("/api/account/reset")
    def reset(body: dict = Body(...)):
        if body.get("confirm") != "RESET":
            raise HTTPException(400, "send {\"confirm\": \"RESET\"}")
        try:
            return office.reset_account()
        except ValueError as e:
            _bad(e)

    # ---------- alerts ----------
    @app.get("/api/alerts/settings")
    def alert_settings():
        return office.state()["alerts"]

    @app.post("/api/alerts/settings")
    def set_alerts(body: dict = Body(...)):
        try:
            return office.update_alert_settings(body)
        except (ValueError, TypeError) as e:
            _bad(e)

    @app.post("/api/alerts/estimate")
    def estimate(body: dict = Body(default={})):
        return office.estimate_alerts(body or None)

    @app.post("/api/alerts/test-push")
    def test_push():
        return office.test_push()

    # ---------- journal ----------
    def _filters(kind=None, ticker=None, q=None, start=None, end=None):
        return {"kind": kind or None, "ticker": ticker or None, "q": q or None, "start": start or None, "end": end or None}

    @app.get("/api/journal")
    def journal(kind: str = "", ticker: str = "", q: str = "", start: str = "", end: str = "", limit: int = 500):
        return {"rows": office.journal.query(limit=min(max(limit, 1), 5000), **_filters(kind, ticker, q, start, end))}

    @app.get("/api/journal.csv")
    def journal_csv(kind: str = "", ticker: str = "", q: str = "", start: str = "", end: str = ""):
        return Response(office.journal.to_csv(**_filters(kind, ticker, q, start, end)), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=office_journal.csv"})

    # ---------- lab / presets ----------
    @app.get("/api/lab/params")
    def params():
        return {"params": L.param_table(office.base_cfg, office.cfg), "active_preset": office.preset}

    @app.get("/api/lab/baseline")
    async def baseline():
        return await asyncio.to_thread(office.lab.baseline)

    @app.post("/api/lab/run")
    def lab_run(body: dict = Body(...)):
        try:
            jid = office.lab.submit(body.get("values", {}), body.get("label", ""))
        except (ValueError, KeyError) as e:
            _bad(e)
        return {"job": jid}

    @app.get("/api/lab/jobs/{jid}")
    def lab_job(jid: str):
        j = office.lab.jobs.get(jid)
        if not j:
            raise HTTPException(404, "no such job")
        return j

    @app.get("/api/presets")
    def presets():
        return {"presets": office.lab.presets(), "active": office.preset}

    @app.post("/api/presets")
    def save_preset(body: dict = Body(...)):
        try:
            p = office.lab.save_preset(str(body.get("name", "")), body.get("values", {}), str(body.get("note", "")),
                                       body.get("result"))
        except (ValueError, KeyError) as e:
            _bad(e)
        office.journal.log("preset", f"Saved preset '{body.get('name')}'", values=body.get("values", {}))
        return {"saved": p}

    @app.post("/api/presets/{name}/apply")
    def apply_preset(name: str):
        try:
            return office.apply_preset(name)
        except KeyError:
            raise HTTPException(404, "no such preset")
        except ValueError as e:
            _bad(e)

    @app.delete("/api/presets/{name}")
    def del_preset(name: str):
        if name == office.preset:
            raise HTTPException(400, "this preset is live; apply another one first")
        if not office.lab.delete_preset(name):
            raise HTTPException(404, "no such preset")
        return {"ok": True}

    # ---------- telegram ----------
    @app.get("/api/telegram")
    def telegram():
        return office.telegram()

    @app.post("/api/telegram/parse")
    def tg_parse(body: dict = Body(...)):
        return office.parse_telegram(str(body.get("text", "")))

    return app


def run(cfg: dict, host: str | None = None, port: int | None = None, open_browser: bool = True,
        data_dir: str | None = None, results_dir: str = "results", offline: bool = False):
    import uvicorn
    oc = cfg.get("office", {})
    host = host or oc.get("host", "127.0.0.1")
    port = port or oc.get("port", 8050)
    provider = None
    if offline:
        from .marketdata import StubProvider
        from ..data import bars as B
        provider = StubProvider(name="OFFLINE: last stored close (data_cache)", cache_dir=cfg["data"]["cache_dir"])
        provider.session = "closed"
        for s in ["SOXX", "SOXL", "SPY", "QQQ"] + cfg["data"]["semis"]:
            try:
                df = B.load([s], cfg["data"]["cache_dir"], "5m")[s]
                provider.set(s, float(df["close"].iloc[-1]))
            except Exception:
                pass
        try:
            provider.set("VIX", float(B.load([cfg["data"]["vix"]], cfg["data"]["cache_dir"], "1d")[cfg["data"]["vix"]]["close"].iloc[-1]))
        except Exception:
            pass
    watch_source = None
    if offline:
        from .data_sources import CacheSource
        watch_source = CacheSource(cfg["data"]["cache_dir"])
    office = Office(cfg, data_dir=data_dir, provider=provider, watch_source=watch_source)
    app = create_app(office, results_dir)
    url = f"http://{host}:{port}"
    print(f"\n  FUND OFFICE (PAPER)  ->  {url}\n  data: {office.provider.name}\n  state: {os.path.abspath(office.data_dir)}\n  Ctrl+C to stop.\n", flush=True)
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
