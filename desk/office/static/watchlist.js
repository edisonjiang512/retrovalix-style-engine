// Watchlist tab: extended-hours ticker cards, big interactive chart, price alerts.
// Plain JS + <canvas>, no libraries and no network beyond this app, so it works offline.
// Hooks into office.js: WL.onState(S) on every pushed state, WL.onShow() when the tab opens.
"use strict";
window.WL = (function () {
  const ET = "America/New_York";
  const f = (o) => new Intl.DateTimeFormat("en-US", Object.assign({timeZone: ET}, o));
  const F_T = f({hour: "2-digit", minute: "2-digit", hour12: false}), F_D = f({month: "numeric", day: "numeric"});
  const F_W = f({weekday: "short"}), F_M = f({month: "short"}), F_Y = f({year: "2-digit"}), F_DL = f({weekday: "short", month: "short", day: "numeric"});
  const etT = ms => F_T.format(ms).replace(/^24/, "00"), etD = ms => F_D.format(ms), etW = ms => F_W.format(ms);
  const etKey = ms => new Intl.DateTimeFormat("en-CA", {timeZone: ET}).format(ms);   // YYYY-MM-DD
  const UP = "#3de8a8", DN = "#ff3050", CY = "#35d6ff", AM = "#f0b020", DIM = "#6b7f95", PRE_C = "165,139,245", AFT_C = "240,176,32";
  const BADGE = {PRE: ["PRE", "b-pre", "Pre-market 04:00–09:30 ET"], REGULAR: ["REGULAR", "b-reg", "Regular session 09:30–16:00 ET"],
                 AFTER: ["AFTER", "b-after", "After-hours 16:00–20:00 ET"], CLOSED: ["CLOSED", "b-closed", "Market closed; showing the last session"]};
  const SORTS = {
    reg_desc: [c => regPct(c), -1], reg_asc: [c => regPct(c), 1], any_desc: [c => c.total ? c.total.pct : null, -1],
    any_asc: [c => c.total ? c.total.pct : null, 1], sym: [c => c.symbol, 1],
  };
  const W = {data: null, cards: new Map(), last: new Map(), kicked: false, drag: null, sig: ""};
  const prefs = () => (loadUI().wl || {});
  const savePrefs = p => saveUI({wl: Object.assign({}, prefs(), p)});
  const isShown = () => $("#v-watchlist").classList.contains("on");
  const regPct = c => c.reg ? c.reg.pct : (c.total ? c.total.pct : null);
  const sg = (x, d = 2) => x == null ? "—" : (x >= 0 ? "+" : "−") + n2(Math.abs(x), d);
  const sp2 = x => x == null ? "—" : (x >= 0 ? "+" : "−") + (Math.abs(x) * 100).toFixed(2) + "%";
  const arrow = x => x == null ? "" : x > 0 ? "▲" : x < 0 ? "▼" : "•";
  const col = x => x == null || x === 0 ? "" : x > 0 ? "g" : "r";
  const pxd = p => p >= 100 ? 2 : p >= 10 ? 2 : 3;
  const vol = v => v == null ? "—" : v >= 1e9 ? (v / 1e9).toFixed(2) + "B" : v >= 1e6 ? (v / 1e6).toFixed(1) + "M" : v >= 1e3 ? (v / 1e3).toFixed(0) + "K" : String(Math.round(v));
  const post = (path, body, method) => api(path, {method: method || "POST", body: body || undefined});

  // ------------------------------------------------------------------ cards
  function cardHTML(sym) {
    return `<article class="wc" data-s="${esc(sym)}" tabindex="0" draggable="true" aria-label="${esc(sym)} chart">
      <header class="wc-h"><span class="wc-grip" title="Drag to reorder (Manual sort)">⋮⋮</span><b class="wc-sym">${esc(sym)}</b>
        <span class="wc-badge"></span><span class="wc-sp"></span>
        <span class="wc-tools"><button data-mv="-1" title="Move earlier">‹</button><button data-mv="1" title="Move later">›</button><button data-rm title="Remove from watchlist">✕</button></span></header>
      <div class="wc-px"><b class="wc-last">—</b><span class="wc-reg"></span></div>
      <div class="wc-ext"><span class="wc-chip wc-pre"></span><span class="wc-chip wc-post"></span></div>
      <canvas class="wc-spark"></canvas>
      <footer class="wc-f"><span class="wc-vol"></span><span class="wc-age"></span>
        <span class="wc-act"><button class="btn" data-al title="Set a price alert">🔔 ALERT</button><button class="btn g" data-tk title="Load into the order ticket on the Desk tab">→ TICKET</button></span></footer>
    </article>`;
  }
  function ensureCard(sym) {
    let el = W.cards.get(sym);
    if (el) return el;
    const t = document.createElement("div"); t.innerHTML = cardHTML(sym); el = t.firstElementChild;
    el.addEventListener("click", e => {
      const b = e.target.closest("button");
      if (b) { e.stopPropagation(); return cardAction(sym, b); }
      openChart(sym);
    });
    el.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target === el) { e.preventDefault(); openChart(sym); } });
    el.addEventListener("dragstart", e => {
      if (prefs().sort && prefs().sort !== "manual") { e.preventDefault(); return; }
      W.drag = sym; el.classList.add("drag"); e.dataTransfer.effectAllowed = "move"; try { e.dataTransfer.setData("text/plain", sym); } catch (x) {}
    });
    el.addEventListener("dragend", () => { W.drag = null; el.classList.remove("drag"); W.cards.forEach(c => c.classList.remove("over-a", "over-b")); });
    el.addEventListener("dragover", e => {
      if (!W.drag || W.drag === sym) return;
      e.preventDefault();
      const r = el.getBoundingClientRect(), after = (e.clientX - r.left) > r.width / 2;
      el.classList.toggle("over-a", after); el.classList.toggle("over-b", !after);
    });
    el.addEventListener("dragleave", () => el.classList.remove("over-a", "over-b"));
    el.addEventListener("drop", e => {
      e.preventDefault();
      const after = el.classList.contains("over-a"); el.classList.remove("over-a", "over-b");
      if (!W.drag || W.drag === sym) return;
      const order = (W.data.symbols || []).filter(s => s !== W.drag);
      order.splice(order.indexOf(sym) + (after ? 1 : 0), 0, W.drag);
      reorder(order);
    });
    W.cards.set(sym, el);
    return el;
  }
  async function reorder(order) {
    try { const r = await post("/api/watchboard/order", {symbols: order}, "PUT"); if (W.data) W.data.symbols = r.symbols; await kick(); }
    catch (e) { toast(e.message, "err"); }
  }
  async function cardAction(sym, b) {
    if (b.dataset.rm !== undefined) {
      if (!confirm("Remove " + sym + " from the Watchlist tab? (Its price alerts are removed too.)")) return;
      try { await post("/api/watchboard/symbols/" + encodeURIComponent(sym), null, "DELETE"); toast(sym + " removed"); await kick(); } catch (e) { toast(e.message, "err"); }
    } else if (b.dataset.mv) {
      const order = (W.data.symbols || []).slice(), i = order.indexOf(sym), j = i + (+b.dataset.mv);
      if (j < 0 || j >= order.length) return;
      [order[i], order[j]] = [order[j], order[i]]; reorder(order);
    } else if (b.dataset.al !== undefined) openAlert(sym);
    else if (b.dataset.tk !== undefined) toTicket(sym);
  }
  async function kick() { try { const r = await api("/api/watchboard"); W.data = r; render(); } catch (e) {} }

  function chip(label, o, cls_) {
    if (!o) return `<small>${label}</small>—`;
    return `<small>${label}</small><span class="${col(o.pct)}">${arrow(o.pct)} ${sp2(o.pct)}</span> <span class="${col(o.pct)}" style="opacity:.75">${sg(o.chg)}</span>`;
  }
  function ageText(c) {
    if (c.age_sec == null) return "no data";
    if (c.badge === "CLOSED") return "last bar " + hm(c.last_time) + " ET " + etW(Date.parse(c.last_time));
    const a = c.age_sec; return "data age " + (a < 90 ? a + "s" : Math.round(a / 60) + " min");
  }
  function updateCard(el, c) {
    const bd = BADGE[c.badge] || BADGE.CLOSED, b = el.querySelector(".wc-badge");
    b.textContent = bd[0]; b.className = "wc-badge " + bd[1]; b.title = bd[2];
    const last = el.querySelector(".wc-last"), reg = el.querySelector(".wc-reg");
    if (!c.has_data) {
      last.textContent = "—"; reg.innerHTML = `<span class="wc-chip na">${c.loading ? "loading…" : "no data for this ticker"}</span>`;
      el.querySelector(".wc-pre").innerHTML = ""; el.querySelector(".wc-post").innerHTML = "";
      el.querySelector(".wc-vol").textContent = ""; el.querySelector(".wc-age").textContent = "";
    } else {
      const txt = n2(c.price, pxd(c.price)), prev = W.last.get(c.symbol);
      if (last.textContent !== txt) { last.textContent = txt; if (prev != null && prev !== c.price) flash(last, c.price > prev); }
      W.last.set(c.symbol, c.price);
      reg.className = "wc-reg " + col(c.reg && c.reg.pct);
      reg.innerHTML = c.reg ? `${arrow(c.reg.pct)} ${sg(c.reg.chg)} (${sp2(c.reg.pct)})<small>REGULAR</small>` : `<span class="wc-chip na">regular session not open yet<small></small></span>`;
      const pre = el.querySelector(".wc-pre"), pst = el.querySelector(".wc-post");
      pre.innerHTML = chip("PRE", c.pre); pre.classList.toggle("na", !c.pre);
      pst.innerHTML = chip("AFTER", c.post); pst.classList.toggle("na", !c.post);
      pre.title = "Pre-market move vs previous close"; pst.title = "After-hours move vs the regular-session close";
      el.querySelector(".wc-vol").innerHTML = `Vol <b>${vol(c.volume)}</b>` + (c.ext_volume ? ` · ext ${vol(c.ext_volume)}` : "");
      const age = el.querySelector(".wc-age"); age.textContent = "· " + ageText(c);
      el.classList.toggle("stale", c.badge !== "CLOSED" && c.age_sec > 300);
    }
    const nal = (c.alerts || []).filter(a => !a.triggered).length, ab = el.querySelector("[data-al]");
    ab.innerHTML = "🔔 ALERT" + (nal ? `<i>${nal}</i>` : "");
    const manual = !prefs().sort || prefs().sort === "manual";
    el.draggable = manual; el.querySelector(".wc-grip").classList.toggle("off", !manual);
    el.querySelectorAll("[data-mv]").forEach(x => x.disabled = !manual);
    drawSpark(el, c);
  }
  function flash(el, up) { el.classList.remove("flash-up", "flash-down"); void el.offsetWidth; el.classList.add(up ? "flash-up" : "flash-down"); }

  // ------------------------------------------------------------------ sparkline (04:00 → 20:00 ET, shaded pre/after, prev-close line)
  function setupCanvas(cv, w, h) {
    const d = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(w * d) || cv.height !== Math.round(h * d)) { cv.width = Math.round(w * d); cv.height = Math.round(h * d); }
    const g = cv.getContext("2d"); g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h); return g;
  }
  function drawSpark(el, c) {
    const cv = el.querySelector("canvas.wc-spark"); if (!cv) return;
    const w = cv.clientWidth || 270, h = cv.clientHeight || 76;
    const sig = [c.last_time, c.price, w, h, c.badge].join("|");
    if (cv._sig === sig) return; cv._sig = sig;
    const g = setupCanvas(cv, w, h), sk = c.spark;
    if (!c.has_data || !sk || !sk.pts || sk.pts.length < 2) { g.fillStyle = DIM; g.font = "10px monospace"; g.textAlign = "center"; g.fillText("waiting for data…", w / 2, h / 2); return; }
    const T = sk.total_min, X = m => 2 + (m / T) * (w - 4), pad = 8, pts = sk.pts;
    let lo = Math.min(...pts.map(p => p[1])), hi = Math.max(...pts.map(p => p[1]));
    if (c.prev_close != null) { lo = Math.min(lo, c.prev_close); hi = Math.max(hi, c.prev_close); }
    if (hi - lo < 1e-9) { hi += 0.5; lo -= 0.5; }
    const Y = p => pad + (1 - (p - lo) / (hi - lo)) * (h - 2 * pad - 9);
    g.fillStyle = `rgba(${PRE_C},.11)`; g.fillRect(X(0), 0, X(sk.open_min) - X(0), h);
    g.fillStyle = `rgba(${AFT_C},.10)`; g.fillRect(X(sk.close_min), 0, X(T) - X(sk.close_min), h);
    g.strokeStyle = "rgba(120,150,190,.18)"; g.lineWidth = 1; g.beginPath();
    [sk.open_min, sk.close_min].forEach(m => { g.moveTo(Math.round(X(m)) + .5, 0); g.lineTo(Math.round(X(m)) + .5, h - 9); }); g.stroke();
    g.font = "8px monospace"; g.textAlign = "left"; g.fillStyle = `rgba(${PRE_C},.75)`; g.fillText("PRE", X(0) + 3, h - 1);
    g.textAlign = "right"; g.fillStyle = `rgba(${AFT_C},.75)`; g.fillText("AFTER", X(T) - 3, h - 1);
    g.textAlign = "center"; g.fillStyle = "rgba(120,150,190,.55)"; g.fillText("REGULAR", (X(sk.open_min) + X(sk.close_min)) / 2, h - 1);
    const py = c.prev_close != null ? Y(c.prev_close) : null;
    if (py != null) { g.setLineDash([3, 3]); g.strokeStyle = "rgba(143,163,189,.65)"; g.beginPath(); g.moveTo(2, Math.round(py) + .5); g.lineTo(w - 2, Math.round(py) + .5); g.stroke(); g.setLineDash([]); }
    const path = () => { g.beginPath(); pts.forEach((p, i) => i ? g.lineTo(X(p[0]), Y(p[1])) : g.moveTo(X(p[0]), Y(p[1]))); };
    const up = c.price >= (c.prev_close ?? c.price), line = up ? UP : DN;
    if (py != null) {          // baseline fill between the line and previous close, green above / red below
      [[UP, 0, py], [DN, py, h]].forEach(([colr, y0, y1]) => {
        g.save(); g.beginPath(); g.rect(0, y0, w, y1 - y0); g.clip();
        path(); g.lineTo(X(pts[pts.length - 1][0]), py); g.lineTo(X(pts[0][0]), py); g.closePath();
        g.fillStyle = colr === UP ? "rgba(61,232,168,.16)" : "rgba(255,48,80,.16)"; g.fill(); g.restore();
      });
    }
    path(); g.strokeStyle = line; g.lineWidth = 1.5; g.lineJoin = "round"; g.stroke();
    const lp = pts[pts.length - 1], lx = X(lp[0]), ly = Y(lp[1]);
    g.fillStyle = line; g.shadowColor = line; g.shadowBlur = 8; g.beginPath(); g.arc(lx, ly, 2.6, 0, 7); g.fill(); g.shadowBlur = 0;
  }

  // ------------------------------------------------------------------ list view: filter, sort, header, banner
  function visible(cards) {
    const q = (prefs().q || "").trim().toUpperCase(), chipv = prefs().chip || "all";
    let list = cards.filter(c => {
      if (q && !c.symbol.includes(q)) return false;
      const p = regPct(c);
      if (chipv === "up") return p != null && p > 0;
      if (chipv === "down") return p != null && p < 0;
      if (chipv === "alert") return (c.alerts || []).some(a => !a.triggered);
      return true;
    });
    const s = SORTS[prefs().sort];
    if (s) {
      const [key, dir] = s;
      list.sort((a, b) => {
        const x = key(a), y = key(b);
        if (x == null && y == null) return 0; if (x == null) return 1; if (y == null) return -1;
        return (x < y ? -1 : x > y ? 1 : 0) * dir;
      });
    }
    return list;
  }
  function renderHeader(d) {
    const s = d.source || {}, delayed = s.delayed;
    $("#wlt-src").innerHTML = `<b>${esc(s.label || "—")}</b><em class="${delayed ? "" : "live"}" title="${esc(s.delay_note || "")}">${delayed ? "DELAYED" : "LIVE"}</em>`;
    $("#wlt-key").textContent = s.delay_note || "";
    const sel = $("#wlt-source"), opts = (d.sources || []).map(x => `<option value="${esc(x.key)}"${x.enabled ? "" : " disabled"}>${esc(x.label)}${x.delayed ? " (delayed)" : ""}${x.enabled ? "" : " — " + esc(x.reason || "not enabled")}</option>`).join("");
    if (sel.dataset.sig !== opts) { sel.innerHTML = opts; sel.dataset.sig = opts; }
    if (document.activeElement !== sel) sel.value = s.key;
    sel.title = "Market-data source. Others need their API keys in the environment: " + (d.sources || []).filter(x => x.env_keys && x.env_keys.length).map(x => x.label + ": " + x.env_keys.join(" + ")).join("; ");
    const notes = [];
    if (d.error) notes.push(`<div class="wlt-note err"><b>Data problem:</b> ${esc(d.error)}${d.cards.some(c => c.has_data) ? " (showing the last good data)" : ""}</div>`);
    if (d.session === "CLOSED" && d.day) notes.push(`<div class="wlt-note"><b>Market closed.</b> Showing the last session, ${F_DL.format(Date.parse(d.day + "T12:00:00-05:00"))}; checking for new data about every ${Math.round(d.refresh_seconds / 60)} min.</div>`);
    else if (d.session !== "CLOSED") notes.push(`<div class="wlt-note"><b>${esc((BADGE[d.session] || [d.session])[0])}.</b> Refreshing about every ${d.refresh_seconds}s while this tab is open.${d.half_day ? " Early close today: after-hours ends 17:00 ET." : ""}</div>`);
    if (d.half_day && d.session === "CLOSED") notes.push(`<div class="wlt-note warn">That session was a half day: regular session ended 13:00 ET and after-hours ran to 17:00 ET.</div>`);
    const html = notes.join(""); if ($("#wlt-banner").dataset.h !== html) { $("#wlt-banner").innerHTML = html; $("#wlt-banner").dataset.h = html; }
    tickAge();
  }
  function tickAge() {
    const d = W.data; if (!d) return;
    let t = "waiting for first data…";
    if (d.updated) { const a = Math.max(0, Math.round((Date.now() - Date.parse(d.updated)) / 1000)); t = "updated " + (a < 90 ? a + "s" : Math.round(a / 60) + " min") + " ago"; }
    const el = $("#wlt-age"); el.textContent = t; el.className = "tag " + (d.error ? "r" : "k");
  }
  function render() {
    const d = W.data; if (!d) return;
    renderHeader(d);
    const grid = $("#wlt-grid"), want = visible(d.cards), keep = new Set(d.symbols);
    [...W.cards.keys()].forEach(s => { if (!keep.has(s)) { W.cards.get(s).remove(); W.cards.delete(s); W.last.delete(s); } });
    d.cards.forEach(c => updateCard(ensureCard(c.symbol), c));
    // order + visibility (move only when needed so hover/flash state is not disturbed)
    const shownSet = new Set(want.map(c => c.symbol));
    W.cards.forEach((el, s) => { el.hidden = !shownSet.has(s); });
    let empty = grid.querySelector(".wlt-empty");
    if (want.length) { if (empty) empty.remove(); }
    else { if (!empty) { empty = document.createElement("div"); empty.className = "wlt-empty"; grid.prepend(empty); } empty.textContent = d.symbols.length ? "No tickers match this filter." : "Your watchlist is empty. Add a ticker above."; }
    want.forEach((c, i) => { const el = W.cards.get(c.symbol); if (grid.children[i] !== el) grid.insertBefore(el, grid.children[i] || null); });
    if (W.chart && !$("#wlm").hidden) chartHeader();
    if (isShown() && !W.kicked && !d.updated && !d.error) { W.kicked = true; post("/api/watchboard/refresh").catch(() => {}); }
  }

  // ------------------------------------------------------------------ controls
  function bindControls() {
    const p = prefs();
    $("#wlt-sort").value = p.sort || "manual"; $("#wlt-q").value = p.q || "";
    $$("#wlt-chips button").forEach(b => { b.classList.toggle("on", b.dataset.c === (p.chip || "all")); b.onclick = () => { savePrefs({chip: b.dataset.c}); $$("#wlt-chips button").forEach(x => x.classList.toggle("on", x === b)); render(); }; });
    $("#wlt-sort").onchange = e => { savePrefs({sort: e.target.value}); render(); };
    $("#wlt-q").oninput = e => { savePrefs({q: e.target.value}); render(); };
    const add = async () => {
      const inp = $("#wlt-add"), s = inp.value.trim().toUpperCase(); if (!s) return;
      try { await post("/api/watchboard/symbols", {symbol: s}); inp.value = ""; toast(s + " added"); await kick(); setTimeout(kick, 2500); } catch (e) { toast(e.message, "err"); }
    };
    $("#wlt-add-b").onclick = add; $("#wlt-add").onkeydown = e => { if (e.key === "Enter") add(); };
    $("#wlt-refresh").onclick = async () => { const b = $("#wlt-refresh"); b.disabled = true; try { W.data = await post("/api/watchboard/refresh"); render(); } catch (e) { toast(e.message, "err"); } b.disabled = false; };
    $("#wlt-source").onchange = async e => {
      try { W.data = await post("/api/watchboard/source", {source: e.target.value}); toast("Data source: " + W.data.source.label); render(); await post("/api/watchboard/refresh").then(r => { W.data = r; render(); }); }
      catch (x) { toast(x.message, "err"); e.target.value = W.data.source.key; }
    };
  }

  // ------------------------------------------------------------------ alerts + ticket
  function openAlert(sym) {
    const c = (W.data.cards || []).find(x => x.symbol === sym) || {}, px = c.price;
    const list = () => (c.alerts || []).map(a => `<li><span>${a.dir === "above" ? "▲ above" : "▼ below"} <b>${n2(a.level, pxd(a.level))}</b> ${a.triggered ? `<small class="g">fired at ${n2(a.triggered_price)}</small>` : ""}</span><button data-del="${a.id}" title="Remove this alert">✕</button></li>`).join("");
    const q = px ? [-0.05, -0.02, 0.02, 0.05].map(p => `<button class="btn sm" data-q="${(px * (1 + p)).toFixed(pxd(px))}">${p > 0 ? "+" : ""}${p * 100}%</button>`).join("") : "";
    confirmDlg("PRICE ALERT · " + sym, `<div class="wl-al"><p>Alert me when <b>${esc(sym)}</b> crosses a price. ${px ? `Last price <b>${n2(px, pxd(px))}</b>; direction is picked automatically.` : "No price yet."}<br><small>Uses the same alert pipeline as the desk: feed, journal, mute and phone push.</small></p>
      <input id="wl-lvl" type="number" step="0.01" min="0" placeholder="price" value="${px ? (px * 1.02).toFixed(pxd(px)) : ""}"><div class="qk">${q}</div>${list() ? `<ul>${list()}</ul>` : ""}</div>`,
      async () => {
        const v = parseFloat($("#wl-lvl").value);
        if (!(v > 0)) { toast("Enter a price above zero", "warn"); return; }
        const r = await post("/api/watchboard/alerts", {symbol: sym, level: v});
        toast(`Alert set: ${sym} ${r.alert.dir} ${n2(r.alert.level, pxd(r.alert.level))}`); await kick();
      }, "SET ALERT");
    const body = $("#dlg-b");
    body.onclick = async e => {
      const q2 = e.target.closest("[data-q]"); if (q2) { $("#wl-lvl").value = q2.dataset.q; return; }
      const del = e.target.closest("[data-del]");
      if (del) { try { await post("/api/watchboard/alerts/" + del.dataset.del, null, "DELETE"); toast("Alert removed"); $("#dlg").classList.remove("on"); await kick(); } catch (x) { toast(x.message, "err"); } }
    };
    setTimeout(() => $("#wl-lvl") && $("#wl-lvl").focus(), 30);
  }
  function toTicket(sym) {
    closeChart();
    const tab = $('.tabs a[data-v="desk"]'); if (tab) tab.click();
    $("#o-tk").value = sym; $("#o-stop").value = ""; $("#o-tgt").value = "";
    if (typeof preview === "function") preview();
    if (typeof lightTicket === "function") lightTicket();
    toast(sym + " loaded into the order ticket");
  }

  // ------------------------------------------------------------------ big chart
  const C = {sym: null, range: "1D", data: null, type: "line", vwap: true, hover: -1, token: 0, timer: null, lay: null, raf: 0};
  W.chart = C;
  function openChart(sym) {
    C.sym = sym; C.data = null; C.hover = -1;
    $("#wlm").hidden = false; document.body.classList.add("wlm-open");
    const p = prefs(); C.type = p.ctype || "line"; C.vwap = p.cvwap !== false;
    $("#wlm-type").textContent = C.type === "line" ? "LINE" : "CANDLES"; $("#wlm-vwap").classList.toggle("on", C.vwap);
    chartHeader(); loadChart(C.range = "1D");
    clearInterval(C.timer); C.timer = setInterval(() => { if (!$("#wlm").hidden && C.range === "1D") loadChart("1D", true); }, 20000);
    $("#wlm-x").focus();
  }
  function closeChart() { $("#wlm").hidden = true; document.body.classList.remove("wlm-open"); clearInterval(C.timer); C.sym = null; }
  function chartHeader() {
    const c = (W.data && W.data.cards || []).find(x => x.symbol === C.sym); if (!c) return;
    $("#wlm-sym").textContent = c.symbol;
    const bd = BADGE[c.badge] || BADGE.CLOSED; const b = $("#wlm-badge"); b.textContent = bd[0]; b.className = "wlm-badge wc-badge " + bd[1]; b.title = bd[2];
    $("#wlm-last").textContent = c.has_data ? n2(c.price, pxd(c.price)) : "—";
    const d = C.data, ch = $("#wlm-chg");
    if (d && d.pct != null) { ch.className = col(d.pct); ch.textContent = `${arrow(d.pct)} ${sg(d.chg)} (${sp2(d.pct)}) ${d.range === "1D" ? "vs prev close" : "over " + d.range}`; }
    else if (c.reg) { ch.className = col(c.reg.pct); ch.textContent = `${arrow(c.reg.pct)} ${sg(c.reg.chg)} (${sp2(c.reg.pct)}) regular`; }
  }
  async function loadChart(rng, quiet) {
    const tok = ++C.token; C.range = rng;
    $$("#wlm-rng button").forEach(b => b.classList.toggle("on", b.dataset.r === rng));
    if (!quiet) { $("#wlm-msg").textContent = "loading " + rng + "…"; }
    try {
      const d = await api(`/api/watchboard/chart/${encodeURIComponent(C.sym)}?range=${rng}`);
      if (tok !== C.token) return; C.data = d; $("#wlm-msg").textContent = d.bars.length ? "" : "No bars for this range."; chartHeader(); drawChart(); chartFooter();
    } catch (e) { if (tok !== C.token) return; $("#wlm-msg").textContent = "Chart unavailable: " + e.message; C.data = null; drawChart(); }
  }
  function chartFooter() {
    const d = C.data, s = (W.data && W.data.source) || {}; if (!d) return;
    const step = d.range === "1D" ? "5-min bars" : d.range === "5D" ? "15-min bars" : d.range === "1M" ? "30-min bars" : "daily bars";
    const vw = d.vwap && C.vwap ? `<span><b style="color:#e8e060">━</b> ${esc(d.vwap_label || "VWAP")}</span>` : "";
    $("#wlm-f").innerHTML = `<span>Source <b>${esc(s.label || "")}</b> <span class="am">${s.delayed ? "DELAYED" : "LIVE"}</span></span><span>${step}${d.extended ? " incl. pre/after-hours" : ""}</span>${vw}` +
      (d.range === "1D" ? `<span><b style="color:rgb(${PRE_C})">▮</b> pre-market <b style="color:rgb(${AFT_C})">▮</b> after-hours · dashed = previous close</span>` : "") +
      `<span>Times in ET · hover for detail · keys 1–5 switch range · Esc closes</span>`;
  }
  const nice = (lo, hi, n) => {
    const span = (hi - lo) / n, mag = Math.pow(10, Math.floor(Math.log10(span))), r = span / mag, step = (r < 1.5 ? 1 : r < 3.5 ? 2 : r < 7.5 ? 5 : 10) * mag, out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(v);
    return out;
  };
  function drawChart() {
    const cv = $("#wlm-cv"), body = $("#wlm-body"); const d = C.data;
    const w = body.clientWidth - 20, h = Math.max(380, Math.min(560, Math.round(innerHeight * 0.64)));
    cv.style.width = w + "px"; cv.style.height = h + "px";
    const g = setupCanvas(cv, w, h);
    if (!d || !d.bars.length) return;
    const bars = d.bars, n = bars.length, L = 8, R = 68, T = 12, B = 26, vh = Math.round((h - T - B) * 0.2), gap = 8, ph = h - T - B - vh - gap, vy = T + ph + gap, pw = w - L - R;
    const tb = d.bounds, span = tb ? tb.end - tb.start : 0;
    const X = i => tb ? L + (bars[i][0] - tb.start) / span * pw : L + (i + .5) / n * pw;
    const XT = ms => L + (ms - tb.start) / span * pw;
    const bw = tb ? Math.max(1.5, 300000 / span * pw * .8) : Math.max(1, pw / n * .7);
    let lo = Infinity, hi = -Infinity;
    bars.forEach((b, i) => { lo = Math.min(lo, b[3]); hi = Math.max(hi, b[2]); });
    if (d.prev_close != null && tb) { lo = Math.min(lo, d.prev_close); hi = Math.max(hi, d.prev_close); }
    const showV = C.vwap && d.vwap; if (showV) d.vwap.forEach(v => { if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
    const pd = (hi - lo || hi * .01) * .07; lo -= pd; hi += pd;
    const Y = p => T + (1 - (p - lo) / (hi - lo)) * ph;
    let vmax = 0; bars.forEach(b => vmax = Math.max(vmax, b[5] || 0)); vmax = vmax || 1;
    const VY = v => vy + vh - (v / vmax) * vh * .95;
    C.lay = {L, R, T, B, pw, ph, vy, vh, w, h, X, bw, tb, n, bars, span};
    // session shading
    g.fillStyle = "rgba(53,214,255,.02)"; g.fillRect(L, T, pw, ph + gap + vh);
    if (tb) {
      g.fillStyle = `rgba(${PRE_C},.10)`; g.fillRect(L, T, XT(tb.open) - L, ph + gap + vh);
      g.fillStyle = `rgba(${AFT_C},.09)`; g.fillRect(XT(tb.close), T, L + pw - XT(tb.close), ph + gap + vh);
      g.font = "9px monospace"; g.textAlign = "left"; g.fillStyle = `rgba(${PRE_C},.8)`; g.fillText("PRE-MARKET", L + 6, T + 12);
      g.textAlign = "right"; g.fillStyle = `rgba(${AFT_C},.8)`; g.fillText("AFTER-HOURS", L + pw - 6, T + 12);
      g.textAlign = "center"; g.fillStyle = "rgba(120,150,190,.5)"; g.fillText("REGULAR SESSION", (XT(tb.open) + XT(tb.close)) / 2, T + 12);
      g.strokeStyle = "rgba(120,150,190,.25)"; g.beginPath(); [tb.open, tb.close].forEach(m => { g.moveTo(Math.round(XT(m)) + .5, T); g.lineTo(Math.round(XT(m)) + .5, vy + vh); }); g.stroke();
    } else {
      let i = 0;
      while (i < n) { if (bars[i][6] === 1) { i++; continue; } let j = i; while (j < n && bars[j][6] !== 1) j++; const x0 = X(i) - pw / n / 2, x1 = X(j - 1) + pw / n / 2;
        g.fillStyle = bars[i][6] === 0 ? `rgba(${PRE_C},.10)` : `rgba(${AFT_C},.09)`; g.fillRect(x0, T, x1 - x0, ph + gap + vh); i = j; }
    }
    // grid + y labels
    g.font = "10px monospace"; g.textAlign = "left"; g.strokeStyle = "rgba(120,150,190,.12)"; g.fillStyle = DIM;
    nice(lo, hi, 6).forEach(v => { const y = Math.round(Y(v)) + .5; g.beginPath(); g.moveTo(L, y); g.lineTo(L + pw, y); g.stroke(); g.fillText(n2(v, pxd(v)), L + pw + 6, y + 3); });
    // x labels + day separators
    g.textAlign = "center"; g.fillStyle = DIM;
    const xlabs = [];
    if (tb) { for (let ms = tb.start; ms <= tb.end + 1; ms += 7200000) xlabs.push([XT(ms), etT(ms)]); }
    else {
      let prevKey = "", lastX = -99; const ym = d.range === "6M" || d.range === "1Y";
      bars.forEach((b, i) => {
        const key = ym ? etKey(b[0]).slice(0, 7) : etKey(b[0]);
        if (key !== prevKey) { prevKey = key;
          if (!ym || true) { g.strokeStyle = "rgba(120,150,190,.10)"; g.beginPath(); g.moveTo(Math.round(X(i)) + .5, T); g.lineTo(Math.round(X(i)) + .5, vy + vh); g.stroke(); }
          const lab = ym ? F_M.format(b[0]) + (F_M.format(b[0]) === "Jan" ? " ’" + F_Y.format(b[0]) : "") : (d.range === "5D" ? etW(b[0]) + " " + etD(b[0]) : etD(b[0]));
          if (X(i) - lastX > (ym ? 40 : d.range === "5D" ? 70 : 44)) { xlabs.push([X(i) + (d.range === "5D" ? pw / n * 6 : 0), lab]); lastX = X(i); } }
      });
    }
    xlabs.forEach(([x, t]) => { if (x >= L && x <= L + pw + 2) g.fillText(t, Math.min(Math.max(x, L + 14), L + pw - 14), h - 8); });
    // previous close (intraday)
    if (tb && d.prev_close != null) {
      const y = Math.round(Y(d.prev_close)) + .5; g.setLineDash([5, 4]); g.strokeStyle = "rgba(143,163,189,.7)"; g.beginPath(); g.moveTo(L, y); g.lineTo(L + pw, y); g.stroke(); g.setLineDash([]);
      g.textAlign = "left"; g.fillStyle = "#8fa3bd"; g.fillText("PREV " + n2(d.prev_close, pxd(d.prev_close)), L + 6, y - 4);
    }
    // price
    const ref = d.first ?? bars[0][4], lastC = bars[n - 1][4], upAll = lastC >= ref, lc = upAll ? UP : DN;
    if (C.type === "candles") {
      bars.forEach((b, i) => { const x = X(i), up = b[4] >= b[1], c = up ? UP : DN; g.strokeStyle = c; g.fillStyle = c; g.lineWidth = 1;
        g.beginPath(); g.moveTo(Math.round(x) + .5, Y(b[2])); g.lineTo(Math.round(x) + .5, Y(b[3])); g.stroke();
        const y0 = Y(Math.max(b[1], b[4])), y1 = Y(Math.min(b[1], b[4])); g.fillRect(x - Math.max(bw / 2, .6), y0, Math.max(bw, 1.2), Math.max(1, y1 - y0)); });
    } else {
      const path = () => { g.beginPath(); bars.forEach((b, i) => i ? g.lineTo(X(i), Y(b[4])) : g.moveTo(X(i), Y(b[4]))); };
      const grd = g.createLinearGradient(0, T, 0, T + ph); grd.addColorStop(0, upAll ? "rgba(61,232,168,.22)" : "rgba(255,48,80,.22)"); grd.addColorStop(1, "rgba(0,0,0,0)");
      path(); g.lineTo(X(n - 1), T + ph); g.lineTo(X(0), T + ph); g.closePath(); g.fillStyle = grd; g.fill();
      path(); g.strokeStyle = lc; g.lineWidth = 1.6; g.lineJoin = "round"; g.stroke();
    }
    // VWAP
    if (showV) { g.beginPath(); let st = false; d.vwap.forEach((v, i) => { if (v == null) { st = false; return; } st ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v)); st = true; }); g.strokeStyle = "#e8e060"; g.lineWidth = 1.2; g.setLineDash([]); g.stroke(); }
    // volume
    bars.forEach((b, i) => { const up = b[4] >= b[1]; g.fillStyle = up ? "rgba(61,232,168,.5)" : "rgba(255,48,80,.5)"; const x = X(i) - bw / 2, y = VY(b[5] || 0); g.fillRect(x, y, Math.max(bw, 1), vy + vh - y); });
    g.fillStyle = DIM; g.textAlign = "left"; g.fillText("VOL " + vol(vmax), L + pw + 6, vy + 10);
    // last price tag
    const ly = Y(lastC); g.fillStyle = lc; g.fillRect(L + pw + 1, ly - 8, R - 3, 16); g.fillStyle = "#04120c"; g.font = "bold 10px monospace"; g.textAlign = "left"; g.fillText(n2(lastC, pxd(lastC)), L + pw + 5, ly + 3.5);
    // hover
    if (C.hover >= 0 && C.hover < n) {
      const b = bars[C.hover], x = X(C.hover), y = Y(b[4]);
      g.strokeStyle = "rgba(200,220,255,.45)"; g.lineWidth = 1; g.setLineDash([3, 3]); g.beginPath();
      g.moveTo(Math.round(x) + .5, T); g.lineTo(Math.round(x) + .5, vy + vh); g.moveTo(L, Math.round(y) + .5); g.lineTo(L + pw, Math.round(y) + .5); g.stroke(); g.setLineDash([]);
      g.fillStyle = "#e6f0ff"; g.beginPath(); g.arc(x, y, 3.5, 0, 7); g.fill();
      g.fillStyle = "#1c2b44"; g.fillRect(L + pw + 1, y - 8, R - 3, 16); g.fillStyle = "#e6f0ff"; g.font = "bold 10px monospace"; g.fillText(n2(b[4], pxd(b[4])), L + pw + 5, y + 3.5);
      showTip(b, d, x, y);
    } else $("#wlm-tip").hidden = true;
  }
  function showTip(b, d, x, y) {
    const tip = $("#wlm-tip"), sess = ["PRE-MARKET", "REGULAR", "AFTER-HOURS"][b[6]] || "";
    const when = (d.range === "1D" ? "" : F_DL.format(b[0]) + (d.range === "6M" || d.range === "1Y" ? "" : " ")) + (d.range === "6M" || d.range === "1Y" ? "" : etT(b[0]) + " ET");
    const ref = d.range === "1D" ? d.prev_close : null, vs = ref ? ((b[4] / ref - 1) * 100) : null;
    const i = d.bars.indexOf(b), vw = d.vwap && d.vwap[i] != null ? d.vwap[i] : null;
    tip.innerHTML = `<b>${esc(when)}</b> <span class="d">${sess}</span><br>O ${n2(b[1], pxd(b[1]))}  H ${n2(b[2], pxd(b[2]))}  L ${n2(b[3], pxd(b[3]))}  <b>C ${n2(b[4], pxd(b[4]))}</b><br>` +
      `<span class="d">Vol</span> ${vol(b[5])}` + (vw != null && C.vwap ? `  <span class="d">VWAP</span> ${n2(vw, pxd(vw))}` : "") + (vs != null ? `  <span class="${col(vs)}">${vs >= 0 ? "+" : "−"}${Math.abs(vs).toFixed(2)}% vs prev close</span>` : "");
    tip.hidden = false;
    const bw = $("#wlm-body").clientWidth, tw = tip.offsetWidth, th = tip.offsetHeight;
    let left = x + 22; if (left + tw > bw - 70) left = x - tw - 22; tip.style.left = Math.max(6, left) + "px";
    tip.style.top = Math.max(6, Math.min(y - th / 2, C.lay.ph - th)) + "px";
  }
  function onMove(e) {
    const L = C.lay, d = C.data; if (!L || !d || !d.bars.length) return;
    const r = e.currentTarget.getBoundingClientRect(), mx = e.clientX - r.left;
    let i;
    if (L.tb) {
      const ms = L.tb.start + (mx - L.L) / L.pw * L.span; let a = 0, b = L.n - 1;
      while (a < b) { const m = (a + b) >> 1; if (L.bars[m][0] < ms) a = m + 1; else b = m; }
      i = a > 0 && Math.abs(L.bars[a - 1][0] - ms) < Math.abs(L.bars[a][0] - ms) ? a - 1 : a;
      if (ms < L.tb.start || ms > L.tb.end) i = -1;
    } else i = Math.max(0, Math.min(L.n - 1, Math.floor((mx - L.L) / L.pw * L.n)));
    if (mx < L.L || mx > L.L + L.pw) i = -1;
    if (i !== C.hover) { C.hover = i; cancelAnimationFrame(C.raf); C.raf = requestAnimationFrame(drawChart); }
  }
  function bindChart() {
    const cv = $("#wlm-cv");
    cv.addEventListener("mousemove", onMove);
    cv.addEventListener("mouseleave", () => { C.hover = -1; drawChart(); });
    $$("#wlm-rng button").forEach(b => b.onclick = () => loadChart(b.dataset.r));
    $("#wlm-type").onclick = () => { C.type = C.type === "line" ? "candles" : "line"; $("#wlm-type").textContent = C.type === "line" ? "LINE" : "CANDLES"; savePrefs({ctype: C.type}); drawChart(); };
    $("#wlm-vwap").onclick = () => { C.vwap = !C.vwap; $("#wlm-vwap").classList.toggle("on", C.vwap); savePrefs({cvwap: C.vwap}); drawChart(); chartFooter(); };
    $("#wlm-x").onclick = closeChart;
    $("#wlm").addEventListener("mousedown", e => { if (e.target.id === "wlm") closeChart(); });
    document.addEventListener("keydown", e => {
      if ($("#wlm").hidden) return;
      if (e.key === "Escape") { e.preventDefault(); closeChart(); return; }
      const i = "12345".indexOf(e.key); if (i >= 0 && !e.target.closest("input,select,textarea")) loadChart(["1D", "5D", "1M", "6M", "1Y"][i]);
    });
    window.addEventListener("resize", () => { if (!$("#wlm").hidden) drawChart(); if (isShown()) $$("#wlt-grid canvas").forEach(c => c._sig = ""), render(); });
  }

  // ------------------------------------------------------------------ lifecycle
  function onState(S) {
    if (!S || !S.watchboard) return;
    W.data = S.watchboard;
    if (isShown() || !$("#wlm").hidden) render();
  }
  function onShow() { if (W.data) { $$("#wlt-grid canvas").forEach(c => c._sig = ""); render(); } ping(); }
  function ping() { post("/api/watchboard/viewing").catch(() => {}); }
  bindControls(); bindChart();
  setInterval(() => { if (isShown() || !$("#wlm").hidden) ping(); }, 30000);
  setInterval(() => { if (isShown()) tickAge(); }, 1000);
  return {onState, onShow, openChart, openAlert, toTicket, state: W};
})();
