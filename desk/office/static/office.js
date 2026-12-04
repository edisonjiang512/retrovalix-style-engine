// Fund Office UI. Plain JS: server-sent events push the full desk state; actions are JSON POSTs.
"use strict";
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const n2 = (x, d = 2) => x == null || isNaN(x) ? "—" : Number(x).toLocaleString("en-US", {minimumFractionDigits: d, maximumFractionDigits: d});
const usd = (x, d = 2) => x == null ? "—" : (x < 0 ? "-$" : "$") + n2(Math.abs(x), d);
const sgnusd = x => x == null ? "—" : (x >= 0 ? "+" : "-") + "$" + n2(Math.abs(x));
const pct = (x, d = 2) => x == null || isNaN(x) ? "—" : (x * 100).toFixed(d) + "%";
const spct = (x, d = 2) => x == null || isNaN(x) ? "—" : (x >= 0 ? "+" : "") + (x * 100).toFixed(d) + "%";
const cls = x => x == null ? "" : x > 0 ? "g" : x < 0 ? "r" : "";
const hm = iso => iso ? iso.slice(11, 16) : "—";
async function api(path, opt = {}) {
  const o = {method: opt.method || (opt.body ? "POST" : "GET"), headers: {"Content-Type": "application/json"}};
  if (opt.body) o.body = JSON.stringify(opt.body);
  const r = await fetch(path, o);
  let j = null; try { j = await r.json(); } catch (e) {}
  if (!r.ok && !opt.raw) throw new Error((j && (j.detail || j.error)) || r.statusText);
  return opt.raw ? {status: r.status, ok: r.ok, data: j} : j;
}
let S = null;                      // latest state
let side = "buy";
let selectedTk = "SOXL";
const UI_KEY = "office.ui";
const UI_DEFAULT_COLLAPSED = {chart: true, danger: true, telegram: true, recent: true};

function loadUI() {
  try { return Object.assign({collapsed: {}}, JSON.parse(localStorage.getItem(UI_KEY) || "{}")); }
  catch (e) { return {collapsed: {}}; }
}
function saveUI(patch) {
  const u = loadUI();
  if (patch.collapsed) u.collapsed = Object.assign({}, u.collapsed, patch.collapsed);
  Object.keys(patch).forEach(k => { if (k !== "collapsed") u[k] = patch[k]; });
  try { localStorage.setItem(UI_KEY, JSON.stringify(u)); } catch (e) {}
}
function collapsedOf(id) {
  const c = (loadUI().collapsed || {});
  return (id in c) ? !!c[id] : !!UI_DEFAULT_COLLAPSED[id];
}
function setCollapsed(id, on) {
  saveUI({collapsed: {[id]: !!on}});
  applySec(id, !!on);
}
function applySec(id, on) {
  const el = document.querySelector(`[data-sec="${id}"]`);
  if (!el) return;
  el.classList.toggle("collapsed", on);
  const tog = el.querySelector(":scope > .zh .zh-tog, :scope > .zh-sub .zh-tog");
  if (tog) tog.setAttribute("aria-expanded", String(!on));
  if (!on && id === "signal") requestAnimationFrame(() => { try { drawLiveSphere(); drawShellWires(); } catch (e) {} });
  if (!on && id === "chart") setTimeout(() => { if (S && S.strategy) try { drawChart(S.strategy.chart); } catch (e) {} }, 40);
}
function openSection(id) { if (collapsedOf(id)) setCollapsed(id, false); }
function bindSections() {
  $$("[data-sec]").forEach(sec => {
    const id = sec.dataset.sec;
    applySec(id, collapsedOf(id));
    const head = sec.querySelector(":scope > .zh");
    if (!head || head.dataset.bound) return;
    head.dataset.bound = "1";
    head.addEventListener("click", e => {
      if (e.target.closest("a, input, select, textarea, button.btn, #al-set-b")) return;
      setCollapsed(id, !sec.classList.contains("collapsed"));
    });
  });
}
function toast(text, kind) {
  const box = $("#toasts"); if (!box || !text) return;
  const n = document.createElement("div");
  n.className = "toast " + (kind && kind !== "ok" ? kind : "");
  n.textContent = text;
  box.appendChild(n);
  setTimeout(() => n.classList.add("out"), 2800);
  setTimeout(() => n.remove(), 3400);
}
function showTip(el, text) {
  const tip = $("#tip"); if (!tip || !text) return;
  tip.hidden = false; tip.textContent = text;
  const r = el.getBoundingClientRect(), w = Math.min(320, tip.offsetWidth || 320), h = tip.offsetHeight || 80;
  let x = r.right + 10, y = r.top;
  if (x + w > innerWidth - 8) x = Math.max(8, r.left - w - 10);
  if (y + h > innerHeight - 8) y = Math.max(8, innerHeight - h - 8);
  tip.style.left = x + "px"; tip.style.top = y + "px";
}
function hideTip() { const tip = $("#tip"); if (tip) tip.hidden = true; }
function bindTips(root) {
  $$((root ? root + " " : "") + "[data-tip]").forEach(el => {
    el.onmouseenter = () => showTip(el, el.dataset.tip);
    el.onmouseleave = hideTip;
    el.onfocus = () => showTip(el, el.dataset.tip);
    el.onblur = hideTip;
  });
}
function flashEl(el, nextTxt, prevTxt) {
  if (!el || prevTxt == null || nextTxt === prevTxt || !render.once) return;
  const num = s => parseFloat(String(s).replace(/[^0-9.-]/g, ""));
  const a = num(nextTxt), b = num(prevTxt);
  const up = isNaN(a) || isNaN(b) ? true : a > b;
  el.classList.remove("flash-up", "flash-down");
  void el.offsetWidth;
  el.classList.add(up ? "flash-up" : "flash-down");
}
function setTradeMore(on) {
  const extra = $("#o-extra"), b = $("#o-more");
  if (!extra) return;
  extra.hidden = !on;
  if (b) { b.setAttribute("aria-expanded", String(!!on)); b.textContent = on ? "Hide stop, target and note" : "Show stop, target and note"; }
}
function syncTradeMore() {
  if (["#o-stop", "#o-tgt", "#o-note"].some(id => $(id) && String($(id).value || "").trim())) setTradeMore(true);
}
function lightTicket() {
  openSection("trade");
  const el = $("#p-ticket"); if (!el) return;
  el.classList.remove("lit"); void el.offsetWidth; el.classList.add("lit");
  setTimeout(() => el.classList.remove("lit"), 1200);
  el.scrollIntoView({behavior: "smooth", block: "start"});
}

// ------------------------------------------------------------------ tabs
$$(".tabs a").forEach(a => a.onclick = () => {
  $$(".tabs a").forEach(x => x.classList.toggle("on", x === a));
  $$(".view").forEach(v => v.classList.toggle("on", v.id === "v-" + a.dataset.v));
  if (a.dataset.v === "journal") loadJournal();
  if (a.dataset.v === "lab") initLab();
  if (a.dataset.v === "replay" && !$("#rp").src) $("#rp").src = $("#rp").dataset.src;
  if (a.dataset.v === "watchlist" && window.WL) window.WL.onShow();
  location.hash = a.dataset.v;
});
if (location.hash.length > 1) { const a = $(`.tabs a[data-v="${location.hash.slice(1)}"]`); if (a) setTimeout(() => a.click(), 0); }

// ------------------------------------------------------------------ clock
setInterval(() => {
  const t = new Date().toLocaleTimeString("en-US", {timeZone: "America/New_York", hour12: false});
  $("#clock").innerHTML = t + "<small>NEW YORK · ET</small>";
}, 1000);

// ------------------------------------------------------------------ state stream
function connect() {
  const es = new EventSource("/api/stream");
  es.addEventListener("state", e => { S = JSON.parse(e.data); render(); });
  es.onerror = () => { $("#dtag").innerHTML = "<b style='color:var(--r)'>OFFICE SERVER NOT REACHABLE</b> retrying…"; };
}
connect();
$("#b-refresh").onclick = async () => { $("#b-refresh").disabled = true; try { await api("/api/tick", {body: {strategy: true}}); } catch (e) { alert(e.message); } $("#b-refresh").disabled = false; };

function render() {
  renderHeader(); renderWatch(); renderStrategy(); renderPortfolio(); renderAlerts(); renderTelegram(); renderActivity();
  if (window.WL) window.WL.onState(S);
  if (!render.once) { render.once = true; preview(); }
}

function fmtOpen(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-US", {timeZone: "America/New_York", weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false}) + " ET";
}

function renderHeader() {
  const a = S.account, c = S.clock || {};
  const prevNav = $("#h-nav").textContent, prevDay = $("#h-day").textContent, prevDd = $("#h-dd").textContent, prevExp = $("#h-exp").textContent;
  $("#h-nav").textContent = usd(a.nav);
  $("#h-day").innerHTML = `<span class="${cls(a.day_pnl)}">${sgnusd(a.day_pnl)} <small style="display:inline;font-size:10px">${spct(a.day_pnl_pct)}</small></span>`;
  $("#h-dd").innerHTML = `<span class="${a.drawdown >= S.fund.dd_review ? "r" : a.drawdown > 0.01 ? "a" : ""}">${pct(a.drawdown)}</span>`;
  $("#h-exp").textContent = pct(a.exposure_pct, 1);
  $("#h-preset").textContent = S.preset;
  flashEl($("#h-nav"), $("#h-nav").textContent, prevNav);
  flashEl($("#h-day"), $("#h-day").textContent, prevDay);
  flashEl($("#h-dd"), $("#h-dd").textContent, prevDd);
  flashEl($("#h-exp"), $("#h-exp").textContent, prevExp);
  const m = $("#mkt");
  if (c.is_open) { m.className = "mkt open"; m.textContent = `OPEN${c.window ? " · " + c.window.replaceAll("_", " ").toUpperCase() : ""}`; m.title = `Closes ${hm(c.close)}${c.half_day ? " (half day)" : ""}`; }
  else if (c.status) { m.className = "mkt " + (c.status === "CLOSED" ? "closed" : "ext"); m.textContent = c.status === "CLOSED" ? "CLOSED" : c.status.replaceAll("_", " "); m.title = `Next open ${fmtOpen(c.next_open)}`; }
  const d = S.data;
  const age = d.age_sec == null ? "no data yet" : d.age_sec < 90 ? `updated ${d.age_sec}s ago` : `updated ${Math.round(d.age_sec / 60)} min ago`;
  $("#dtag").innerHTML = `DATA <b>${esc(d.provider)}</b> · ${age}` + (d.status !== "ok" ? ` · <b style="color:var(--r)">${esc(d.status)}</b>` : "") + (d.loop_error ? ` · <b style="color:var(--r)">${esc(d.loop_error)}</b>` : "");
  const k = $("#b-kill");
  k.classList.toggle("on", S.kill); k.textContent = S.kill ? "KILL SWITCH ON · RELEASE" : "KILL SWITCH";
  const dang = $("#p-danger");
  if (dang) {
    dang.classList.toggle("armed", !!S.kill);
    if (S.kill) openSection("danger");
  }
  // marquee
  const items = S.watchlist.filter(q => q.price != null).map(q => `<b>${esc(q.symbol)}</b> ${n2(q.display_price ?? q.price)} ${q.chg_pct >= 0 ? "<em>▲ " + spct(q.chg_pct) + "</em>" : "<u>▼ " + spct(q.chg_pct) + "</u>"}`);
  const al = S.alerts.feed.slice(0, 6).map(x => `<s>${esc(x.time.slice(11))} ${esc(x.ticker)}</s> ${esc(x.rule)}`);
  const html = [...items, ...al].join(" &nbsp;·&nbsp; ") + " &nbsp;·&nbsp; ";
  if ($("#mq").dataset.h !== html) { $("#mq").dataset.h = html; $("#mq").innerHTML = html + html; }
}

// ------------------------------------------------------------------ watchlist
function renderWatch() {
  const c = S.clock || {};
  $("#wl-banner").innerHTML = c.is_open
    ? `<div class="banner ok">MARKET OPEN<small>Regular session · ${(c.window || "").replaceAll("_", " ")} · closes ${hm(c.close)}${c.half_day ? " · half day" : ""}. Quotes are delayed. This zone is for looking — place orders in Trade.</small></div>`
    : `<div class="banner">MARKET CLOSED<small>Showing the last regular-session close. Next open: ${fmtOpen(c.next_open)}${c.status && c.status !== "CLOSED" ? " · now " + c.status.toLowerCase() + " (extended-hours price shown small)" : ""}</small></div>`;
  $("#wl").innerHTML = S.watchlist.map(q => {
    if (q.price == null) return `<tr data-s="${esc(q.symbol)}"><td class="sym">${esc(q.symbol)}</td><td colspan="4" class="mut">waiting for quote…</td><td class="x" data-x="${esc(q.symbol)}">✕</td></tr>`;
    const p = q.display_price ?? q.price, vw = q.vwap ? p / q.vwap - 1 : null, m5 = q.price_5m_ago && q.session === "regular" ? q.price / q.price_5m_ago - 1 : null;
    const age = q.age_sec != null && c.is_open ? (q.age_sec < 120 ? `${q.age_sec}s` : `${Math.round(q.age_sec / 60)}m`) + " old" : q.session;
    return `<tr data-s="${esc(q.symbol)}"><td class="sym">${esc(q.symbol)}<small>${esc(age)}</small></td>
      <td><b>${n2(p)}</b>${q.ext_price ? `<small class="a">ext ${n2(q.ext_price)}</small>` : `<small>${q.prev_close ? "pc " + n2(q.prev_close) : ""}</small>`}</td>
      <td class="${cls(q.chg_pct)}">${spct(q.chg_pct)}<small>${q.chg != null ? (q.chg >= 0 ? "+" : "") + n2(q.chg) : ""}</small></td>
      <td class="${cls(vw)}">${q.vwap ? n2(q.vwap) : "—"}<small>${vw != null ? spct(vw) : ""}</small></td>
      <td class="${cls(m5)}">${m5 != null ? spct(m5) : "—"}</td><td class="x" data-x="${esc(q.symbol)}" title="remove">✕</td></tr>`;
  }).join("");
  const prevPx = renderWatch.prev || {};
  const nextPx = {};
  $$("#wl tr").forEach(tr => {
    const sym = tr.dataset.s;
    tr.classList.toggle("sel", sym === selectedTk);
    const lastCell = tr.querySelector("td:nth-child(2) b");
    const chgCell = tr.querySelector("td:nth-child(3)");
    const px = lastCell ? lastCell.textContent : "";
    nextPx[sym] = px;
    if (prevPx[sym] && px && px !== prevPx[sym]) {
      flashEl(lastCell, px, prevPx[sym]);
      if (chgCell) flashEl(chgCell, px, prevPx[sym]);
    }
    tr.onclick = e => {
      if (e.target.dataset.x) { api("/api/watchlist/" + encodeURIComponent(e.target.dataset.x), {method: "DELETE"}); return; }
      selectedTk = sym;
      $$("#wl tr").forEach(r => r.classList.toggle("sel", r.dataset.s === selectedTk));
      $("#o-tk").value = sym; $("#o-stop").value = ""; $("#o-tgt").value = ""; preview();
      lightTicket();
    };
  });
  renderWatch.prev = nextPx;
  $("#wl-tag").textContent = `DELAYED · ${S.data.poll_seconds}s POLL`;
}
async function addWatch() {
  const s = $("#wl-add").value.trim(); if (!s) return;
  try { await api("/api/watchlist", {body: {symbol: s}}); $("#wl-add").value = ""; } catch (e) { alert(e.message); }
}
$("#wl-add-b").onclick = addWatch; $("#wl-add").onkeydown = e => { if (e.key === "Enter") addWatch(); };

// ------------------------------------------------------------------ strategy + signal shell
const SH_COL = {bg:"#060a12",txt:"#d3e2f1",dim:"#6b7f95",dim2:"#44566b",g:"#3de8a8",r:"#ff3050",a:"#f0b020",y:"#e8e060",b:"#4a8cf0",c:"#35d6ff",v:"#a58bf5",o:"#ff8a3d",t:"#5ee0c8"};
const SH_CARDS = [
  {key:"time", n:"Time window", c:SH_COL.t, tip:"Entries are only proposed during the scheduled windows (primary 10:00–11:30, secondary 13:30–cutoff). Midday needs a strong setup. Outside those windows this check fails."},
  {key:"vwap", n:"Price vs VWAP", c:SH_COL.b, tip:"SOXX should be trading above its session VWAP, and that VWAP should be rising. A price under a falling VWAP is treated as no setup."},
  {key:"breakout", n:"30-min breakout", c:SH_COL.g, tip:"SOXX needs to close above the high of the first 30 minutes of the regular session (the opening range)."},
  {key:"hhhl", n:"Higher highs / lows", c:SH_COL.r, tip:"The recent five-minute candles should be making higher highs and higher lows — a short-term uptrend, not a stall or a rollback."},
  {key:"rvol", n:"Relative volume", c:SH_COL.y, tip:"This bar's volume versus the median for the same five-minute slot over prior sessions. SOXL wants strong RVOL (1.5× by default); a milder print can still support a SOXX fallback."},
  {key:"qqq", n:"QQQ vs VWAP", c:SH_COL.o, tip:"The broader Nasdaq proxy (QQQ) should also be above its own session VWAP, so the move is not isolated to semiconductors."},
  {key:"semis", n:"Semis breadth", c:SH_COL.v, tip:"Count of NVDA, AMD, AVGO, MU, TSM and INTC trading above their VWAPs. A strong SOXL setup wants at least four; a SOXX fallback can pass with fewer."},
  {key:"catalyst", n:"Catalyst / risk", c:SH_COL.a, tip:"Fails when a major scheduled event is imminent, a manual day-block is on, or another risk restriction is active. A catalyst blocks leveraged entries."},
];
const SPH = {rot:0, parts:null, key:"", last:0, w:0, h:0, ready:false, live:true, score:0, dec:"CASH", nowLabel:"", today:-1, nowI:-1};
function marketOpen() { return !!(S && S.clock && S.clock.is_open); }
function proposalReady(s) {
  return !!(s && s.live && marketOpen() && s.proposal && s.fund_ok && !S.kill && (s.decision === "SOXL" || s.decision === "SOXX"));
}
function loadTicket(t) {
  const s = S.strategy, p = s.plans[t]; if (!p) return;
  setSide("buy");
  $("#o-tk").value = p.ticker; $("#o-type").value = "limit"; $("#o-lim").disabled = false; $("#o-lim").value = p.entry;
  $("#o-qty").value = p.shares; $("#o-stop").value = p.stop; $("#o-tgt").value = p.target;
  $("#o-note").value = `checklist ${s.score}/8 ${s.decision}: ${s.reason}`; preview();
  setTradeMore(true); lightTicket();
}
function planCard(t, s) {
  const p = s.plans[t]; const cc = t === "SOXL" ? "var(--g)" : "var(--c)";
  const pick = s.decision === t;
  return `<div class="plan ${pick ? "pick" : ""}" style="--cc:${cc}"><h4><span style="color:${cc}">${t} ${pick ? "· PROPOSED" : "· IF TRADED"}</span><button class="btn sm" data-load="${t}">LOAD INTO TICKET</button></h4>
    <div class="kv"><div><small>ENTRY LIMIT</small><b>${n2(p.entry)}</b></div><div><small>STOP</small><b class="r">${n2(p.stop)}</b></div><div><small>TARGET</small><b class="g">${n2(p.target)}</b></div>
    <div><small>SHARES</small><b>${p.shares}</b></div><div><small>VALUE</small><b>${usd(p.value, 0)}</b></div><div><small>RISK</small><b class="r">-${usd(p.planned_loss, 0)}</b></div></div>
    <div class="sub" style="margin-top:3px">stop -${pct(p.stop_pct, 1)} · trail ${pct(p.trail, 1)} after +${pct(p.trail_trigger, 1)} · time stop ${p.time_stop_min}m · capped by ${esc(p.capped_by)}</div></div>`;
}
function bindLoadButtons(root) {
  $$(root + " [data-load]").forEach(b => b.onclick = ev => { ev.stopPropagation(); loadTicket(b.dataset.load); });
}
function sparkCheck(id, bits, idx, color) {
  const cv = document.getElementById(id); if (!cv || !bits || !bits.length) return;
  const W = 72, H = 18, dpr = window.devicePixelRatio || 1;
  cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + "px"; cv.style.height = H + "px";
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const n = bits.length, bw = Math.max(1, (W - 2) / Math.max(n, 8));
  bits.forEach((m, i) => { const on = (m >> idx) & 1; g.fillStyle = on ? color : "#16233a"; g.fillRect(1 + i * bw, on ? 3 : 10, Math.max(1, bw - 0.6), on ? 12 : 5); });
}
function buildSphereParts(s) {
  const sessions = (s.sphere && s.sphere.sessions) || [];
  const parts = [];
  sessions.forEach((D, di) => {
    const n = D.sc.length, N = Math.max(n, 1);
    for (let k = 0; k < n; k++) {
      const lon = 2 * Math.PI * (k + 0.9 * di / Math.max(sessions.length, 1)) / N;
      const lat = Math.max(-0.99, Math.min(0.99, (D.sc[k] - 4) / 4 * 0.93));
      parts.push({di, k, lon, lat, dec: D.dc[k]});
    }
  });
  SPH.parts = parts;
  SPH.today = sessions.length - 1;
  SPH.nowI = sessions.length ? sessions[sessions.length - 1].sc.length - 1 : -1;
  SPH.key = s.updated;
}
function renderShell(s) {
  const closed = !s.live || !marketOpen();
  $("#p-shell").classList.toggle("closed", closed);
  $("#sh-tag").className = "tag " + (closed ? "am" : (proposalReady(s) ? "ok" : (s.decision === "CASH" ? "k" : "ok")));
  $("#sh-tag").textContent = (closed ? "MARKET CLOSED · LAST SESSION" : "LIVE") + " · " + hm(s.updated) + " ET";
  const last = s.sphere && s.sphere.sessions && s.sphere.sessions.length ? s.sphere.sessions[s.sphere.sessions.length - 1] : null;
  const bits = last ? last.ck : [];
  $("#sh-cards").innerHTML = SH_CARDS.map((c, i) => {
    const chk = s.checks[i] || {};
    const tip = (c.tip || "") + (chk.detail ? "  ·  Now: " + chk.detail : "");
    return `<div class="card ${chk.ok ? "pass" : "fail"}" id="sh-card${i}" style="--cc:${c.c}" data-tip="${esc(tip)}" tabindex="0">
      <span class="n">${i + 1}. ${esc(c.n)}</span>
      <span class="val" style="color:${chk.ok ? SH_COL.g : SH_COL.r}">${chk.ok ? "PASS" : "FAIL"}</span>
      <span class="d">${esc(chk.detail || chk.label || "")}</span>
      <canvas id="sh-sp${i}" data-h="18"></canvas></div>`;
  }).join("");
  SH_CARDS.forEach((c, i) => sparkCheck("sh-sp" + i, bits, i, c.c));
  bindTips("#sh-cards");
  const ready = proposalReady(s);
  const decCol = s.decision === "SOXL" ? "g" : s.decision === "SOXX" ? "c" : "";
  let orbit = `<div class="ocard ${ready ? "ready" : ""}" style="border-left-color:${s.decision === "SOXL" ? SH_COL.g : s.decision === "SOXX" ? SH_COL.c : SH_COL.dim}">
    <div class="row1"><span class="chip" style="background:${s.decision === "SOXL" ? SH_COL.g : s.decision === "SOXX" ? SH_COL.c : SH_COL.dim};color:#000">${esc(s.decision)}</span>
      <span class="bn ${decCol ? "glow-" + decCol : ""}">${s.score}<span style="font-size:16px;color:var(--dim)">/8</span></span></div>
    <div class="nm">${ready ? "PROPOSAL READY" : (closed ? "LAST EVALUATED STATE" : (s.decision === "CASH" ? "NO SETUP · CASH" : "SETUP · CONFIRM IN THE TICKET"))}</div>
    <div class="why-b">${esc(s.reason)}</div>
    <div class="sub">${closed ? "market closed: last session's final bar" : "live"} · bar ${hm(s.bar_time)} ET · window ${esc(s.window)} · ${esc(s.regime)}${s.uncertain ? " · UNCERTAIN" : ""} · SOXL needs ${s.required_points}/8</div>
    <div class="fstate" style="padding:8px 0 0">${s.fund_ok && !S.kill ? '<span class="pill g">ENTRIES ALLOWED</span>' : `<span class="pill r">${esc(S.kill ? "KILL SWITCH ON" : (s.fund_block || "BLOCKED"))}</span>`}${closed ? '<span class="pill a">SHOWING LAST SESSION</span>' : ""}</div>
  </div>`;
  if (s.proposal) orbit += planCard(s.proposal.ticker, s);
  else orbit += `<div class="sub" style="padding:6px 2px">No live proposal. SOXL and SOXX sizes below are what the formula would use if you traded anyway.</div>` + planCard("SOXL", s) + planCard("SOXX", s);
  $("#sh-orbit").innerHTML = orbit;
  bindLoadButtons("#sh-orbit");
  $("#sh-cap2").innerHTML = closed
    ? "CELESTIAL SURVEY · LAST SESSION (MARKET CLOSED)<br>dot = one 5-min bar · height = points passed · around = time of day · colour = decision"
    : "CELESTIAL SURVEY · LIVE 8-POINT CHECKLIST<br>dot = one 5-min bar · height = points passed · around = time of day · colour = decision";
  if (SPH.key !== s.updated) buildSphereParts(s);
  SPH.ready = ready; SPH.live = !closed; SPH.score = s.score; SPH.dec = s.decision;
  SPH.nowLabel = (closed ? "LAST " : "NOW ") + hm(s.bar_time) + " · " + s.score + "/8 · " + s.decision;
  requestAnimationFrame(() => { drawLiveSphere(); drawShellWires(); });
}
function shellLayout() {
  const cv = $("#cv_sphere"); if (!cv) return null;
  const r = cv.getBoundingClientRect();
  const h = parseFloat(cv.dataset.h) || 480;
  const dpr = window.devicePixelRatio || 1;
  if (Math.abs(SPH.w - r.width) > 0.5 || SPH.h !== h) {
    cv.style.height = h + "px";
    cv.width = Math.max(1, Math.round(r.width * dpr));
    cv.height = Math.round(h * dpr);
    SPH.w = r.width; SPH.h = h; SPH.dpr = dpr;
  }
  return {cv, ctx: cv.getContext("2d"), w: r.width, h};
}
function drawLiveSphere() {
  const o = shellLayout(); if (!o || !o.w) return;
  const ctx = o.ctx, w = o.w, h = o.h, dpr = SPH.dpr || 1;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const cx = w / 2, cy = h / 2 + 4, R = Math.min(w * 0.40, h * 0.43);
  const dim = !SPH.live;
  SPH.rot += dim ? 0.002 : 0.004;
  const C = SH_COL;
  ctx.strokeStyle = "#162236"; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(cx, cy - R * 1.12); ctx.lineTo(cx, cy + R * 1.12); ctx.stroke();
  ctx.font = "8px 'JetBrains Mono',Menlo,Consolas,monospace"; ctx.textAlign = "left";
  for (let s = 0; s <= 8; s += 2) {
    const y = cy - R * ((s - 4) / 4 * 0.93);
    ctx.beginPath(); ctx.moveTo(cx - 4, y); ctx.lineTo(cx + 4, y); ctx.stroke();
    ctx.fillStyle = C.dim2; ctx.fillText(s + "/8", cx + 8, y + 3);
  }
  ctx.textAlign = "center"; ctx.fillStyle = C.g; ctx.font = "10px 'JetBrains Mono',Menlo,Consolas,monospace";
  ctx.fillText("(SOXL 8/8)", cx, cy - R * 1.16);
  ctx.fillStyle = C.a; ctx.fillText("(CASH 0/8)", cx, cy + R * 1.22);
  const TILT = 0.42, TC = Math.cos(TILT), TS = Math.sin(TILT);
  const parts = SPH.parts || [];
  const proj = new Array(parts.length);
  for (let n = 0; n < parts.length; n++) {
    const p = parts[n], L = p.lon + SPH.rot, cl = Math.cos(p.lat);
    const x = cl * Math.sin(L), y0 = Math.sin(p.lat), z0 = cl * Math.cos(L);
    const y = y0 * TC - z0 * TS, z = y0 * TS + z0 * TC;
    proj[n] = [cx + x * R, cy - y * R, z];
  }
  const bg = ctx.createRadialGradient(cx - R * .3, cy - R * .3, R * .1, cx, cy, R);
  bg.addColorStop(0, dim ? "rgba(40,80,140,.10)" : "rgba(40,80,140,.16)");
  bg.addColorStop(1, "rgba(10,20,40,.05)");
  ctx.fillStyle = bg; ctx.beginPath(); ctx.arc(cx, cy, R, 0, 7); ctx.fill();
  ctx.strokeStyle = "rgba(80,120,170,.35)"; ctx.beginPath(); ctx.arc(cx, cy, R, 0, 7); ctx.stroke();
  const today = SPH.today, nowI = SPH.nowI;
  ctx.globalCompositeOperation = "lighter";
  for (let n = 0; n < parts.length; n++) {
    const p = parts[n], q = proj[n], isDay = p.di === today, fut = isDay && p.k > nowI;
    const depth = (q[2] + 1) / 2;
    let a = (isDay ? (fut ? 0.2 : 1) : 0.45 + 0.5 * depth) * (0.35 + 0.65 * depth);
    if (dim) a *= 0.65;
    ctx.globalAlpha = Math.min(1, a);
    ctx.fillStyle = isDay && !fut ? (p.dec === 2 ? C.g : p.dec === 1 ? C.c : "#5b7089") : (fut ? "#2a3a52" : (p.dec === 2 ? C.g : p.dec === 1 ? C.c : "#5b7089"));
    const sz = isDay && !fut ? 3 : 1.7;
    ctx.fillRect(q[0] - sz / 2, q[1] - sz / 2, sz, sz);
  }
  ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";
  if (today >= 0 && nowI >= 0 && parts.length) {
    const dayStart = parts.findIndex(p => p.di === today);
    if (dayStart >= 0) {
      ctx.lineWidth = 1; ctx.strokeStyle = dim ? "rgba(53,214,255,.2)" : "rgba(53,214,255,.35)"; ctx.beginPath();
      let pen = false;
      for (let k = 0; k <= nowI; k++) {
        const q = proj[dayStart + k]; if (!q) continue;
        if (q[2] < 0) { pen = false; continue; }
        if (!pen) { ctx.moveTo(q[0], q[1]); pen = true; } else ctx.lineTo(q[0], q[1]);
      }
      ctx.stroke();
      const q = proj[dayStart + nowI];
      if (q) {
        const pulse = (Date.now() % 1400) / 1400, front = q[2] >= 0;
        ctx.globalAlpha = dim ? 0.45 : (front ? 1 : .45);
        ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(q[0], q[1], 3.2, 0, 7); ctx.fill();
        ctx.strokeStyle = "rgba(255,255,255," + (0.6 * (1 - pulse)) + ")";
        ctx.beginPath(); ctx.arc(q[0], q[1], 4 + pulse * 14, 0, 7); ctx.stroke(); ctx.globalAlpha = 1;
        ctx.fillStyle = "#fff"; ctx.font = "9px 'JetBrains Mono',Menlo,Consolas,monospace"; ctx.textAlign = "left";
        ctx.fillText(SPH.nowLabel, q[0] + 9, q[1] - 6);
      }
    }
  }
  if (SPH.ready) {
    const pulse = (Date.now() % 1400) / 1400;
    ctx.strokeStyle = "rgba(61,232,168," + (0.55 * (1 - pulse)) + ")";
    ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(cx, cy, R * 0.28 + pulse * 16, 0, 7); ctx.stroke();
    ctx.strokeStyle = "rgba(61,232,168," + (0.25 * (1 - pulse)) + ")";
    ctx.beginPath(); ctx.arc(cx, cy, R * 1.02 + pulse * 8, 0, 7); ctx.stroke();
  }
  const dec = SPH.dec, sc = SPH.score;
  const decC = dec === "SOXL" ? C.g : dec === "SOXX" ? C.c : C.dim;
  ctx.fillStyle = "rgba(6,10,18,.72)"; ctx.fillRect(cx - 74, cy - 34, 148, 68);
  ctx.textAlign = "center";
  ctx.fillStyle = C.dim; ctx.font = "8.5px 'JetBrains Mono',Menlo,Consolas,monospace";
  ctx.fillText(dim ? "LAST CHECKLIST" : "CHECKLIST", cx, cy - 16);
  ctx.fillStyle = sc === 8 ? C.g : C.txt; ctx.font = "22px 'JetBrains Mono',Menlo,Consolas,monospace";
  ctx.fillText(sc + " / 8", cx, cy + 8);
  ctx.fillStyle = decC; ctx.font = "11px 'JetBrains Mono',Menlo,Consolas,monospace";
  ctx.fillText(dec + (SPH.ready ? "  ·  READY" : ""), cx, cy + 26);
}
function drawShellWires() {
  const sh = $("#shell"), svg = $("#wires"), cv = $("#cv_sphere");
  if (!sh || !svg || !cv) return;
  const R0 = sh.getBoundingClientRect(), sph = cv.getBoundingClientRect();
  const cx = sph.left - R0.left + sph.width / 2, cy = sph.top - R0.top + sph.height / 2 + 4;
  const R = Math.min(sph.width * 0.40, sph.height * 0.43);
  let p = "";
  SH_CARDS.forEach((c, k) => {
    const e = document.getElementById("sh-card" + k); if (!e) return;
    const er = e.getBoundingClientRect();
    const x0 = er.right - R0.left + 3, y0 = er.top - R0.top + er.height / 2;
    const ang = -0.5 + k / Math.max(SH_CARDS.length - 1, 1);
    const x1 = cx - R * Math.cos(ang * 0.9) + 4, y1 = cy + R * Math.sin(ang * 0.9) * 0.9;
    const ok = e.classList.contains("pass");
    p += `<path class="${ok ? "ok" : "no"}" d="M${x0},${y0} C${x0 + 90},${y0} ${x1 - 110},${y1} ${x1},${y1}"/>`;
  });
  const oc = $("#sh-orbit") && $("#sh-orbit").firstElementChild;
  if (oc) {
    const or_ = oc.getBoundingClientRect(), ox = or_.left - R0.left - 2, oy = or_.top - R0.top + or_.height / 2;
    [["-.35", SH_COL.y], ["0", SH_COL.g], [".35", SH_COL.r]].forEach(([a, cc], k) => {
      const ang = +a, x1 = cx + R * Math.cos(ang), y1 = cy + R * Math.sin(ang) * 0.7;
      p += `<path d="M${x1},${y1} C${x1 + 90},${y1} ${ox - 90},${oy + (k - 1) * 12} ${ox},${oy + (k - 1) * 12}" stroke="${cc}" style="opacity:.5"/>`;
    });
  }
  svg.innerHTML = p;
}
function sphereLoop(ts) {
  const deskOn = $("#v-desk") && $("#v-desk").classList.contains("on");
  if (!document.hidden && deskOn && SPH.parts && (!SPH.last || ts - SPH.last >= 40)) {
    drawLiveSphere();
    SPH.last = ts;
  }
  requestAnimationFrame(sphereLoop);
}
requestAnimationFrame(sphereLoop);
window.addEventListener("resize", () => { SPH.w = 0; if (S && S.strategy && S.strategy.checks) { drawLiveSphere(); drawShellWires(); } });

function renderStrategy() {
  const s = S.strategy || {};
  if (!s.checks) {
    $("#st-reason").textContent = s.error ? "strategy error: " + s.error : "loading 5-minute bars…";
    if ($("#sh-orbit")) $("#sh-orbit").innerHTML = `<div class="empty">${s.error ? esc(s.error) : "loading 5-minute bars…"}</div>`;
    return;
  }
  $("#st-dec").className = "chipd " + s.decision; $("#st-dec").textContent = s.decision;
  $("#st-score").innerHTML = `${s.score}<small>/8</small>`;
  $("#st-reason").textContent = s.reason;
  const closed = !s.live || !marketOpen();
  $("#st-sub").innerHTML = `${closed ? "<span class='a'>market closed: last session's final bar</span>" : "live"} · bar ${hm(s.bar_time)} ET · window ${esc(s.window)} · ${esc(s.regime)}${s.uncertain ? " <span class='a'>UNCERTAIN</span>" : ""} · SOXL needs ${s.required_points}/8`;
  $("#st-tag").className = "tag " + (s.decision === "CASH" ? "k" : "ok");
  $("#st-tag").textContent = (closed ? "LAST SESSION · " : "LIVE · ") + "updated " + hm(s.updated);
  $("#st-plans").innerHTML = planCard("SOXL", s) + planCard("SOXX", s);
  bindLoadButtons("#st-plans");
  const foot = $("#st-foot");
  if (foot) foot.innerHTML = s.fund_ok && !S.kill ? `Fund rules: <span class="g">entries allowed</span> · ${s.stored_sessions} sessions of 5-min history (RVOL needs 20). Proposals only: you place the order.`
    : `Fund rules: <span class="r">${esc(S.kill ? "kill switch on" : s.fund_block)}</span> · proposals shown for reference only.`;
  drawChart(s.chart);
  renderShell(s);
}
function drawChart(ch) {
  const cv = $("#st-chart"); const W = cv.clientWidth || 600, H = 150; const dpr = window.devicePixelRatio || 1;
  cv.width = W * dpr; cv.height = H * dpr; const g = cv.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, W, H);
  if (!ch || !ch.bars || !ch.bars.length) return;
  const b = ch.bars, n = 78; let lo = Math.min(...b.map(x => x.l)), hi = Math.max(...b.map(x => x.h));
  [ch.or_high, ch.or_low].forEach(v => { if (v) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
  const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const X = i => 6 + (W - 60) * (i + 0.5) / n, Y = v => 12 + (H - 22) * (1 - (v - lo) / (hi - lo)), bw = Math.max(1.5, (W - 60) / n * 0.6);
  g.strokeStyle = "#16233a"; g.lineWidth = 1; g.font = "9px monospace"; g.fillStyle = "#6b7f95";
  for (let k = 0; k <= 3; k++) { const v = lo + (hi - lo) * k / 3, y = Y(v); g.beginPath(); g.moveTo(0, y); g.lineTo(W - 52, y); g.stroke(); g.fillText(v.toFixed(2), W - 48, y + 3); }
  const hl = (v, c, t) => { if (!v) return; g.strokeStyle = c; g.setLineDash([4, 3]); g.beginPath(); g.moveTo(0, Y(v)); g.lineTo(W - 52, Y(v)); g.stroke(); g.setLineDash([]); g.fillStyle = c; g.fillText(t, 8, Y(v) - 3); };
  hl(ch.or_high, "#f0b020", "30-MIN HIGH " + ch.or_high.toFixed(2)); hl(ch.or_low, "#a07a14", "30-MIN LOW");
  b.forEach((x, i) => { const up = x.c >= x.o; g.strokeStyle = g.fillStyle = up ? "#3de8a8" : "#ff3050";
    g.beginPath(); g.moveTo(X(i), Y(x.h)); g.lineTo(X(i), Y(x.l)); g.stroke(); const y1 = Y(Math.max(x.o, x.c)), y2 = Y(Math.min(x.o, x.c)); g.fillRect(X(i) - bw / 2, y1, bw, Math.max(1, y2 - y1)); });
  g.strokeStyle = "#35d6ff"; g.lineWidth = 1.5; g.beginPath(); b.forEach((x, i) => { if (x.vw == null) return; i ? g.lineTo(X(i), Y(x.vw)) : g.moveTo(X(i), Y(x.vw)); }); g.stroke();
  const last = b[b.length - 1]; g.fillStyle = "#d3e2f1"; g.fillText(last.c.toFixed(2) + " @ " + last.t, X(b.length - 1) + 6 > W - 120 ? W - 150 : X(b.length - 1) + 6, Y(last.c) - 4);
  $("#st-chcap").textContent = `SOXX 5-MIN · ${ch.day} · VWAP (cyan) · 30-MIN RANGE (amber)`;
}

// ------------------------------------------------------------------ order ticket
function setSide(s) { side = s; $$(".side button").forEach(b => b.classList.toggle("on", b.dataset.s === s)); $("#o-send").className = "btn " + (s === "buy" ? "solid-g" : "solid-r"); }
$$(".side button").forEach(b => b.onclick = () => { setSide(b.dataset.s); if (side === "sell") { const p = (S.positions || []).find(x => x.ticker === $("#o-tk").value.toUpperCase()); if (p) $("#o-qty").value = p.qty; } preview(); });
$("#o-type").onchange = () => { $("#o-lim").disabled = $("#o-type").value === "market"; if ($("#o-lim").disabled) $("#o-lim").value = ""; preview(); };
["#o-tk", "#o-qty", "#o-lim", "#o-stop", "#o-tgt", "#o-note"].forEach(id => $(id) && ($(id).oninput = () => { clearTimeout(preview.t); preview.t = setTimeout(() => { syncTradeMore(); preview(); }, 250); }));
if ($("#o-more")) $("#o-more").onclick = () => setTradeMore($("#o-extra").hidden);
function ticket(ack) {
  return {ticker: $("#o-tk").value.trim().toUpperCase(), side, type: $("#o-type").value, qty: +$("#o-qty").value || 0,
    limit: $("#o-lim").value || null, stop: side === "buy" ? ($("#o-stop").value || null) : null, target: side === "buy" ? ($("#o-tgt").value || null) : null,
    reason: $("#o-note").value, ack_warnings: !!ack};
}
function showCheck(r) {
  const p = r.plan || {};
  let h = r.blocks.map(b => `<div class="blk">⛔ ${esc(b)}</div>`).join("") + r.warnings.map(w => `<div class="wrn">⚠ ${esc(w)}</div>`).join("");
  if (r.ok && !r.warnings.length) h += `<div class="okk">✓ passes all fund checks</div>`;
  if (p.qty !== undefined && side === "buy" && p.stop) h += `<div class="kv"><div><small>VALUE</small><b>${usd(p.value, 0)}</b></div><div><small>RISK TO STOP</small><b class="${p.planned_loss > p.risk_limit ? "r" : ""}">${usd(p.planned_loss, 0)} · ${pct(p.risk_pct_nav)}</b></div>
    <div><small>LIMIT / BUDGET</small><b>${usd(p.risk_limit, 0)} / ${usd(p.daily_budget_left, 0)}</b></div><div><small>MAX SHARES</small><b>${p.max_qty ?? "—"}</b></div></div>`;
  $("#o-chk").innerHTML = h; return r;
}
async function preview() { if (!S) return; syncTradeMore(); try { return showCheck(await api("/api/orders/preview", {body: ticket(false)})); } catch (e) { $("#o-chk").innerHTML = `<div class="blk">${esc(e.message)}</div>`; } }
$("#o-size").onclick = async () => { const r = await preview(); if (r && r.plan && r.plan.max_qty != null) { $("#o-qty").value = r.plan.max_qty; if (!$("#o-stop").value && r.plan.stop) $("#o-stop").value = r.plan.stop; preview(); } };
function msg(ok, t) { $("#o-msg").innerHTML = `<div class="msg ${ok ? "ok" : "err"}">${esc(t)}</div>`; }
$("#o-send").onclick = async () => {
  const send = async ack => {
    const r = await api("/api/orders", {body: ticket(ack), raw: true});
    const d = r.data;
    if (r.status === 409) {
      confirmDlg("ACKNOWLEDGE WARNINGS", d.warnings.map(w => `<div class="wrn" style="color:var(--a);margin:4px 0">⚠ ${esc(w)}</div>`).join("") + "<p class='mut'>Place the paper order anyway?</p>", () => send(true));
      return;
    }
    if (!r.ok) { showCheck(d); const err = "Blocked: " + (d.blocks || []).join(" | "); msg(false, err); toast(err, "err"); return; }
    const x = d.result;
    const okm = x.kind === "fill" ? `Filled: ${x.side.toUpperCase()} ${x.qty} ${x.ticker} @ ${n2(x.price)}` + (x.pnl != null ? `  P&L ${sgnusd(x.pnl)}` : "") : `Working limit order ${x.id}: ${x.side} ${x.qty} ${x.ticker} @ ${n2(x.limit)}`;
    msg(true, okm); toast(okm);
    preview();
  };
  try { await send(false); } catch (e) { msg(false, e.message); toast(e.message, "err"); }
};

// ------------------------------------------------------------------ portfolio
function meter(lb, sub, val, valCls, fill, fillCol, marks) {
  return `<div class="meter"><div class="lb"><span>${lb}</span><span>${sub}</span></div><div class="mv ${valCls}">${val}</div>
    <div class="bar"><i style="width:${Math.max(0, Math.min(100, fill * 100))}%;background:${fillCol}"></i>${(marks || []).map(m => `<u class="${m[1]}" style="left:${m[0] * 100}%"></u>`).join("")}</div></div>`;
}
function renderPortfolio() {
  const a = S.account, f = S.fund;
  const dayFill = a.day_pnl < 0 ? Math.min(1, -a.day_pnl_pct / f.daily_loss_limit) : 0;
  const ddFill = Math.min(1, a.drawdown / f.dd_suspend);
  const budFill = f.daily_loss_limit_usd ? Math.max(0, f.risk_budget_left) / f.daily_loss_limit_usd : 0;
  $("#pf-m").innerHTML =
    meter("NAV", `start ${usd(a.start_nav, 0)}`, usd(a.nav), "", 0.5 + Math.max(-0.5, Math.min(0.5, a.total_return * 5)), a.total_return >= 0 ? "var(--g)" : "var(--r)", [[0.5, ""]]) +
    meter("DAY P&L", `limit -${pct(f.daily_loss_limit, 1)} = -${usd(f.daily_loss_limit_usd, 0)}`, sgnusd(a.day_pnl), cls(a.day_pnl), dayFill, "var(--r)", [[1, "r"]]) +
    meter("DRAWDOWN", `review ${pct(f.dd_review, 0)} · suspend ${pct(f.dd_suspend, 0)}`, pct(a.drawdown), a.drawdown >= f.dd_review ? "r" : "", ddFill, a.drawdown >= f.dd_review ? "var(--r)" : "var(--a)", [[f.dd_review / f.dd_suspend, "a"], [1, "r"]]) +
    meter("EXPOSURE", `cash ${usd(a.cash, 0)}`, pct(a.exposure_pct, 1), "", a.exposure_pct, "var(--c)", []) +
    `<div class="meter"><div class="lb"><span>TRADES TODAY</span><span>max ${f.max_trades} · losses ${f.losses_today}/${f.max_losses}</span></div><div class="mv">${f.trades_today}/${f.max_trades}</div>
      <div class="pips">${Array.from({length: f.max_trades}, (_, i) => `<i class="${i < f.trades_today ? "on" : ""}"></i>`).join("")}</div></div>` +
    meter("RISK BUDGET LEFT", `per trade ${pct(f.risk_per_trade)} = ${usd(f.risk_per_trade_usd, 0)}`, usd(f.risk_budget_left, 0), f.risk_budget_left <= 0 ? "r" : "", budFill, "var(--g)", []);
  const pills = [];
  pills.push(f.can_enter ? `<span class="pill g">ENTRIES ALLOWED</span>` : `<span class="pill r">ENTRIES BLOCKED: ${esc(f.why)}</span>`);
  if (f.suspended) pills.push(`<span class="pill r">SUSPENDED (5% DD)</span>`);
  if (f.paused) pills.push(`<span class="pill a">PAUSED FOR REVIEW (3% DD)</span>`);
  if (f.stopped_for_day) pills.push(`<span class="pill r">STOPPED FOR DAY: ${esc(f.stopped_for_day)}</span>`);
  pills.push(`<span class="pill c">OPEN RISK ${usd(a.open_risk, 0)}</span>`, `<span class="pill b">REALIZED ${sgnusd(a.realized_total)}</span>`, `<span class="pill">HWM ${usd(a.hwm, 0)}</span>`, `<span class="pill">MAX ${f.max_open_positions} POSITION</span>`);
  $("#pf-state").innerHTML = pills.join("");
  $("#pf-tag").className = "tag " + (f.can_enter ? "ok" : "");
  $("#pf-tag").textContent = S.positions.length ? `${S.positions.length} OPEN · P&L ${sgnusd(S.positions.reduce((s, p) => s + p.upl, 0))}` : "FLAT · CASH";
  $("#pf-pos").innerHTML = S.positions.length ? S.positions.map(p => {
    const next = p.stage === "initial" && p.breakeven_at ? `→ breakeven at ${n2(p.breakeven_at)}` : p.stage !== "trailing" && p.trail_trigger ? `→ trail at ${n2(p.trail_trigger)}` : p.stage === "trailing" ? `high ${n2(p.highest)}` : "fixed stop";
    const ts = p.time_stop_min ? `${p.minutes_held}m / ${p.time_stop_min}m` : `${p.minutes_held}m`;
    return `<tr><td><b>${esc(p.ticker)}</b> <span class="pill a">PAPER</span></td><td>${p.qty}</td><td>${n2(p.entry)}</td><td>${n2(p.last)}</td>
      <td class="${cls(p.upl)}"><b>${sgnusd(p.upl)}</b> ${spct(p.upl_pct)}</td><td class="r"><b>${n2(p.stop)}</b> <span class="mut">${pct(p.stop_dist_pct)} away</span></td>
      <td class="st"><span class="pill ${p.stage === "trailing" ? "g" : p.stage === "breakeven" ? "c" : "a"}">${p.stage.toUpperCase()}</span> <span class="mut">${next}</span></td>
      <td class="g">${p.target ? n2(p.target) : "—"}</td><td>${ts}</td>
      <td><input type="number" step="0.01" data-stop="${esc(p.ticker)}" placeholder="${n2(p.stop)}"><button class="btn sm" data-stopb="${esc(p.ticker)}">↑</button></td>
      <td><button class="btn sm r" data-close="${esc(p.ticker)}">CLOSE</button></td></tr>`;
  }).join("") : `<tr><td colspan="11" class="empty">NO OPEN POSITIONS · CASH IS THE DEFAULT</td></tr>`;
  $$("[data-close]").forEach(b => b.onclick = () => confirmDlg("CLOSE POSITION", `Sell all ${esc(b.dataset.close)} at the last price (paper)?`, async () => {
    const r = await api(`/api/positions/${b.dataset.close}/close`, {method: "POST", raw: true}); if (!r.ok) alert(r.data.error); }));
  $$("[data-stopb]").forEach(b => b.onclick = async () => {
    const v = $(`[data-stop="${b.dataset.stopb}"]`).value; if (!v) return;
    const r = await api(`/api/positions/${b.dataset.stopb}/stop`, {body: {stop: +v}, raw: true}); if (!r.ok) alert(r.data.error || r.data.detail);
  });
  $("#pf-ord").innerHTML = S.orders.length ? `<table class="ord"><thead><tr><th>WORKING ORDER</th><th>SIDE</th><th>QTY</th><th>LIMIT</th><th>STOP</th><th>PLACED</th><th></th></tr></thead><tbody>${S.orders.map(o =>
    `<tr><td>${esc(o.id)} <b>${esc(o.ticker)}</b></td><td class="${o.side === "buy" ? "g" : "r"}">${o.side.toUpperCase()}</td><td>${o.qty}</td><td>${n2(o.limit)}</td><td>${o.stop ? n2(o.stop) : "—"}</td><td>${esc(o.placed.slice(5, 16).replace("T", " "))}</td><td><button class="btn sm" data-cancel="${esc(o.id)}">CANCEL</button></td></tr>`).join("")}</tbody></table>` : "";
  $$("[data-cancel]").forEach(b => b.onclick = () => api("/api/orders/" + b.dataset.cancel, {method: "DELETE"}));
}
$("#b-flat").onclick = () => confirmDlg("FLATTEN ALL", "Cancel all working orders and sell every open position at the last price (paper)?", async () => { await api("/api/flatten", {method: "POST"}); toast("Flattened the paper book"); });
$("#b-kill").onclick = () => S.kill
  ? confirmDlg("RELEASE KILL SWITCH", "Allow new entries again?", async () => { await api("/api/kill", {body: {engage: false}}); toast("Kill switch released"); })
  : confirmDlg("KILL SWITCH", "Block all new entries <b>and flatten every position now</b> (paper)?", async () => { await api("/api/kill", {body: {engage: true, flatten: true}}); toast("Kill switch on — book flattened", "warn"); });
$("#b-reset").onclick = e => { e.preventDefault(); confirmDlg("RESET PAPER ACCOUNT", "Start over with the starting NAV? The journal is kept.", async () => { try { await api("/api/account/reset", {body: {confirm: "RESET"}}); toast("Paper account reset"); } catch (x) { alert(x.message); toast(x.message, "err"); } }); };

// ------------------------------------------------------------------ alerts
let alEst = {};
function renderAlerts() {
  const A = S.alerts;
  $("#al-tag").textContent = `${A.today_total} TODAY · ${A.muted_total} MUTED`;
  $("#al-feed").innerHTML = A.feed.length ? A.feed.map(x => `<div class="${x.type === "desk" ? "dk" : x.priority === "high" ? "hi" : ""}"><span class="mut">${esc(x.time.slice(11))}</span><b>${esc(x.ticker)}</b>
    <span><span class="rl ${x.type === "desk" ? "c" : x.priority === "high" ? "r" : ""}">${esc(x.rule)}</span><span class="mm">${esc(x.message)}${x.price ? " · " + n2(x.price) : ""}</span></span></div>`).join("")
    : `<div class="empty">NO ALERTS YET${S.clock.is_open ? "" : " · ALERTS RUN DURING REGULAR HOURS ONLY"}</div>`;
  if ($("#al-set").classList.contains("on") && !$("#al-set").contains(document.activeElement)) renderAlertSettings();
}
function thrShow(t) {
  if (t.threshold == null) return "";
  const v = t.threshold, f = x => t.kind === "levels_x" ? x : +(x * 100).toFixed(3);
  return Array.isArray(v) ? v.map(f).join(",") : f(v);
}
function renderAlertSettings() {
  const A = S.alerts, st = A.settings;
  $("#al-set").innerHTML = `<table><thead><tr><th>ON</th><th>ALERT</th><th>THRESHOLD</th><th>TODAY</th><th title="average per day replayed over stored history">HIST/DAY</th></tr></thead><tbody>${A.types.map(t => `<tr>
    <td><span class="tg ${t.muted ? "" : "on"}" data-mute="${t.id}"></span></td><td>${esc(t.label)}</td>
    <td>${t.key ? `<input type="text" data-thr="${t.key}" data-kind="${t.kind}" value="${thrShow(t)}"> <span class="mut">${t.kind === "levels_x" ? "x" : "%"}</span>` : "<span class='mut'>on/off</span>"}</td>
    <td>${t.today}${t.muted_today ? ` <span class="mut">(+${t.muted_today} muted)</span>` : ""}</td><td>${alEst[t.id] ?? "—"}</td></tr>`).join("")}</tbody></table>
    <div class="prow" style="padding:6px 0"><label class="mut">repeat cooldown <input type="number" id="al-cd" value="${st.cooldown_min}" style="width:50px"> min</label>
      <span style="flex:1"></span><button class="btn" id="al-est">ESTIMATE NOISE</button><button class="btn g" id="al-save">SAVE</button></div>
    <div class="mut" id="al-estm" style="font-size:9.5px">${alEst._msg || "Lists accept several levels separated by commas. ESTIMATE replays the stored history with these settings."}</div>
    <div class="push"><b style="letter-spacing:1.5px;font-size:9.5px">PHONE PUSH</b>${A.push.map(c => `<div>${c.configured ? "<span class='g'>●</span>" : "<span class='r'>●</span>"} ${esc(c.label)} <span class="mut">${esc(c.status)}</span></div>`).join("")}
      <div><label><input type="checkbox" id="al-push" ${st.push_live ? "checked" : ""}> push live alerts to phone</label>
        <select id="al-prio"><option value="high" ${st.push_min_priority === "high" ? "selected" : ""}>high priority + desk exits only</option><option value="all" ${st.push_min_priority === "all" ? "selected" : ""}>every shown alert</option></select>
        <button class="btn sm" id="al-test">TEST PUSH</button></div><div id="al-testm" class="mut"></div></div>`;
  $$("[data-mute]").forEach(el => el.onclick = () => el.classList.toggle("on"));
  $("#al-save").onclick = saveAlerts; $("#al-est").onclick = estimate;
  $("#al-test").onclick = async () => { const r = await api("/api/alerts/test-push", {method: "POST"}); $("#al-testm").textContent = r.message; };
}
function alertBody() {
  const thresholds = {};
  $$("[data-thr]").forEach(i => { const k = i.dataset.thr, kind = i.dataset.kind; const vals = i.value.split(",").map(x => +x.trim()).filter(x => !isNaN(x));
    const conv = kind === "levels_x" ? vals : vals.map(x => x / 100); thresholds[k] = kind.startsWith("levels") ? conv : conv[0]; });
  return {muted: $$("[data-mute]").filter(e => !e.classList.contains("on")).map(e => e.dataset.mute), thresholds,
    cooldown_min: +$("#al-cd").value || 0, push_live: $("#al-push").checked, push_min_priority: $("#al-prio").value};
}
async function saveAlerts() { try { await api("/api/alerts/settings", {body: alertBody()}); $("#al-estm").innerHTML = "<span class='g'>Saved.</span>"; } catch (e) { $("#al-estm").innerHTML = `<span class="r">${esc(e.message)}</span>`; } }
async function estimate() {
  $("#al-estm").textContent = "replaying stored history…";
  try { const r = await api("/api/alerts/estimate", {body: alertBody()}); alEst = {...r.per_day};
    alEst._msg = `Over ${r.days} stored sessions: ${r.total_per_day} alerts/day in total, <b class="g">${r.kept_per_day}/day with these mutes</b>. ${esc(r.note)}`; renderAlertSettings(); }
  catch (e) { $("#al-estm").innerHTML = `<span class="r">${esc(e.message)}</span>`; }
}
$("#al-set-b").onclick = () => { const on = $("#al-set").classList.toggle("on"); if (on) renderAlertSettings(); };

// ------------------------------------------------------------------ telegram
function renderTelegram() {
  const t = S.telegram;
  $("#tg-tag").textContent = t.status.split(" - ")[0];
  $("#tg-body").innerHTML = `<div class="banner" style="margin:0 0 6px;border-color:var(--line2);color:var(--dim)">${esc(t.status)}<small>${esc(t.how)}</small></div>
    <div class="mut" style="font-size:9.5px">Bot token: ${t.bot_token ? "<span class='g'>set</span>" : "<span class='r'>not set</span>"} · channels: ${t.channels.length ? esc(t.channels.join(", ")) : "<span class='r'>none yet</span>"}</div>`;
}
$("#tg-b").onclick = async () => {
  const r = await api("/api/telegram/parse", {body: {text: $("#tg-in").value}});
  $("#tg-out").innerHTML = `<span class="pill c">${esc(r.action.toUpperCase())}</span> ${esc(r.arg)} <span class="mut">← "${esc(r.raw)}" would be read as this hint (not an order)</span>`;
};

// ------------------------------------------------------------------ activity + journal
function jrow(r, full) {
  const det = full ? esc(r.message) : esc(r.message);
  return `<tr><td class="n mut">${esc(r.ts.slice(full ? 0 : 11, 19).replace("T", " "))}</td><td class="n"><span class="kd ${esc(r.kind)}">${esc(r.kind)}</span></td><td class="n"><b>${esc(r.ticker || "")}</b></td>` +
    (full ? `<td class="n">${esc(r.side || "")}</td><td class="n">${r.qty ?? ""}</td><td class="n">${r.price != null ? n2(r.price) : ""}</td>` : "") + `<td>${det}</td></tr>`;
}
function renderActivity() { $("#act").innerHTML = S.recent.length ? S.recent.map(r => jrow(r, false)).join("") : `<tr><td class="empty">No orders yet. Use the ticket or LOAD INTO TICKET on a strategy proposal.</td></tr>`; }
function jq() {
  const p = new URLSearchParams({kind: $("#j-kind").value, ticker: $("#j-tk").value.trim().toUpperCase(), q: $("#j-q").value.trim(), start: $("#j-from").value, end: $("#j-to").value});
  return p.toString();
}
async function loadJournal() {
  const q = jq(); $("#j-csv").href = "/api/journal.csv?" + q;
  const r = await api("/api/journal?limit=2000&" + q);
  $("#j-count").textContent = `${r.rows.length} ROWS${r.rows.length >= 2000 ? " (LATEST 2000; EXPORT HAS ALL)" : ""}`;
  $("#j-rows").innerHTML = r.rows.map(x => jrow(x, true)).join("") || `<tr><td colspan="7" class="empty">no rows</td></tr>`;
}
$("#j-go").onclick = loadJournal;
$("#j-clear").onclick = () => { ["#j-kind", "#j-tk", "#j-q", "#j-from", "#j-to"].forEach(i => $(i).value = ""); loadJournal(); };
["#j-tk", "#j-q"].forEach(i => $(i).onkeydown = e => { if (e.key === "Enter") loadJournal(); });
$("#j-kind").onchange = loadJournal;

// ------------------------------------------------------------------ strategy lab
let LAB = null, BASE = null, VAR = null;
const pctKind = k => k === "pct";
function fieldVal(p, v) { return pctKind(p.kind) ? +(v * 100).toFixed(4) : v; }
async function initLab(force) {
  if (LAB && !force) return;
  LAB = await api("/api/lab/params");
  const groups = [...new Set(LAB.params.map(p => p.group))];
  $("#lab-form").innerHTML = groups.map(g => `<h5>${g.toUpperCase()}</h5>` + LAB.params.filter(p => p.group === g).map(p => {
    let inp;
    if (p.kind === "bool") inp = `<select data-k="${p.key}"><option value="true">yes</option><option value="false">no</option></select>`;
    else if (p.kind.startsWith("choice:")) inp = `<select data-k="${p.key}">${p.kind.slice(7).split("|").map(o => `<option>${o}</option>`).join("")}</select>`;
    else if (p.kind === "time") inp = `<input data-k="${p.key}" type="time">`;
    else inp = `<input data-k="${p.key}" type="number" step="${p.kind === "int" ? 1 : "any"}">`;
    return `<div class="lr" data-row="${p.key}"><span>${esc(p.label)}${pctKind(p.kind) ? " (%)" : ""}<small>${esc(p.help)} · baseline ${p.kind === "pct" ? (p.baseline * 100).toFixed(2) + "%" : esc(String(p.baseline))}</small></span>${inp}</div>`;
  }).join("")).join("");
  setForm("active");
  $$("#lab-form [data-k]").forEach(i => i.oninput = i.onchange = markChanged);
  loadPresets();
  if (!BASE) { $("#lab-st").textContent = "running baseline…"; BASE = await api("/api/lab/baseline"); $("#lab-st").textContent = "baseline ready · change parameters and RUN"; drawLab(); }
}
function setForm(which, values) {
  LAB.params.forEach(p => { const el = $(`[data-k="${p.key}"]`); let v = values && p.key in values ? values[p.key] : p[which]; el.value = p.kind === "bool" ? String(v) : fieldVal(p, v); });
  markChanged();
}
function formValues(onlyChanged = true) {
  const out = {};
  LAB.params.forEach(p => { const el = $(`[data-k="${p.key}"]`); let v = el.value;
    if (p.kind === "bool") v = v === "true"; else if (p.kind === "int") v = parseInt(v); else if (p.kind === "pct") v = +v / 100; else if (p.kind === "num") v = +v;
    const same = p.kind === "pct" || p.kind === "num" ? Math.abs(v - p.baseline) < 1e-9 : v === p.baseline;
    if (!onlyChanged || !same) out[p.key] = v; });
  return out;
}
function markChanged() { const ch = formValues(true); LAB.params.forEach(p => $(`[data-row="${p.key}"]`).classList.toggle("chg", p.key in ch)); $("#lab-n").textContent = `${Object.keys(ch).length} CHANGED VS BASELINE`; }
$("#lab-base").onclick = () => setForm("baseline");
$("#lab-live").onclick = () => setForm("active");
$("#lab-run").onclick = async () => {
  const values = formValues(true);
  $("#lab-run").disabled = true; $("#lab-st").textContent = "running backtest in the background…";
  try {
    const {job} = await api("/api/lab/run", {body: {values}});
    for (;;) { await new Promise(r => setTimeout(r, 500)); const j = await api("/api/lab/jobs/" + job);
      if (j.status === "done") { VAR = j.result; VAR.values = values; $("#lab-st").textContent = `variant done in ${j.seconds}s · ${Object.keys(values).length} change(s)`; drawLab(); break; }
      if (j.status === "error") { $("#lab-st").innerHTML = `<span class="r">error: ${esc(j.error)}</span>`; break; } }
  } catch (e) { $("#lab-st").innerHTML = `<span class="r">${esc(e.message)}</span>`; }
  $("#lab-run").disabled = false;
};
function drawLab() {
  const cv = $("#lab-eq"); const W = cv.clientWidth || 800, H = 220, dpr = window.devicePixelRatio || 1;
  cv.width = W * dpr; cv.height = H * dpr; const g = cv.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, W, H);
  const series = [[BASE, "#4a8cf0", "BASELINE"], [VAR, "#3de8a8", "VARIANT"]].filter(s => s[0]);
  if (!series.length) return;
  const all = series.flatMap(s => s[0].equity_intraday.map(x => x.nav)).concat([100000]);
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo) * 0.1 || 100; lo -= pad; hi += pad;
  const Y = v => 10 + (H - 30) * (1 - (v - lo) / (hi - lo));
  g.font = "9px monospace"; g.strokeStyle = "#16233a"; g.fillStyle = "#6b7f95";
  for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4; g.beginPath(); g.moveTo(0, Y(v)); g.lineTo(W - 70, Y(v)); g.stroke(); g.fillText("$" + Math.round(v).toLocaleString(), W - 66, Y(v) + 3); }
  g.strokeStyle = "#44566b"; g.setLineDash([3, 3]); g.beginPath(); g.moveTo(0, Y(100000)); g.lineTo(W - 70, Y(100000)); g.stroke(); g.setLineDash([]);
  series.forEach(([r, col, name], si) => { const e = r.equity_intraday; const X = i => 4 + (W - 80) * i / Math.max(1, e.length - 1);
    g.strokeStyle = col; g.lineWidth = 1.6; g.beginPath(); e.forEach((x, i) => i ? g.lineTo(X(i), Y(x.nav)) : g.moveTo(X(i), Y(x.nav))); g.stroke();
    g.fillStyle = col; g.fillText(`${name} ${spct(r.summary.net_return)}`, 8 + si * 160, H - 6); });
  g.fillStyle = "#6b7f95"; g.fillText((BASE || VAR).summary.period, W - 240, H - 6);
  const rows = [["Net return", "net_return", spct], ["End NAV", "end_nav", x => usd(x, 0)], ["Max drawdown", "max_drawdown", pct], ["Trades", "trades", x => x],
    ["Trades / month", "trades_per_month", x => x], ["Win rate", "win_rate", x => pct(x, 1)], ["Avg win", "avg_win_pct", spct], ["Avg loss", "avg_loss_pct", spct],
    ["Profit factor", "profit_factor", x => x ?? "—"], ["Costs", "total_costs", x => usd(x, 0)], ["Days with 8/8", "days_with_8of8", x => x], ["Buy & hold SOXL", "buy_hold_SOXL", spct]];
  $("#lab-cmp").innerHTML = rows.map(([lb, k, f]) => { const b = BASE ? BASE.summary[k] : null, v = VAR ? VAR.summary[k] : null;
    const d = b != null && v != null && typeof b === "number" ? v - b : null;
    return `<tr><td>${lb}</td><td>${b != null ? f(b) : "—"}</td><td><b>${v != null ? f(v) : "—"}</b></td><td class="${cls(k === "max_drawdown" ? d : d)}">${d == null || k === "buy_hold_SOXL" ? "" : (["net_return", "max_drawdown", "win_rate", "avg_win_pct", "avg_loss_pct"].includes(k) ? spct(d) : (d >= 0 ? "+" : "") + (Math.round(d * 100) / 100))}</td></tr>`; }).join("");
  const tr = (VAR || BASE).trades;
  $("#lab-tr").innerHTML = tr.map(t => `<tr><td>${esc(t.entry_time.slice(5))}</td><td>${esc(t.ticker)}</td><td>${t.shares}</td><td>${n2(t.entry_price)}</td><td>${n2(t.actual_exit)}</td><td class="mut" style="max-width:190px;overflow:hidden;text-overflow:ellipsis" title="${esc(t.exit_reason)}">${esc(t.exit_reason)}</td><td class="${cls(t.net_profit)}">${sgnusd(t.net_profit)}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">no trades</td></tr>`;
}
async function loadPresets() {
  const r = await api("/api/presets");
  $("#ps-rows").innerHTML = Object.entries(r.presets).map(([name, p]) => {
    const ch = Object.entries(p.values || {}).map(([k, v]) => `${k.split(".").slice(-2).join(".")}=${typeof v === "number" && v < 1 && v > 0 ? +(v * 100).toFixed(3) + "%" : v}`).join(", ") || "spec settings";
    const res = p.result ? `${spct(p.result.net_return)} · ${p.result.trades} tr · DD ${pct(p.result.max_drawdown)}` : "";
    return `<tr><td><b>${esc(name)}</b> ${r.active === name ? '<span class="live-b">LIVE</span>' : ""}<div class="mut" style="font-size:9px">${esc(p.note || "")}</div></td><td style="white-space:normal;max-width:330px">${esc(ch)}</td><td>${res}</td><td class="mut">${esc((p.saved || "").slice(0, 16).replace("T", " "))}</td>
      <td><button class="btn sm" data-pl="${esc(name)}">LOAD</button> ${r.active === name ? "" : `<button class="btn sm g" data-pa="${esc(name)}">APPLY TO LIVE</button>`} ${p.builtin || r.active === name ? "" : `<button class="btn sm r" data-pd="${esc(name)}">✕</button>`}</td></tr>`;
  }).join("");
  $$("[data-pl]").forEach(b => b.onclick = () => setForm("baseline", r.presets[b.dataset.pl].values));
  $$("[data-pa]").forEach(b => b.onclick = () => confirmDlg("APPLY PRESET TO LIVE DESK", `Use <b>${esc(b.dataset.pa)}</b> for live signals, sizing, new stops and fund limits?`, async () => { await api(`/api/presets/${encodeURIComponent(b.dataset.pa)}/apply`, {method: "POST"}); await initLab(true); }));
  $$("[data-pd]").forEach(b => b.onclick = () => confirmDlg("DELETE PRESET", esc(b.dataset.pd), async () => { await api("/api/presets/" + encodeURIComponent(b.dataset.pd), {method: "DELETE"}); loadPresets(); }));
}
$("#ps-save").onclick = async () => {
  const values = formValues(true);
  const result = VAR && JSON.stringify(VAR.values) === JSON.stringify(values) ? {net_return: VAR.summary.net_return, trades: VAR.summary.trades, max_drawdown: VAR.summary.max_drawdown} : null;
  try { await api("/api/presets", {body: {name: $("#ps-name").value, note: $("#ps-note").value, values, result}}); $("#ps-name").value = ""; $("#ps-note").value = ""; loadPresets(); }
  catch (e) { alert(e.message); }
};

// ------------------------------------------------------------------ confirm dialog
function confirmDlg(h, body, yes, label) {
  $("#dlg-h").textContent = h; $("#dlg-b").innerHTML = body; $("#dlg").classList.add("on");
  $("#dlg-yes").textContent = label || "CONFIRM";
  $("#dlg-no").onclick = () => $("#dlg").classList.remove("on");
  $("#dlg-yes").onclick = async () => { $("#dlg").classList.remove("on"); try { await yes(); } catch (e) { alert(e.message); } };
}

document.addEventListener("keydown", e => {
  const el = e.target;
  if (el && (/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) || el.isContentEditable)) return;
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (document.body.classList.contains("wlm-open") || $("#dlg").classList.contains("on")) return;
  if (e.key === "b" || e.key === "B") { setSide("buy"); preview(); toast("Ticket side · BUY"); }
  if (e.key === "s" || e.key === "S") {
    setSide("sell");
    const p = ((S && S.positions) || []).find(x => x.ticker === $("#o-tk").value.toUpperCase());
    if (p) $("#o-qty").value = p.qty;
    preview(); toast("Ticket side · SELL");
  }
});
bindSections();
