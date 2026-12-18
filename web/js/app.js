import {
  getJSON, fmtPrice, fmtSigned, fmtPct, fmtCompact, nyTime, nyDateTime, nyDate,
  nyInputNow, nyLocalToEpoch, chartCrosshair, loadLS, saveLS, clamp, LiveFeed, nyParts, timeAgo, setPriceDigits
} from "./api.js?v=20261218-40";
import { ChartView, FIB_LEVELS } from "./chart.js?v=20261218-40";
import { CATALOG, catFor, defaultsFor, indicatorLabel, colorFor } from "./indicators.js?v=20261218-40";
import {
  DEFAULT_VSESSIONS, normalizeVSessions, loadVSessions, saveVSessions, currentVisualPhase, nextVisualPhase,
  overlapWindows, describeNyClock, scheduleSummary, rgbCss, rgbaCss
} from "./vsessions.js?v=20261218-40";
import { initAuth, fetchContext, onAuthChange, askAnalystRemote, creditsLeft } from "./auth.js?v=20261218-40";

const $ = (id) => document.getElementById(id);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const withSym = (path) => `${path}${path.includes("?") ? "&" : "?"}symbol=${state.symbol}`;
const drawKey = (tf = state.tf) => `orodesk.drawings.${state.symbol}.${tf}`;
// Modo especializado en oro: oculta el selector de activos y fuerza XAUUSD.
// Para reabrir el multi-activo basta poner GOLD_ONLY = false.
const GOLD_ONLY = true;
// Grafico limpio por defecto: solo EMA 9 + VWAP y las franjas de sesion.
const CLEAN_LAYERS = { sessions: true, smc: false, fvgs: false, levels: false, fractal: false, drawings: true, box: false };
const state = {
  symbol: GOLD_ONLY ? "XAUUSD" : loadLS("orodesk.symbol", "XAUUSD"),
  tf: "5m",
  range: loadLS("orodesk.range", "1d"),
  style: loadLS("orodesk.style", "candles"),
  showLastLine: loadLS("orodesk.lastline", false),
  showDayLines: loadLS("orodesk.daylines", false),
  layers: loadLS("orodesk.layers", CLEAN_LAYERS),
  vsessions: loadVSessions(),
  indicators: loadLS("orodesk.indicators", null),
  favs: loadLS("orodesk.favs", ["rsi", "atr", "vwap", "bb"]),
  account: loadLS("orodesk.account", { capital: 10000, risk: 1, sl: "structure" }),
  alerts: loadLS("orodesk.alerts", []),
  drawings: loadLS("orodesk.drawings.XAUUSD.5m", []),
  tool: "pointer",
  indTab: "all",
  indSearch: "",
  analystTab: "leer",
  analystOpen: false,
  analystChat: [],
  sideOpen: loadLS("orodesk.side", true),
  drawbarCollapsed: loadLS("orodesk.drawbarCollapsed", false),
  magnet: loadLS("orodesk.magnet", false),
  magnetPx: loadLS("orodesk.magnetPx", 15),
  context: null,
  quote: null,
  config: null,
  candles: [],
  lastPrices: {},
  refreshing: false,
  ctxTimer: null,
  replay: { active: false, all: [], idx: 0, timer: null, playing: false, speed: 1000, originalLayers: null, ctx: null, liveCtx: null, liveQuote: null, ctxTimer: null, ctxToken: 0 },
};
const IND_DEFECTO = [
  { uid: "ema-9", id: "ema", params: { periodo: 9 } },
  { uid: "vwap", id: "vwap", params: {} }
];
if (!state.layers || typeof state.layers !== "object") state.layers = { ...CLEAN_LAYERS };
// El plan (entrada/stop/objetivo) ya no se pinta solo ni se mueve con el precio:
// el gráfico queda limpio y el plan solo aparece si el usuario lo pide ("Marcar en el gráfico").
delete state.layers.scenario;

// Migración única al gráfico limpio: solo EMA 9 + VWAP, sin volumen ni líneas de día,
// y con las capas SMC/FVG/niveles/caja apagadas (quedan disponibles en "Capas").
const CHART_CLEAN_VER = "2";
if (loadLS("orodesk.chartclean", "") !== CHART_CLEAN_VER) {
  state.indicators = IND_DEFECTO.map(i => ({ ...i, params: { ...i.params } }));
  state.layers = { ...CLEAN_LAYERS };
  state.showDayLines = false;
  state.showLastLine = false;
  saveLS("orodesk.indicators", state.indicators);
  saveLS("orodesk.layers", state.layers);
  saveLS("orodesk.daylines", false);
  saveLS("orodesk.lastline", false);
  saveLS("orodesk.chartclean", CHART_CLEAN_VER);
  try { localStorage.removeItem("orodesk.volume"); } catch {}
}
if (!Array.isArray(state.indicators) || !state.indicators.length) {
  state.indicators = IND_DEFECTO.map(i => ({ ...i, params: { ...i.params } }));
}

let view = null;
let feed = null;
let clockTimer = null;
let lastCtxAt = 0;
let openPop = null;
let openPopAnchor = null;
let toastSeq = 0;

const DEFAULT_LAYERS = { ...CLEAN_LAYERS };
const TF_LABEL = { "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1H", "2h": "2H", "4h": "4H", "12h": "12H", "1d": "1D" };
const TF_SECONDS = { "1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400, "12h": 43200, "1d": 86400 };
const TF_ORDER = ["1m", "5m", "15m", "30m", "1h", "2h", "4h", "12h", "1d"];
const RANGE_LABEL = { "1d": "1D", "5d": "5D", "1m": "1M", "3m": "3M", "6m": "6M", ytd: "YTD", all: "Todo" };
const RANGE_DAYS = { "1d": 1, "5d": 5, "1m": 30, "3m": 90, "6m": 180, ytd: 365, all: 6400 };
// Media de velas por día natural (el oro no opera sábado ni domingo).
const BARS_PER_DAY = { "1m": 1029, "5m": 206, "15m": 69, "30m": 34, "1h": 17, "2h": 9, "4h": 4.3, "12h": 1.5, "1d": 0.71 };
const MAX_RANGE_BARS = 40000;

function estimateBars(tf, range) {
  return (RANGE_DAYS[range] || 1) * (BARS_PER_DAY[tf] || 206);
}
function bestTfForRange(tf, range) {
  let i = Math.max(0, TF_ORDER.indexOf(tf));
  for (; i < TF_ORDER.length; i++) if (estimateBars(TF_ORDER[i], range) <= MAX_RANGE_BARS) return TF_ORDER[i];
  return "1d";
}
function bestRangeForTf(tf, range) {
  const order = ["all", "ytd", "6m", "3m", "1m", "5d", "1d"];
  let i = order.indexOf(range);
  if (i < 0) return range;
  for (; i < order.length; i++) if (estimateBars(tf, order[i]) <= MAX_RANGE_BARS) return order[i];
  return "1d";
}

function init() {
  const LC = window.LightweightCharts;
  if (!LC) { document.body.insertAdjacentHTML("beforeend", '<div style="padding:20px">No se pudo cargar el gráfico.</div>'); return; }
  view = new ChartView({
    el: $("chart"),
    overlay: $("overlay"),
    LC,
    onCrosshair: (c) => updateOHLC(c),
    onLegend: (items) => renderLegend(items),
    onDrawingsChange: (items) => saveDrawings(items),
    onSelectDrawing: (it) => renderDrawProps(it),
    // Tras colocar una figura se vuelve solo al puntero (se puede mover/editar al toque).
    onToolFinish: () => setTool("pointer", { keepMobile: true })
  });
  view.setStyle(state.style);
  view.setLayers(state.layers);
  view.setVisualSessions(state.vsessions);
  view.setIndicators(state.indicators);
  view.setDrawings(state.drawings);
  view.setDayLines(state.showDayLines);
  applyLastLineOption();
  view.setTool("pointer");
  view.drawings.setMagnet(state.magnet, state.magnetPx);

  ensureExtras();
  bindUI();
  if (GOLD_ONLY) {
    document.body.classList.add("gold-only");
    saveLS("orodesk.symbol", "XAUUSD");
  }
  initAnalystDrag();
  setupClock();
  updateSideOpen();
  updateDrawbar();
  setTool("pointer");
  updateMagnetUI();
  buildTfGrid();
  renderRanges();
  renderLayersChecks();
  renderIndicatorsModal();
  renderAccount();
  renderAlertsModal();
  renderLegend([]);

  feed = new LiveFeed(onTick, (status) => {
    const c = $("conn");
    c.classList.remove("on", "off", "delay");
    const txt = $("connText");
    if (status === "on") { c.classList.add("on"); txt.textContent = "MT5"; $("sideLive").classList.add("on"); }
    else { c.classList.add("delay"); txt.textContent = "POLL"; $("sideLive").classList.remove("on"); }
  }, () => `symbol=${state.symbol}&tf=${state.tf}`);
  feed.connect();
  setInterval(pollOtherAlerts, 20000);

  // El inicio de sesión, el arranque y la portada se gestionan en bootstrap():
  // el escritorio solo se inicializa con una sesión válida.
  // Consola de diagnóstico para usuarios avanzados (solo lectura).
  window.OroDesk = { get view() { return view; }, get state() { return state; } };

  loadInitial().catch((e) => {
    console.error(e);
    toast("No se pudieron cargar los datos. ¿Está el servidor en marcha?", "red");
    setScenario("Sin conexión con el motor de datos.");
  });

  clockTimer = setInterval(tickClock, 1000);
  state.ctxTimer = setInterval(() => refreshContext(), 30000);
  setInterval(() => { if (!state.replay.active) refreshCandlesSoft(); }, 120000);
}

/* ------------------------------------------------------------------ extras */
function ensureExtras() {
  const wrap = $("chartWrap");
  if (!$("ohlcStrip")) {
    const d = document.createElement("div");
    d.id = "ohlcStrip";
    d.className = "ohlc-strip";
    wrap.appendChild(d);
  }
  if (!$("indLegend")) {
    const d = document.createElement("div");
    d.id = "indLegend";
    d.className = "ind-legend";
    wrap.appendChild(d);
  }
}

/* ------------------------------------------------------------------ carga */
async function loadInitial() {
  setScenario("Leyendo estructura y velas…");
  const fitTf = bestTfForRange(state.tf, state.range);
  if (fitTf !== state.tf) adoptTf(fitTf);
  state.drawings = loadLS(drawKey(), []);
  if (view) view.setDrawings(state.drawings);
  updateAssetLabel();
  const [ctx, cd] = await Promise.allSettled([
    fetchContext(withSym(`/api/context?tf=${state.tf}`)),
    getJSON(withSym(`/api/candles?tf=${state.tf}&limit=${limitFor(state.tf, state.range)}`))
  ]);
  if (ctx.status === "fulfilled") {
    if (ctx.value.data) applyContext(ctx.value.data);
    else console.error("context", ctx.value.status || ctx.value.error);
  } else console.error(ctx.reason);
  if (cd.status === "fulfilled") {
    state.candles = cd.value.candles || [];
    view.setData(state.candles, { tf: state.tf });
    state.candles = view.candles;
    view.setVisiblePreset(state.range);
    updateOHLC(state.candles[state.candles.length - 1]);
    renderRanges();
    $("dataInfo").textContent = `${cd.value.source || "MT5"} · ${cd.value.count || state.candles.length} velas · ${state.tf}`;
  } else {
    toast("No se pudieron cargar las velas.", "red");
  }
  if (state.context) {
    updateHeader(state.quote);
    renderSide();
    renderScenario();
  }
  updateAssetLabel();
}

async function loadCandles({ fit = false } = {}) {
  if (state.replay.active) return;
  const limit = limitFor(state.tf, state.range);
  const data = await getJSON(withSym(`/api/candles?tf=${state.tf}&limit=${limit}`));
  state.candles = data.candles || [];
  view.setData(state.candles, { tf: state.tf });
  state.candles = view.candles;
  if (fit) view.setVisiblePreset(state.range);
  updateOHLC(state.candles[state.candles.length - 1]);
  renderRanges();
  $("dataInfo").textContent = `${data.source || "MT5"} · ${data.count || state.candles.length} velas · ${state.tf}`;
}

async function refreshContext() {
  if (state.replay.active || state.refreshing) return;
  state.refreshing = true;
  try {
    const res = await fetchContext(withSym(`/api/context?tf=${state.tf}`));
    const ctx = res.data;
    if (!ctx) { console.warn("context", res.status || res.error); return; }
    if (ctx.tf !== state.tf) return;
    applyContext(ctx);
    lastCtxAt = Date.now();
  } catch (e) {
    console.warn("context", e);
  } finally {
    state.refreshing = false;
  }
}

async function refreshCandlesSoft() {
  if (state.replay.active) return;
  try {
    const limit = Math.max(600, Math.min(25000, state.candles.length));
    const data = await getJSON(withSym(`/api/candles?tf=${state.tf}&limit=${limit}`));
    if (!data.candles?.length) return;
    // solo reemplazamos si hay hueco o la última vela es más nueva
    const oldLast = state.candles[state.candles.length - 1]?.time;
    const newLast = data.candles[data.candles.length - 1]?.time;
    if (!oldLast || newLast > oldLast || Math.abs(data.candles.length - state.candles.length) > 2) {
      state.candles = data.candles;
      view.setData(state.candles, { tf: state.tf });
      state.candles = view.candles;
    }
  } catch {}
}

function limitFor(tf, range) {
  if (range === "all") return 60000;
  const perDay = { "1m": 1440, "5m": 288, "15m": 96, "30m": 48, "1h": 24, "2h": 12, "4h": 6, "12h": 2, "1d": 1 }[tf] || 288;
  const days = RANGE_DAYS[range] || 1;
  const need = Math.ceil(days * perDay * (tf === "1d" ? 1 : 5 / 7)) + 240;
  return Math.min(60000, Math.max(320, need));
}

/* ------------------------------------------------------------------ contexto */
function applyContext(ctx) {
  if (!ctx) return;
  state.context = ctx;
  state.quote = ctx.quote;
  state.config = ctx.config;
  state.digits = Number(ctx.config?.digits ?? 2);
  setPriceDigits(state.digits);
  const apIn = $("alertPrice");
  if (apIn) {
    apIn.step = String(Math.pow(10, -pdigits()));
    if (ctx.quote?.mid != null) apIn.placeholder = px(ctx.quote.mid);
  }
  if (view) {
    view.setSymbol(state.symbol);
    view.setPriceDigits(state.digits, ctx.config?.point);
  }
  updateHeader(ctx.quote);
  view.setContext(state.replay.active ? { ...ctx, analyst: null, smc: null, levels: null, box: null } : ctx);
  renderSide();
  renderScenario();
  renderAccount();
  if (state.analystOpen) renderAnalyst();
  const nm = ctx.config?.display_symbol || state.symbol;
  const title = ctx.quote?.mid ? `${nm} ${px(ctx.quote.mid)} ${ctx.quote.change >= 0 ? "▲" : "▼"} — OroDesk` : `OroDesk · ${state.symbol} ${state.tf}`;
  document.title = title;
  $("dataInfo").textContent = `${ctx.config?.source || "MT5"} · ${ctx.tf} · actualizado ${timeAgo(ctx.quote?.time)}`;
}

function pdigits() {
  return Number(state.digits ?? state.config?.digits ?? 2);
}
function px(v) {
  return fmtPrice(v, pdigits());
}
function pxs(v) {
  return fmtSigned(v, pdigits());
}

function updateHeader(q) {
  if (!q) return;
  $("symPrice").textContent = px(q.mid);
  const ch = $("symChange");
  ch.textContent = `${pxs(q.change)} (${fmtPct(q.change_pct)})`;
  ch.classList.toggle("up", (q.change || 0) >= 0);
  ch.classList.toggle("down", (q.change || 0) < 0);
  updateSideQuote(q);
}

function updateSideQuote(q) {
  if (!q) return;
  $("sidePrice").textContent = px(q.mid);
  const c = $("sideChange");
  c.textContent = `${pxs(q.change)} (${fmtPct(q.change_pct)}) · ${q.source || ""}`;
  c.classList.toggle("up", (q.change || 0) >= 0);
  c.classList.toggle("down", (q.change || 0) < 0);
  $("sideLow").textContent = px(q.day_low);
  $("sideHigh").textContent = px(q.day_high);
  $("sideSpread").textContent = q.spread != null ? px(q.spread) : "—";
  $("sideClock").textContent = q.ny_time || "—";
  const lo = q.day_low, hi = q.day_high, mid = q.mid;
  if (lo != null && hi != null && hi > lo && mid != null) {
    const pct = clamp((mid - lo) / (hi - lo) * 100, 0, 100);
    $("sideRangeFill").style.width = pct + "%";
    $("sideRangeDot").style.left = pct + "%";
  }
  $("sideLive").classList.toggle("on", q.source === "MT5" && (q.stale == null || q.stale < 90));
}

function renderScenario() {
  const a = state.context?.analyst;
  if (!a) { setScenario("Esperando análisis…"); return; }
  const meta = `${state.tf} · ${timeAgo(a.time)}`;
  $("scenarioText").textContent = `${meta} · ${a.headline}`;
  $("scenarioPill").title = [
    a.setup?.name,
    a.headline,
    a.htf?.alignment ? `HTF ${a.htf.alignment}` : null,
    ...(a.warnings || [])
  ].filter(Boolean).join(" · ");
  const g = $("scenarioGrade");
  const q = (a.quality || "").toUpperCase();
  if (g) {
    g.hidden = !q;
    g.textContent = q;
    g.className = `scenario-grade ${q.toLowerCase()}`;
    g.title = q ? `Calidad del setup: ${q}` : "";
  }
  const good = a.state === "listo" || (a.state === "esperar" && a.tradeable);
  $("scenarioPill").classList.toggle("ready", good);
  $("scenarioPill").classList.toggle("warn", !good && a.state !== "neutral");
}

function setScenario(text) {
  $("scenarioText").textContent = text;
}

/* ¿Hay un plan marcado a mano en el gráfico? (dibujo fijo con tag "scenario") */
function hasScenarioDrawing() {
  return (state.drawings || []).some((x) => x.tag === "scenario");
}

/* ------------------------------------------------------------------ side panel */
function renderSide() {
  const ctx = state.context;
  if (!ctx) return;
  renderSession(ctx.sessions);
  renderStructure(ctx.smc);
  renderZones(ctx.smc, ctx.quote);
  renderBox(ctx.box);
  renderLevels(ctx.levels);
  renderAnalystMini(ctx.analyst);
  $("dataInfo").textContent = `${ctx.config?.source || "MT5"} · ${ctx.tf} · actualizado ${timeAgo(ctx.quote?.time)}`;
}

function renderSessionChip(s, phase, next) {
  const chip = $("sessionChip");
  const text = $("sessionChipText");
  if (!chip || !text) return;
  const now = Date.now();
  if (phase === undefined) {
    phase = currentVisualPhase(state.vsessions, now);
    if (!phase) next = nextVisualPhase(state.vsessions, now);
  }
  chip.classList.remove("asia", "londres", "ny", "ny_pre", "ny_am", "live");
  if (phase) {
    chip.classList.add("live");
    chip.style.setProperty("--sc", rgbCss(phase.rgb));
    chip.style.setProperty("--sc-bg", rgbaCss(phase.rgb, 0.11));
    chip.style.setProperty("--sc-ring", rgbaCss(phase.rgb, 0.2));
    const rem = Math.max(0, Math.floor((phase.end * 1000 - now) / 60000));
    text.textContent = `${phase.name} · ${rem}m`;
    chip.title = `Sesión ${phase.name} activa (${phase.hours}, hora NY) \u2014 quedan ${rem} min`;
  } else {
    chip.style.removeProperty("--sc");
    chip.style.removeProperty("--sc-bg");
    chip.style.removeProperty("--sc-ring");
    if (next === undefined) next = nextVisualPhase(state.vsessions, now);
    const mins = next ? Math.max(0, Math.floor((next.start * 1000 - now) / 60000)) : 0;
    text.textContent = next ? `Fuera · ${next.name} en ${mins}m` : "Fuera de sesión";
    chip.title = next ? `Próxima: ${next.name} (${next.hours}, hora NY) en ${mins} min` : "Sin sesiones activas";
  }
}

function renderSession(s) {
  if (!s) return;
  const now = Date.now();
  const active = s.active; // ventana medida por el analista (no cambia)
  const phase = currentVisualPhase(state.vsessions, now);
  const next = phase ? null : nextVisualPhase(state.vsessions, now);
  renderSessionChip(s, phase, next);
  $("sessionStatus").textContent = phase ? phase.name : "Fuera";
  $("sessionStatus").classList.toggle("gray", !phase);
  if (phase) {
    const rem = Math.max(0, Math.floor((phase.end * 1000 - now) / 60000));
    $("sessionNow").textContent = `${phase.name} · quedan ${rem} min (${phase.hours} NY)`;
    $("sessionCountdown").textContent = active?.range != null
      ? `Rango ${fmtPrice(active.range)} pts · ${active.elapsed_min} min transcurridos`
      : "Horario de Nueva York";
  } else {
    const mins = next ? Math.max(0, Math.floor((next.start * 1000 - now) / 60000)) : 0;
    $("sessionNow").textContent = next ? `Fuera · ${next.name} en ${mins} min` : "Fuera de sesión";
    $("sessionCountdown").textContent = scheduleSummary(state.vsessions);
  }
  const order = [
    ["asia", "Asia"], ["londres", "Londres"], ["ny", "NY"], ["caja", "Caja"]
  ];
  const av = s.averages || {};
  const maxRange = Math.max(1, ...order.map(([k]) => av[k]?.range || 0));
  $("sessionBars").innerHTML = order.map(([k, lab]) => {
    const a = av[k];
    const val = a?.range;
    return `<div class="session-bar"><b>${lab}</b><span>${val != null ? fmtPrice(val) : "—"}</span><i><em style="width:${val ? Math.round(val / maxRange * 100) : 0}%"></em></i></div>`;
  }).join("");
}

function renderStructure(smc) {
  if (!smc) return;
  const bias = smc.bias || "neutral";
  $("structureBias").textContent = bias;
  $("structureBias").classList.toggle("gray", bias === "neutral");
  $("structureText").textContent = smc.summary || "";
  const evs = (smc.events || []).slice(-3).reverse();
  $("structureEvents").innerHTML = evs.length ? evs.map((e) => {
    const up = e.dir === "up";
    return `<div class="event-row"><span class="tag ${e.type === "CHoCH" ? "choch" : "bos"}">${e.type}</span><span>${up ? "alcista" : "bajista"}</span><time>${nyTime(e.time)}</time><span class="px">${fmtPrice(e.level)}</span></div>`;
  }).join("") : '<div class="empty">Sin eventos recientes.</div>';
}

function renderZones(smc, quote) {
  if (!smc) return;
  const spot = quote?.mid || smc.price || 0;
  const all = [];
  for (const z of smc.orderBlocks || []) all.push({ ...z, kind: "OB" });
  for (const z of smc.fvgs || []) all.push({ ...z, kind: "FVG" });
  all.sort((a, b) => Math.abs((a.mid || 0) - spot) - Math.abs((b.mid || 0) - spot));
  const selected = all.filter((z) => z.status !== "mitigada").slice(0, 5);
  $("zonesCount").textContent = selected.length;
  $("zonesList").innerHTML = selected.length ? selected.map((z) => {
    const bull = z.dir === "bull";
    return `<div class="zone-row" title="${z.kind} ${bull ? "alcista" : "bajista"} · ${z.status}">
      <span class="dir ${bull ? "bull" : "bear"}"></span>
      <span><span class="zname">${z.kind} ${bull ? "▲" : "▼"}</span><span class="zmeta"> · ${z.status}</span></span>
      <span class="zrange">${fmtPrice(z.bottom)}–${fmtPrice(z.top)}</span>
    </div>`;
  }).join("") : '<div class="empty">Sin zonas sin mitigar.</div>';
}

function renderBox(box) {
  if (!box) return;
  const b = box.today || box.latest;
  if (!b) { $("boxStatus").textContent = "—"; $("boxCard").innerHTML = '<div class="empty">Sin caja reciente.</div>'; return; }
  $("boxStatus").textContent = b.status;
  $("boxStatus").classList.toggle("gray", !b.breakout);
  const br = b.breakout;
  const stats = {};
  for (const key of ["sl_box", "sl_candle", "sl_fixed"]) {
    const vals = (box.rows || []).map((r) => r.breakout?.[`result_${key}`]).filter((x) => x === "ganada" || x === "perdida");
    const wins = vals.filter((x) => x === "ganada").length;
    stats[key] = vals.length ? `${wins}/${vals.length}` : "—";
  }
  $("boxCard").innerHTML = `
    <div class="box-line"><span>${esc(b.date)} · ${esc(box.windows)}</span><b>${fmtPrice(b.low)} – ${fmtPrice(b.high)}</b></div>
    <div class="box-line"><span>Rango caja</span><b>${fmtPrice(b.range)}</b></div>
    ${br ? `<div class="box-status ${br.dir === "long" ? "long" : "short"}">
      <b>${b.status}</b> · entrada ${fmtPrice(br.entry)}<br>
      SL caja ${fmtPrice(br.sl_box)} · SL fijo ${fmtPrice(br.sl_fixed)}<br>
      Resultados 1:1: caja ${stats.sl_box} · vela ${stats.sl_candle} · fijo ${stats.sl_fixed}
    </div>
    <div class="box-line" style="margin-top:5px"><span>Alertas</span><span>
      <button class="ghost-btn" data-box-alert="high">Máx ${fmtPrice(b.high)}</button>
      <button class="ghost-btn" data-box-alert="low">Mín ${fmtPrice(b.low)}</button>
    </span></div>` : `<div class="box-status">${b.status}. Se opera la ruptura con cierre fuera de la caja; SL fijo o extremo de caja/vela.</div>`}`;
}

function renderLevels(levels) {
  if (!levels) return;
  const list = (levels.levels || []).slice(0, 7);
  $("levelsCount").textContent = list.length;
  $("levelsList").innerHTML = list.length ? list.map((l) => {
    const high = ["pdh", "box", "session", "week", "day"].includes(l.source) && (l.side === "arriba" || l.kind === "pdh");
    return `<div class="level-row ${high ? "high" : "low"}" data-level="${l.price}" title="Clic para dibujar una línea horizontal">
      <span class="lname">${esc(l.label)}</span>
      <span class="lprice">${fmtPrice(l.price)}</span>
      <span class="ldist">${l.distance != null ? fmtSigned(l.distance) : ""}</span>
    </div>`;
  }).join("") : '<div class="empty">Sin niveles.</div>';
}

function renderAnalystMini(a) {
  if (!a) return;
  const st = { listo: "zona activa", esperar: "esperando", neutral: "sin dirección" }[a.state] || a.state;
  $("sideAnalystState").textContent = st;
  $("sideAnalystConf").textContent = `${a.quality || "—"} · ${a.confidence}%`;
  $("sideAnalystHeadline").textContent = a.headline;
  $("sideAnalystBias").textContent = `sesgo ${a.bias}${a.htf?.alignment ? ` · HTF ${a.htf.alignment}` : ""}`;
  $("sideAnalystRr").textContent = a.rr != null
    ? `${a.setup?.name || "Plan"}${a.setup?.validado ? " ✓" : a.setup?.historial ? " ⚠" : ""} · R:R ${fmtPrice(a.rr, 2)}`
    : (a.setup?.name || "sin plan");
  $("sideAnalyst").title = (a.warnings || []).join(" · ") || a.narrative || "";
}

/* ------------------------------------------------------------------ legend */
function emphasizeLegend() { /* placeholder */ }

function updateOHLC(c) {
  const el = $("ohlcStrip");
  if (!el) return;
  if (!c) { el.hidden = true; return; }
  el.hidden = false;
  const pct = c.open ? (c.close - c.open) / c.open * 100 : 0;
  el.innerHTML = `<span><em>O</em> ${px(c.open)}</span><span><em>H</em> ${px(c.high)}</span><span><em>L</em> ${px(c.low)}</span><span><em>C</em> <b class="${pct >= 0 ? "up" : "down"}">${px(c.close)}</b></span><span class="${pct >= 0 ? "up" : "down"}">${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%</span>`;
}

/* ------------------------------------------------------------------ live */
let pendingCtx = null;
function onTick(msg) {
  if (!msg?.quote) return;
  if (state.replay.active) return; // el replay manda: no mezclar cotización viva
  const q = msg.quote;
  state.quote = q;
  updateHeader(q);
  checkAlerts(q.mid);
  if (state.replay.active) return;
  if (msg.bar) {
    const changed = view.updateBar(msg.bar);
    state.candles = view.candles;
    updateOHLC(msg.bar);
    if (changed) {
      clearTimeout(pendingCtx);
      pendingCtx = setTimeout(() => refreshContext(), 1800);
    }
  }
}

function checkAlerts(price, symbol = state.symbol) {
  if (price == null) return;
  const sym = symbol || state.symbol;
  const prev = state.lastPrices[sym];
  state.lastPrices[sym] = price;
  if (prev == null) return;
  let changed = false;
  for (const a of state.alerts) {
    if (!a.enabled) continue;
    if ((a.symbol || "XAUUSD") !== sym) continue;
    const hit = a.dir === "above" ? prev < a.price && price >= a.price : prev > a.price && price <= a.price;
    if (hit) {
      a.enabled = false;
      a.triggeredAt = Date.now();
      changed = true;
      const nd = a.digits ?? (sym === state.symbol ? pdigits() : 2);
      toast(`Alerta: ${sym} ${a.dir === "above" ? "cruzó por encima de" : "cruzó por debajo de"} ${fmtPrice(a.price, nd)}`, "green");
      try {
        if (window.Notification?.permission === "granted") new Notification(`OroDesk · ${sym}`, { body: `Precio ${fmtPrice(price, nd)} · alerta ${fmtPrice(a.price, nd)}`, tag: a.id });
      } catch {}
    }
  }
  if (changed) { saveLS("orodesk.alerts", state.alerts); renderAlertsModal(); }
}

async function pollOtherAlerts() {
  const syms = [...new Set(state.alerts.filter((a) => a.enabled).map((a) => a.symbol || "XAUUSD"))].filter((sym) => sym !== state.symbol);
  for (const sym of syms) {
    try {
      const q = await getJSON(`/api/quote?symbol=${encodeURIComponent(sym)}`);
      if (q?.mid != null) checkAlerts(q.mid, sym);
    } catch {}
  }
}

/* ------------------------------------------------------------------ clock */
function setupClock() {
  tickClock();
}

function updateCandleCounter() {
  const el = $("candleCounter");
  if (!el) return;
  const candles = view?.candles;
  if (state.replay.active || !candles?.length) { el.hidden = true; return; }
  const sec = TF_SECONDS[state.tf] || 300;
  const last = candles[candles.length - 1];
  const remain = sec - (Math.floor(Date.now() / 1000) - last.time);
  if (remain <= 0 || remain > sec) { el.hidden = true; return; }
  const mm = Math.floor(remain / 60);
  const label = mm > 0 ? `${mm}:${String(remain % 60).padStart(2, "0")}` : `${remain}s`;
  el.textContent = label;
  el.classList.toggle("urgent", remain <= 10);
  el.hidden = false;
}

function tickClock() {
  const p = nyParts(Date.now());
  const hh = String(p.h).padStart(2, "0");
  const mm = String(p.min).padStart(2, "0");
  const ss = String(p.s).padStart(2, "0");
  $("clock").textContent = `${hh}:${mm}`;
  $("sideClock").textContent = `${hh}:${mm}:${ss}`;
  updateCandleCounter();
  if (state.replay.active) {
    const c = state.replay.all[state.replay.idx];
    if (c) $("rpTime").textContent = nyDateTime(c.time);
    return;
  }
  const sessions = state.context?.sessions;
  const active = sessions?.active;
  const now = Date.now();
  // Franjas visuales configurables (hora NY): se recalculan cada segundo para que
  // el chip, el panel y el cuenta-atrás cambien solos al entrar/salir de cada solape.
  const phase = currentVisualPhase(state.vsessions, now);
  const next = phase ? null : nextVisualPhase(state.vsessions, now);
  renderSessionChip(sessions, phase, next);
  if ($("sessionStatus")) {
    $("sessionStatus").textContent = phase ? phase.name : "Fuera";
    $("sessionStatus").classList.toggle("gray", !phase);
    if (phase) {
      const remMin = Math.max(0, Math.floor((phase.end * 1000 - now) / 60000));
      $("sessionNow").textContent = `${phase.name} · quedan ${remMin} min (${phase.hours} NY)`;
    } else {
      const mins = next ? Math.max(0, Math.floor((next.start * 1000 - now) / 60000)) : 0;
      $("sessionNow").textContent = next ? `Fuera · ${next.name} en ${mins} min` : "Fuera de sesión";
    }
  }
  if (phase) {
    const rem = Math.max(0, Math.floor((phase.end * 1000 - now) / 1000));
    const extra = active?.key === "ny" && active?.range != null ? ` · rango ${fmtPrice(active.range)} pts` : "";
    $("sessionCountdown").textContent = rem > 0 ? `Quedan ${Math.floor(rem / 60)}:${String(rem % 60).padStart(2, "0")} · ${phase.name}${extra}` : "Cambiando de sesión…";
  } else if (next) {
    const rem = Math.max(0, Math.floor((next.start * 1000 - now) / 1000));
    $("sessionCountdown").textContent = rem > 0 ? `Próxima: ${next.name} en ${Math.floor(rem / 60)}:${String(rem % 60).padStart(2, "0")}` : "Cambiando de sesión…";
  } else {
    $("sessionCountdown").textContent = "Sin sesión activa";
  }
}

/* ------------------------------------------------------------------ popovers */
function positionPop(pop, anchor) {
  const r = anchor.getBoundingClientRect();
  const w = pop.offsetWidth || 220, h = pop.offsetHeight || 240;
  let left = clamp(r.right - w, 8, window.innerWidth - w - 8);
  let top = r.bottom + 6;
  if (top + h > window.innerHeight - 8) top = Math.max(8, r.top - h - 6);
  pop.style.left = left + "px";
  pop.style.top = top + "px";
}
function togglePop(pop, anchor) {
  if (!pop || !anchor) return;
  if (openPop === pop) { closePops(); return; }
  closePops();
  pop.classList.remove("mobile-sheet");
  pop.hidden = false;
  positionPop(pop, anchor);
  openPop = pop;
  openPopAnchor = anchor;
}
function closePops() {
  if (openPop) {
    openPop.hidden = true;
    openPop.classList.remove("mobile-sheet");
  }
  openPop = null;
  openPopAnchor = null;
}
function openMobileToolsPop(id) {
  const pop = $(id);
  if (!pop) return;
  closePops();
  pop.hidden = false;
  pop.classList.add("mobile-sheet");
  openPop = pop;
  openPopAnchor = null;
}
function closeMobileTools() {
  const mt = $("mobileTools");
  if (mt) mt.hidden = true;
}
function closeMenus() {
  ["lineMenu", "zoneMenu", "moreMenu"].forEach((id) => { const e = $(id); if (e) e.hidden = true; });
}

/* ------------------------------------------------------------------ modals */
function openModal(id) {
  closePops(); closeMenus();
  const m = $(id); if (m) m.hidden = false;
}
function closeModal(id) { const m = $(id); if (m) m.hidden = true; }
function closeTopModal() {
  const open = $$(".modal").filter((m) => !m.hidden);
  if (open.length) { open[open.length - 1].hidden = true; return true; }
  return false;
}

/* ------------------------------------------------------------------ tools */
function setTool(tool, opts = {}) {
  if (tool === "class") { openModal("helpModal"); return; }
  state.tool = tool;
  view.setTool(tool);
  $$("[data-tool]").forEach((b) => b.classList.toggle("on", b.dataset.tool === tool));
  const groupLine = ["trend", "horizontal", "ray", "vertical", "channel"].includes(tool);
  const groupZone = ["rect", "fib", "position"].includes(tool);
  $("toolLines").classList.toggle("on", groupLine);
  $("toolZones").classList.toggle("on", groupZone);
  $("drawHint").hidden = tool === "pointer" || tool === "zoom";
  $("drawHint").textContent = tool === "position"
    ? "Clic 1: entrada · Clic 2: stop · Clic 3: objetivo · Esc cancela"
    : tool === "channel" ? "Clic 1: A · Clic 2: B (base) · Clic 3: C (ancho) · Esc cancela"
    : tool === "measure" ? "Clic 1 y clic 2 para medir · Esc cancela"
    : tool === "text" ? "Haz clic donde quieras la nota"
    : tool === "fib" ? "Clic 1 y clic 2 para trazar el Fibonacci"
    : "Haz clic para colocar · Esc cancela";
  closeMenus();
  if (!opts.keepMobile) {
    // en móvil cerramos la barra después de elegir herramienta
    if (window.innerWidth <= 860 && tool !== "pointer") $("drawbar").classList.remove("mobile-open");
  }
}
function updateDrawbar() {
  $("drawbar").classList.toggle("collapsed", !!state.drawbarCollapsed);
}

/* ------------------------------------------------- propiedades de la figura seleccionada */
const DRAW_SWATCHES = ["#7a1fe0", "#0c9b62", "#e5484d", "#0891b2", "#f0a020", "#d96c00", "#16131d", "#8b8597"];
const DRAW_WIDTHS = [1.5, 2.5, 4];

/* ------------------------------------------------- imán / magnet */
function updateMagnetUI() {
  const d = view.drawings;
  const on = !!d.magnetOn;
  const b = $("toolMagnet");
  if (b) {
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
    b.title = `Imán ${on ? "activo" : "apagado"} (M) · ${d.magnetPx} px`;
  }
  const t = $("dpMagToggle");
  if (t) { t.classList.toggle("on", on); t.setAttribute("aria-pressed", on ? "true" : "false"); }
  const st = $("dpMagState");
  if (st) st.textContent = on ? "activo" : "apagado";
}
function setMagnetPx(px, normalizeInput = false) {
  const v = view.drawings.setMagnetPx(px);
  state.magnetPx = v;
  saveLS("orodesk.magnetPx", v);
  updateMagnetUI();
  if (normalizeInput) { const inp = $("dpMagPx"); if (inp) inp.value = v; }
  return v;
}
function toggleMagnet(force) {
  state.magnet = typeof force === "boolean" ? force : !view.drawings.magnetOn;
  saveLS("orodesk.magnet", state.magnet);
  view.drawings.setMagnet(state.magnet, state.magnetPx);
  updateMagnetUI();
  toast(state.magnet ? `Imán activado · ${view.drawings.magnetPx} px` : "Imán desactivado", state.magnet ? "green" : "info");
  return state.magnet;
}

function renderDrawProps(it) {
  const tb = $("drawProps");
  if (!tb) return;
  if (!it || view.drawings.hidden) { tb.hidden = true; return; }
  const isFib = it.type === "fib";
  const isChannel = it.type === "channel";
  const isPos = it.type === "position";
  const posProjVal = Math.round(+it.projection) > 0 ? Math.min(1000, Math.round(+it.projection)) : 20;
  const posLotsVal = +it.lots > 0 ? Math.min(1000, +it.lots) : 0.1;
  const tpCount = isPos ? Math.max(0, (it.points?.length || 0) - 2) : 0;
  const levels = Array.isArray(it.levels) && it.levels.length ? it.levels : FIB_LEVELS;
  const magOn = !!view.drawings.magnetOn;
  const magPx = view.drawings.magnetPx;
  tb.innerHTML = `
    <div class="dp-row">${DRAW_SWATCHES.map((c) => `<button class="dp-sw${it.color === c ? " on" : ""}" data-c="${c}" style="background:${c}" title="Color de la figura"></button>`).join("")}</div>
    <div class="dp-row">
      ${DRAW_WIDTHS.map((w) => `<button class="dp-w${+it.width === w ? " on" : ""}" data-w="${w}" title="Grosor"><i style="width:${Math.round(3 + w * 1.7)}px;height:${Math.round(3 + w * 1.7)}px"></i></button>`).join("")}
      <span class="dp-sep"></span>
      <button class="dp-del" id="dpDel" title="Borrar figura (Supr)"><svg class="ico"><use href="#i-trash"/></svg></button>
    </div>
    <div class="dp-row dp-mag">
      <button class="dp-magbtn${magOn ? " on" : ""}" id="dpMagToggle" aria-pressed="${magOn ? "true" : "false"}" title="Imán: engancha el punto al OHLC más cercano (M)"><svg class="ico"><use href="#i-magnet"/></svg></button>
      <span class="dp-maglb">Imán <b id="dpMagState">${magOn ? "activo" : "apagado"}</b></span>
      <input type="number" id="dpMagPx" min="3" max="60" step="1" value="${magPx}" title="Distancia del imán en píxeles"><span class="dp-maglb">px</span>
    </div>
    ${isFib ? `<div class="dp-lt">Niveles Fibonacci</div><div class="dp-levels">${levels.map((l, i) => `
      <label class="dp-lv"><input type="checkbox" data-on="${i}" ${l.on !== false ? "checked" : ""}><input type="number" step="0.001" min="-5" max="5" data-v="${i}" value="${l.v}"><i style="background:${l.color || FIB_LEVELS[i]?.color || "#9aa0aa"}"></i><span>${(l.v * 100).toFixed(1)}%</span></label>`).join("")}</div>` : ""}
    ${isChannel ? `<label class="dp-lv dp-opt"><input type="checkbox" id="dpMedian" ${it.median !== false ? "checked" : ""}><span>Línea mediana</span></label>` : ""}
    ${isPos ? `<div class="dp-lt">Posición · XAUUSD (1 lote = 100 oz)</div>
    <label class="dp-field"><span>Proyección (velas)</span><input type="number" id="dpPosProj" min="1" max="1000" step="1" value="${posProjVal}" title="Velas a la derecha de la entrada que se dibuja la caja"></label>
    <label class="dp-field"><span>Lotes</span><input type="number" id="dpPosLots" min="0.01" max="1000" step="0.01" value="${posLotsVal}" title="Tamaño de la posición en lotes"></label>
    <div class="dp-posbtns">
      <button class="dp-posbtn" id="dpAddTp" title="Añadir otro objetivo (TP)">+ TP</button>
      <button class="dp-posbtn" id="dpDelTp" ${tpCount <= 1 ? "disabled" : ""} title="Quitar el último objetivo">− TP</button>
    </div>` : ""}
  `;
  tb.hidden = false;
  // Anclada al primer punto de la figura, sin salirse de la ventana.
  const cr = view.overlay.getBoundingClientRect();
  const x = view.xForTime(it.points[0]?.time), y = view.yForPrice(it.points[0]?.price);
  if (x == null || y == null) { tb.hidden = true; return; }
  const w = tb.offsetWidth, h = tb.offsetHeight;
  let left = cr.left + x - w / 2, top = cr.top + y - h - 14;
  left = Math.max(8, Math.min(window.innerWidth - w - 8, left));
  if (top < 8) top = cr.top + y + 16;
  top = Math.max(8, Math.min(window.innerHeight - h - 8, top));
  tb.style.left = left + "px";
  tb.style.top = top + "px";
  tb.querySelectorAll(".dp-sw").forEach((b) => b.addEventListener("click", () => view.drawings.updateSelected({ color: b.dataset.c })));
  tb.querySelectorAll(".dp-w").forEach((b) => b.addEventListener("click", () => view.drawings.updateSelected({ width: +b.dataset.w })));
  $("dpDel")?.addEventListener("click", () => view.drawings.removeSelected());
  $("dpMagToggle")?.addEventListener("click", () => toggleMagnet());
  const magInp = $("dpMagPx");
  if (magInp) {
    magInp.addEventListener("input", () => { const v = parseFloat(magInp.value); if (Number.isFinite(v)) setMagnetPx(v); });
    magInp.addEventListener("change", () => setMagnetPx(magInp.value, true));
    magInp.addEventListener("keydown", (e) => { if (e.key === "Enter") magInp.blur(); });
  }
  if (isFib) {
    const readLevels = () => {
      const arr = levels.map((l, i) => {
        const on = tb.querySelector(`[data-on="${i}"]`).checked;
        let v = parseFloat(tb.querySelector(`[data-v="${i}"]`).value);
        if (!Number.isFinite(v)) v = l.v;
        return { v, on, color: l.color || FIB_LEVELS[i]?.color || "#9aa0aa" };
      });
      view.drawings.updateSelected({ levels: arr });
    };
    tb.querySelectorAll("[data-on]").forEach((el) => el.addEventListener("change", readLevels));
    tb.querySelectorAll("[data-v]").forEach((el) => el.addEventListener("change", readLevels));
  }
  if (isChannel) $("dpMedian")?.addEventListener("change", (e) => view.drawings.updateSelected({ median: e.target.checked }));
  if (isPos) {
    const projInp = $("dpPosProj"), lotsInp = $("dpPosLots");
    projInp?.addEventListener("change", () => {
      let n = Math.round(parseFloat(projInp.value));
      if (!Number.isFinite(n) || n < 1) n = 20;
      view.drawings.updateSelected({ projection: Math.min(1000, n) });
    });
    lotsInp?.addEventListener("change", () => {
      let l = parseFloat(lotsInp.value);
      if (!Number.isFinite(l) || l <= 0) l = 0.1;
      view.drawings.updateSelected({ lots: Math.min(1000, Math.max(0.01, Math.round(l * 100) / 100)) });
    });
    [projInp, lotsInp].forEach((inp) => inp?.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); inp.blur(); } }));
    $("dpAddTp")?.addEventListener("click", () => {
      const cur = view.drawings.items.find((x) => x.id === view.drawings.selected);
      if (!cur || cur.type !== "position" || cur.points.length < 3) return;
      const raw = cur.points, en = raw[0], sl = raw[1], tps = raw.slice(2), last = tps[tps.length - 1];
      const nd = Number.isFinite(+view.digits) ? +view.digits : 2;
      const risk = Math.abs(en.price - sl.price);
      const dir = Math.sign(last.price - en.price) || Math.sign(en.price - sl.price) || 1;
      const step = Math.abs(last.price - en.price) || risk;
      const price = +(last.price + dir * Math.max(step, risk)).toFixed(nd);
      if (!(price > 0)) return;
      view.drawings.updateSelected({ points: [...raw.map((p) => ({ ...p })), { time: en.time, price }] });
    });
    $("dpDelTp")?.addEventListener("click", () => {
      const cur = view.drawings.items.find((x) => x.id === view.drawings.selected);
      if (!cur || cur.type !== "position" || cur.points.length <= 3) return;
      view.drawings.updateSelected({ points: cur.points.slice(0, -1).map((p) => ({ ...p })) });
    });
  }
}
function toggleDrawingsHidden() {
  const hidden = !view.drawings.hidden;
  view.setDrawingsHidden(hidden);
  const use = $("toolEye").querySelector("use");
  use.setAttribute("href", hidden ? "#i-eye-off" : "#i-eye");
  $("toolEye").classList.toggle("on", hidden);
  state.layers.drawings = !hidden;
  saveLS("orodesk.layers", state.layers);
  renderLayersChecks();
}

function addDrawing(item) {
  const d = view.drawings;
  d.snapshot();
  d.items.push({ id: "d" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), color: "#7a1fe0", ...item });
  d.emit(); d.view.draw();
  state.drawings = d.items;
}
function addHorizontal(price) {
  const last = state.candles[state.candles.length - 1];
  addDrawing({ type: "horizontal", points: [{ time: last?.time || Math.floor(Date.now() / 1000), price: +price }] });
  toast(`Línea horizontal en ${fmtPrice(price)}`, "info");
}
function addBoxDrawing() {
  const b = state.context?.box?.today || state.context?.box?.latest;
  if (!b) return toast("No hay caja NY reciente.", "red");
  addDrawing({ type: "rect", points: [{ time: b.start, price: b.high }, { time: b.end, price: b.low }], color: "#d69e19" });
  toast("Caja NY marcada en el gráfico.", "green");
}
function addObDrawing() {
  const z = state.context?.smc?.orderBlocks?.[state.context.smc.orderBlocks.length - 1];
  if (!z) return toast("No hay order block activo.", "red");
  const sec = TF_SECONDS[state.tf] || 300;
  addDrawing({ type: "rect", points: [{ time: z.time, price: z.top }, { time: z.time + sec * 10, price: z.bottom }], color: z.dir === "bull" ? "#0c9b62" : "#e5484d" });
  toast(`Order block ${z.dir === "bull" ? "alcista" : "bajista"} marcado.`, "green");
}

/* Marca el plan del analista (entrada, stop, objetivo) como una sola figura
   de posición, SOLO cuando el usuario lo pide. Queda fija en el gráfico (no se
   mueve con el precio). Cada plan nuevo REEMPLAZA al anterior: nunca se acumulan. */
function addScenarioDrawing() {
  /* Mapa del analista en el gráfico (tag "scenario"; cada pedido reemplaza al anterior).
     - Plan operable (zona + setup validado): la zona y la entrada/stop/objetivo.
     - Si no hay setup validado: solo las áreas que vigila, SIN entrada ni stop. */
  const a = state.context?.analyst;
  const smc = state.context?.smc || {};
  const last = state.candles[state.candles.length - 1];
  if (!a || !last) { toast("El analista aún está cargando.", "info"); return { kind: "none" }; }
  const sec = TF_SECONDS[state.tf] || 300;
  const t0 = last.time, px = last.close;
  const items = [];
  const zone = (z, color, label) => {
    items.push({ type: "rect", color, points: [{ time: t0 - sec * 40, price: z.top }, { time: t0 + sec * 30, price: z.bottom }] });
    items.push({ type: "text", color, text: label, points: [{ time: t0 - sec * 38, price: z.top }] });
  };
  const long = a.direction === "long";
  const az = a.zone && a.zone.top != null ? a.zone : null;
  const operable = !!(az && a.setup?.validado && a.entry != null && a.invalid != null && a.target != null);
  let kind = "none", info = "";
  if (operable) {
    kind = "plan";
    const col = long ? "#0c9b62" : "#e5484d";
    zone(az, col, `${long ? "Compra" : "Venta"} · ${az.type === "order_block" ? "OB" : "FVG"} · ${a.setup.name}`);
    items.push({ type: "position", color: col, projection: 20, lots: 0.1,
      points: [{ time: t0, price: a.entry }, { time: t0, price: a.invalid }, { time: t0, price: a.target }] });
    info = `${fmtPrice(az.bottom)}–${fmtPrice(az.top)}`;
  } else {
    const seen = new Set(), cands = [];
    const add = (z, ob) => {
      if (!z || z.top == null || z.bottom == null || String(z.status || "").toLowerCase() === "mitigada") return;
      const k = `${z.top}|${z.bottom}`;
      if (seen.has(k)) return;
      seen.add(k);
      const mid = (z.top + z.bottom) / 2;
      if (Math.abs(mid - px) / px > 0.02) return;
      cands.push({ ...z, ob, mid });
    };
    if (az) add({ ...az, dir: az.dir }, az.type === "order_block");
    for (const z of smc.orderBlocks || []) add(z, true);
    for (const z of smc.fvgs || []) add(z, false);
    const near = (list) => list.sort((x, y) => Math.abs(x.mid - px) - Math.abs(y.mid - px))[0];
    const buy = near(cands.filter((z) => z.dir === "bull" && z.mid <= px + 1e-9));
    const sell = near(cands.filter((z) => z.dir === "bear" && z.mid >= px - 1e-9));
    for (const z of [buy, sell]) {
      if (!z) continue;
      zone(z, z.dir === "bull" ? "#0c9b62" : "#e5484d", `Vigilo ${z.dir === "bull" ? "compra" : "venta"} · ${z.ob ? "OB" : "FVG"} · aún sin entrada`);
      info += `${info ? " y " : ""}${z.dir === "bull" ? "compra" : "venta"} ${fmtPrice(z.bottom)}–${fmtPrice(z.top)}`;
    }
    const up = a.liquidity?.above?.[0], dn = a.liquidity?.below?.[0];
    for (const l of [up, dn]) if (l?.price != null) items.push({ type: "horizontal", color: "#d9890c", points: [{ time: t0, price: +l.price }] });
    if (buy || sell) kind = "watch";
  }
  if (kind === "none") {
    toast("No veo zonas cerca del precio para marcar ahora.", "info");
    return { kind };
  }
  if (state.layers.drawings === false) {
    state.layers.drawings = true;
    saveLS("orodesk.layers", state.layers);
    view.setLayers(state.layers);
    renderLayersChecks();
  }
  const d = view.drawings;
  d.snapshot();
  d.items = d.items.filter((x) => x.tag !== "scenario");
  for (const it of items) d.items.push({ id: "d" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), tag: "scenario", ...it });
  d.emit();
  d.view.draw();
  state.drawings = d.items;
  toast(kind === "plan"
    ? `Plan marcado: zona ${info} · entrada ${fmtPrice(a.entry)} · SL ${fmtPrice(a.invalid)} · TP ${fmtPrice(a.target)}`
    : `Zonas vigiladas marcadas: ${info}. Sin entrada todavía.`, kind === "plan" ? "green" : "info");
  return { kind, info };
}

function clearScenarioDrawing() {
  const d = view.drawings;
  const n = d.items.filter((x) => x.tag === "scenario").length;
  if (!n) return toast("No hay plan marcado en el gráfico.", "info");
  d.snapshot();
  d.items = d.items.filter((x) => x.tag !== "scenario");
  d.emit();
  d.view.draw();
  state.drawings = d.items;
  toast("Plan quitado del gráfico.", "green");
}

/* ------------------------------------------------------------------ indicators */
const CAT_ORDER = ["Tendencia", "Volatilidad", "Osciladores", "Volumen"];
function activeFor(id) { return state.indicators.filter((i) => i.id === id); }
function saveIndicators() {
  saveLS("orodesk.indicators", state.indicators);
  view.setIndicators(state.indicators);
  renderLegend(lastLegend);
  if (!$("indModal").hidden) renderIndicatorsModal();
}
let lastLegend = [];
function toggleIndicator(id) {
  const cat = catFor(id); if (!cat) return;
  const act = activeFor(id);
  if (cat.multi) {
    const def = { ...cat.defaults };
    const same = act.find((i) => JSON.stringify(i.params) === JSON.stringify(def));
    if (same) state.indicators = state.indicators.filter((i) => i.uid !== same.uid);
    else state.indicators.push({ uid: "i" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), id, params: def });
  } else {
    if (act.length) state.indicators = state.indicators.filter((i) => i.id !== id);
    else state.indicators.push({ uid: "i" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), id, params: { ...cat.defaults } });
  }
  saveIndicators();
}
function removeIndicator(uid) {
  state.indicators = state.indicators.filter((i) => i.uid !== uid);
  saveIndicators();
}
function updateParam(uid, key, value) {
  const inst = state.indicators.find((i) => i.uid === uid);
  if (!inst) return;
  const cat = catFor(inst.id);
  const f = cat?.fields?.find((x) => x.key === key);
  let v = +value;
  if (!Number.isFinite(v)) return;
  if (f) v = clamp(v, f.min ?? -Infinity, f.max ?? Infinity);
  inst.params[key] = v;
  saveIndicators();
}
function renderLegend(items) {
  lastLegend = items || [];
  const el = $("indLegend");
  if (!el) return;
  const list = (items || []).filter((x) => x && x.label);
  el.innerHTML = list.map((x) => {
    const inst = state.indicators.find((i) => indicatorLabel(i) === x.label);
    return `<button class="lg" ${inst ? `data-uid="${inst.uid}"` : ""} title="Quitar indicador"><i style="background:${x.color}"></i>${esc(x.label)}${x.value != null ? `<b>${Number(x.value).toLocaleString("en-US", { maximumFractionDigits: Math.abs(x.value) < 10 ? 3 : 2 })}</b>` : ""}</button>`;
  }).join("");
  el.hidden = !list.length;
}

function renderIndicatorsModal() {
  const box = $("indList");
  if (!box) return;
  const q = state.indSearch.trim().toLowerCase();
  const match = (c) => !q || `${c.name} ${c.short} ${c.desc} ${c.aliases || ""}`.toLowerCase().includes(q);
  if (state.indTab === "chart") {
    if (!state.indicators.length) { box.innerHTML = '<div class="empty">No hay indicadores en el gráfico.</div>'; return; }
    box.innerHTML = state.indicators.map((inst, idx) => {
      const cat = catFor(inst.id); if (!cat) return "";
      return `<div class="ind-row on">
        <div class="ind-ava" style="color:${colorFor(inst, idx)}">${esc(cat.short.slice(0, 4))}</div>
        <div class="ind-main"><div class="ind-name">${esc(cat.name)}</div><div class="ind-desc">${esc(cat.desc)}</div></div>
        <button class="add" data-remove="${inst.uid}">Quitar</button>
      </div>
      <div class="ind-params">${cat.fields.map((f) => `<label class="ind-param">${esc(f.label)}<input type="number" data-uid="${inst.uid}" data-param="${f.key}" value="${inst.params[f.key] ?? cat.defaults[f.key] ?? ""}" min="${f.min ?? ""}" max="${f.max ?? ""}" step="${f.step ?? 1}"></label>`).join("")}</div>`;
    }).join("");
    return;
  }
  const groups = {};
  for (const c of CATALOG) {
    if (!match(c)) continue;
    if (state.indTab === "fav" && !state.favs.includes(c.id)) continue;
    if (state.indTab === "mine" && !activeFor(c.id).length && !state.favs.includes(c.id)) continue;
    (groups[c.cat] ||= []).push(c);
  }
  const html = CAT_ORDER.filter((g) => groups[g]?.length).map((g) => {
    return `<div class="ind-cat">${esc(g)}</div>` + groups[g].map((c) => {
      const act = activeFor(c.id);
      const on = act.length > 0;
      const fav = state.favs.includes(c.id);
      return `<div class="ind-row ${on ? "on" : ""}" data-cat="${c.id}">
        <div class="ind-ava">${esc(c.short.slice(0, 4))}</div>
        <div class="ind-main"><div class="ind-name">${esc(c.name)}${act.length > 1 ? ` <small style="color:#a7a1b3">×${act.length}</small>` : ""}</div><div class="ind-desc">${esc(c.desc)}</div></div>
        <button class="star ${fav ? "on" : ""}" data-star="${c.id}" title="Favorito"><svg class="ico"><use href="#i-star"/></svg></button>
        <button class="add ${on && !c.multi ? "on" : ""}" data-add="${c.id}">${on && !c.multi ? "Añadido" : "Añadir"}</button>
      </div>`;
    }).join("");
  }).join("");
  box.innerHTML = html || '<div class="empty">No encuentro ese indicador. Prueba con “EMA”, “RSI” o “volatilidad”.</div>';
}

/* ------------------------------------------------------------------ analyst */
function openAnalyst() {
  state.analystOpen = true;
  const p = $("analystPanel");
  p.hidden = false;
  p.classList.remove("min");
  renderAnalyst();
  setTimeout(() => $("analystInput")?.focus({ preventScroll: true }), 60);
}
function closeAnalyst() {
  state.analystOpen = false;
  $("analystPanel").hidden = true;
}
let statsCache = null;
async function loadStats(days = 120) {
  try {
    const d = await getJSON(`/api/stats?days=${days}`);
    if (d?.ok) statsCache = { ts: Date.now(), data: d };
    else statsCache = { ts: Date.now(), data: { ok: false, error: d?.error || "sin datos" } };
  } catch {
    statsCache = { ts: Date.now(), data: { ok: false, error: "servidor no responde" } };
  }
  return statsCache?.data;
}
function statsTableHtml() {
  const d = statsCache?.data;
  if (!d) return '<div class="empty">Calculando medición…</div>';
  if (!d.ok) return `<div class="empty">Medición no disponible: ${esc(d.error || "?")}</div>`;
  const rows = d.sesiones.map((s) => {
    const body = s.lineas.map((l) => `<tr${l.linea === "control" ? ' class="ctrl"' : ""}>
      <td>${esc(l.linea)}</td>
      <td>${l.toques ?? "—"}</td>
      <td>${l.respeta_pct != null ? l.respeta_pct + "%" : "—"}</td>
      <td>${l.retest_pct != null ? l.retest_pct + "%" : "—"}</td>
      <td>${l.retest_precio_pct != null ? l.retest_precio_pct + "%" : "—"}</td>
    </tr>`).join("");
    return `<tr class="sesion"><td colspan="5">${esc(s.nombre)}</td></tr>${body}`;
  }).join("");
  return `<table class="ap-stats">
    <thead><tr><th>Línea</th><th>Toques</th><th>Respecta</th><th>Retest</th><th>Retest real</th></tr></thead>
    <tbody>${rows}</tbody>
  </table>
  <div class="ap-zone-top" style="margin-top:8px"><span>Ventas medidas</span><b>${(d.velas || 0).toLocaleString("es")} velas M5 · ${fmtPrice(d.dias, 0)} días</b></div>`;
}

/* Resumen en dinero real: cuánto arriesgas, cuántos lotes y cuánto ganas/pierdes. */
function planMoneyHtml(a) {
  const acc = state.account || {};
  const cap = Math.max(0, +acc.capital || 0);
  const pct = Math.max(0, +acc.risk || 0);
  const riskAmount = cap * pct / 100;
  if (a.risk == null) return "";
  if (a.setup?.validado === false) return "";
  const lots = lotsFor(a.risk);
  const reward = riskAmount * (+a.rr || 0);
  return `<div class="ap-money">
      <div class="ap-money-row"><span>Arriesgas</span><b>${fmtPrice(riskAmount)} $ <em>· ${pct}% de ${fmtPrice(cap, 0)} $</em></b></div>
      <div class="ap-money-row"><span>Lotes a usar</span><b>${fmtPrice(lots, 2)} <em>lotes</em></b></div>
      <div class="ap-money-row"><span>Si toca el stop</span><b class="red">−${fmtPrice(riskAmount)} $</b></div>
      <div class="ap-money-row"><span>Si llega al objetivo</span><b class="green">+${fmtPrice(reward)} $</b></div>
    </div>`;
}

/* Ficha del especialista: qué setup es, su historial medido y si está validado. */
function specHtml(a) {
  const st = a.setup || {};
  const h = st.historial || a.historial;
  if (!h) {
    if (!st.name || st.name === "Sin zona" || st.name === "Ruptura bilateral") return "";
    return `<div class="ap-spec low">
      <div class="ap-spec-head"><span class="ap-spec-badge">⚠ Sin medir</span><b>${esc(st.name)}</b></div>
      <div class="ap-spec-note">Este setup no tiene historial medido: el analista no lo da por operable.</div>
    </div>`;
  }
  const ok = st.validado != null ? !!st.validado : !!h.seguro;
  const ventaja = h.ventaja != null ? h.ventaja : (h.win - h.be);
  return `<div class="ap-spec ${ok ? "ok" : "low"}">
    <div class="ap-spec-head"><span class="ap-spec-badge">${ok ? "✓ Setup probado" : "⚠ Muestra baja"}</span><b>${esc(st.name || "")}</b></div>
    <div class="ap-spec-stats">
      <span><b>${h.n}</b> trades</span>
      <span><b>${fmtPrice(h.win, 1)}%</b> acierto</span>
      <span><b>+${fmtPrice(h.r, 2)}R</b> medio</span>
      <span>necesita <b>${fmtPrice(h.be, 1)}%</b></span>
    </div>
    <div class="ap-spec-note">${ok
      ? `Ventaja de +${fmtPrice(ventaja, 1)} pts sobre el breakeven en 12 meses de oro. Datos medidos, no promesa.`
      : `Solo ${h.n} trades medidos (mínimo 60): aún no es muestra suficiente, así que no se da por seguro.`}</div>
  </div>`;
}

/* Tarjeta "Plan claro": veredicto en lenguaje llano + números del plan. */
function planCardHtml(a) {
  const hasPlan = a.entry != null && a.invalid != null && a.target != null;
  const isBuy = a.direction === "long";
  let key = "wait", label = "ESPERAR", why = "";
  if (a.state === "listo") {
    key = isBuy ? "buy" : "sell";
    label = isBuy ? "COMPRAR AHORA" : "VENDER AHORA";
    why = "El precio está dentro de la zona. Plan válido.";
  } else if (hasPlan && a.setup && a.setup.validado === false) {
    label = "NO OPERAR";
    why = "Hay zona, pero el setup no está validado (muestra baja). El analista solo opera setups probados.";
  } else if (!hasPlan) {
    label = a.state === "neutral" ? "SIN SESGO" : "ESPERAR";
    why = "No hay zona OB/FVG operable ahora mismo. El analista espera.";
  } else {
    label = "ESPERAR";
    why = isBuy
      ? `Compraría si el precio baja a ${fmtPrice(a.entry)}.`
      : `Vendería si el precio sube a ${fmtPrice(a.entry)}.`;
  }
  const tiles = hasPlan ? `
    <div class="ap-plan-grid">
      <div class="ap-plan-cell entry"><span>Entrada</span><b>${fmtPrice(a.entry)}</b></div>
      <div class="ap-plan-cell stop"><span>Stop</span><b>${fmtPrice(a.invalid)}</b></div>
      <div class="ap-plan-cell target"><span>Objetivo</span><b>${fmtPrice(a.target)}</b></div>
    </div>
    ${specHtml(a)}
    ${planMoneyHtml(a)}
    <div class="ap-plan-foot">
      <span class="ap-rr">R:R <b>${a.rr != null ? fmtPrice(a.rr, 2) : "—"}</b>${a.risk != null ? ` · riesgo ${fmtPrice(a.risk)}` : ""}</span>
      <button class="ap-cta" data-action="mark-scenario">${hasScenarioDrawing() ? "Actualizar plan en el gráfico" : "Marcar en el gráfico"}</button>
      ${hasScenarioDrawing() ? '<button class="ap-cta ghost" data-action="clear-scenario">Quitar plan marcado</button>' : ""}
      <button class="ap-cta ghost" data-action="open-account">Cambiar capital</button>
    </div>` : "";
  return `<div class="ap-plan ${key}">
    <div class="ap-plan-head"><span class="ap-verdict">${label}</span><span class="ap-plan-why">${esc(why)}</span></div>
    ${tiles}
  </div>`;
}

function renderAnalyst() {
  const body = $("analystBody");
  const a = state.context?.analyst;
  $("apTf").textContent = state.tf;
  if (!a) {
    body.innerHTML = '<div class="empty" style="color:#7f91ac">Esperando datos del motor…</div>';
    return;
  }
  const st = { listo: "Zona activa", esperar: "Esperando", neutral: "Sin sesgo" }[a.state] || a.state;
  const biasCls = a.direction === "long" ? "green" : a.direction === "short" ? "red" : "amber";
  const tabs = [["leer", "Leer"], ["operar", "Operar"], ["marcar", "Marcar"], ["alertas", "Alertas"], ["medir", "Medir"], ["aprender", "Aprender"]];
  const quality = a.quality || "C";
  const confBar = `<div class="ap-confbar ${a.confidence < 55 ? "low" : ""}"><i style="width:${clamp(a.confidence, 0, 100)}%"></i></div>`;
  const htfPills = (a.htf?.items || []).map((i) => {
    const cls = i.direction === "long" ? "up" : i.direction === "short" ? "down" : "";
    return `<span class="ap-htf ${cls}">${esc(i.tf)} <b>${esc(i.bias)}</b></span>`;
  }).join("");
  const confRows = (a.confluence?.items || []).map((i) => {
    const pct = i.max ? clamp((i.points / i.max) * 100, 0, 100) : 0;
    return `<div class="ap-conflist-row"><span class="cl">${esc(i.label)}</span><span class="cbar"><i style="width:${pct}%"></i></span><b>${i.points}/${i.max}</b></div>`;
  }).join("");
  const warnHtml = (a.warnings || []).length
    ? `<div class="ap-warnlist">${a.warnings.map((w) => `<div class="ap-warn">${esc(w)}</div>`).join("")}</div>`
    : "";
  let tab = "";
  if (state.analystTab === "leer") {
    tab = `<div class="ap-tab-body">
      <div class="ap-narrative" style="margin-top:0">${esc(a.narrative)}</div>
      <div class="ap-list">${(a.reasons || []).map((r) => `<div class="ap-list-row"><span class="bullet"></span><span>${esc(r)}</span></div>`).join("")}</div>
      <div class="ap-zone-card"><div class="ap-zone-top"><span>Rango de trabajo</span><b>${fmtPrice(a.levels?.rangeLow)} – ${fmtPrice(a.levels?.rangeHigh)}</b></div>
        <div class="ap-zone-bar"><i style="left:${clamp((a.levels?.pos ?? 0.5) * 100, 0, 100)}%"></i></div>
        <div class="ap-zone-top" style="margin-top:5px"><span>${esc(a.levels?.zone || "equilibrio")}</span><span>${a.levels?.pos != null ? (a.levels.pos * 100).toFixed(1) + "%" : ""} del rango</span></div>
      </div>
      <div class="ap-zone-card">
        <div class="ap-zone-top"><span>Temporalidades mayores</span><b>${esc(a.htf?.alignment || "—")}</b></div>
        <div class="ap-htf-row">${htfPills || '<span class="ap-htf">sin datos HTF</span>'}</div>
      </div>
      <div class="ap-zone-card">
        <div class="ap-zone-top"><span>Confluencia</span><b>${a.confluence?.score ?? a.confidence}/100 · ${quality}</b></div>
        ${confBar}
        <div class="ap-conflist">${confRows}</div>
      </div>
      <div class="ap-chiprow" style="margin-top:10px">
        <button class="ap-chip" data-prompt="¿Qué está pasando?">¿Qué está pasando?</button>
        <button class="ap-chip" data-prompt="¿Compro, vendo o espero?">¿Compro, vendo o espero?</button>
        <button class="ap-chip" data-prompt="Márcame el plan en el gráfico">Márcame en el gráfico</button>
        <button class="ap-chip" data-prompt="¿Cuántos lotes con mi riesgo?">¿Cuántos lotes?</button>
        <button class="ap-chip" data-prompt="¿Cuánto puedo ganar o perder?">¿Cuánto gano o pierdo?</button>
      </div>
      <div class="ap-disclaimer">${esc(a.disclaimer || "")}</div>
    </div>`;
  } else if (state.analystTab === "operar") {
    const zone = a.zone;
    const hp = a.setup?.historial;
    const histCard = hp ? `<div class="ap-zone-card">
      <div class="ap-zone-top"><span>Historial del setup · 12 meses oro</span><b style="color:${a.setup.validado ? "#5ee2a6" : "#f4c56a"}">${a.setup.validado ? "Probado ✓" : "Muestra baja ⚠"}</b></div>
      <div class="ap-zone-top"><span>Trades medidos</span><b>${hp.n}</b></div>
      <div class="ap-zone-top"><span>Acierto</span><b>${fmtPrice(hp.win, 1)}%</b></div>
      <div class="ap-zone-top"><span>R medio</span><b style="color:${hp.r > 0 ? "#5ee2a6" : "#ff9a9d"}">${hp.r > 0 ? "+" : ""}${fmtPrice(hp.r, 2)}R</b></div>
      <div class="ap-zone-top"><span>Breakeven (R:R ${fmtPrice(hp.rr, 2)})</span><b>${fmtPrice(hp.be, 1)}%</b></div>
      <div class="ap-zone-top"><span>Ventaja sobre breakeven</span><b>${hp.ventaja >= 0 ? "+" : ""}${fmtPrice(hp.ventaja != null ? hp.ventaja : hp.win - hp.be, 1)} pts</b></div>
    </div>` : "";
    tab = `<div class="ap-tab-body">
      <div class="ap-setup"><span>Setup</span><b>${esc(a.setup?.name || "-")} · ${quality}${a.setup?.validado ? " · probado ✓" : a.setup?.historial ? " · muestra baja ⚠" : ""}</b></div>
      ${warnHtml}
      <div class="ap-zone-card">
        <div class="ap-zone-top"><span>Entrada${a.state === "listo" ? "" : a.entry != null ? " · pendiente" : ""}</span><b>${a.entry != null ? fmtPrice(a.entry) : "—"}</b></div>
        <div class="ap-zone-top"><span>Stop / invalida</span><b>${a.invalid != null ? fmtPrice(a.invalid) : "—"}</b></div>
        <div class="ap-zone-top"><span>Objetivo · ${esc(a.target_label || "")}</span><b>${a.target != null ? fmtPrice(a.target) : "—"}</b></div>
        <div class="ap-zone-top" style="margin-top:5px"><span>R:R</span><b>${a.rr != null ? fmtPrice(a.rr, 2) : "—"} · ${a.confidence}% confianza</b></div>
        <div class="ap-zone-top"><span>Filtros</span><b style="color:${a.tradeable ? "#5ee2a6" : "#f4c56a"}">${a.tradeable ? "plan válido" : "no operar aún"}</b></div>
        <div class="ap-zone-top"><span>Spread</span><b style="color:${a.spread?.ok ? "#5ee2a6" : "#ff9a9d"}">${fmtPrice(a.spread?.value)} ${a.spread?.ok ? "· ok" : "· alto"}</b></div>
      </div>
      <div class="ap-zone-card">
        <div class="ap-zone-top"><span>Riesgo por trade</span><b>${fmtPrice(state.account.capital * state.account.risk / 100, 2)} $</b></div>
        <div class="ap-zone-top"><span>Lotes sugeridos</span><b>${a.risk ? fmtPrice(lotsFor(a.risk), 2) : "—"}</b></div>
        <div class="ap-zone-top"><span>Distancia al stop</span><b>${a.risk ? fmtPrice(a.risk) : "—"}</b></div>
        <div class="ap-zone-top"><span>Si toca el stop</span><b style="color:#ff9a9d">−${fmtPrice(state.account.capital * state.account.risk / 100, 2)} $</b></div>
        ${a.rr != null ? `<div class="ap-zone-top"><span>Si llega al objetivo</span><b style="color:#5ee2a6">+${fmtPrice(state.account.capital * state.account.risk / 100 * a.rr, 2)} $ · ${fmtPrice(a.rr, 2)}R</b></div>` : ""}
      </div>
      ${histCard}
      <div class="ap-actions">
        <button class="ap-action" data-action="mark-scenario">${hasScenarioDrawing() ? "Actualizar plan marcado" : "Marcar escenario"}</button>
        ${hasScenarioDrawing() ? '<button class="ap-action ghost" data-action="clear-scenario">Quitar plan marcado</button>' : ""}
        <button class="ap-action" data-action="alert-entry">Alerta en entrada</button>
        <button class="ap-action ghost" data-action="copy-plan">Copiar plan</button>
      </div>
      <div class="ap-disclaimer">Zona ${zone?.type ? (zone.type === "order_block" ? "order block" : zone.type) : "referencia"} ${zone?.status || ""}. El stop es una invalida estructural, no una garantía.</div>
    </div>`;
  } else if (state.analystTab === "marcar") {
    tab = `<div class="ap-tab-body">
      <div class="ap-chiprow">
        <button class="ap-chip" data-action="zoom-plan">Ir al plan</button>
        <button class="ap-chip" data-action="mark-scenario">Dibujar entrada/stop/objetivo</button>
        ${hasScenarioDrawing() ? '<button class="ap-chip" data-action="clear-scenario">Quitar plan marcado</button>' : ""}
        <button class="ap-chip" data-action="mark-ob">Marcar último OB</button>
        <button class="ap-chip" data-action="mark-box">Marcar caja NY</button>
        <button class="ap-chip" data-action="clear-drawings">Borrar dibujos</button>
      </div>
      <div class="ap-zone-card" style="margin-top:10px">
        <div class="ap-zone-top"><span>Dibujos actuales</span><b>${view?.drawings?.items?.length || 0}</b></div>
        <div class="ap-zone-top"><span>Zonas SMC</span><b>${(state.context?.smc?.orderBlocks?.length || 0)} OB · ${(state.context?.smc?.fvgs?.length || 0)} FVG</b></div>
      </div>
      <div class="ap-disclaimer">El gráfico está limpio: el plan solo se dibuja cuando lo pides y, una vez marcado, queda fijo (no se mueve con el precio). Los dibujos se guardan por temporalidad en este navegador. No se envían a ningún servidor.</div>
    </div>`;
  } else if (state.analystTab === "alertas") {
    const bil = a.state === "neutral" && a.scenario?.kind === "bilateral"
      ? `<button class="ap-chip" data-action="alert-long-trigger">Ruptura ↑ ${fmtPrice(a.scenario.long?.trigger)}</button>
         <button class="ap-chip" data-action="alert-short-trigger">Ruptura ↓ ${fmtPrice(a.scenario.short?.trigger)}</button>`
      : "";
    tab = `<div class="ap-tab-body">
      <div class="ap-chiprow">
        ${bil}
        <button class="ap-chip" data-action="alert-entry">Alerta entrada ${a.entry != null ? fmtPrice(a.entry) : ""}</button>
        <button class="ap-chip" data-action="alert-target">Alerta objetivo ${a.target != null ? fmtPrice(a.target) : ""}</button>
        <button class="ap-chip" data-action="alert-invalid">Alerta invalida ${a.invalid != null ? fmtPrice(a.invalid) : ""}</button>
      </div>
      <div class="ap-actions"><button class="ap-action ghost" data-action="open-alerts">Abrir todas las alertas</button></div>
      <div class="ap-disclaimer">Los avisos se comprueban cada 2 segundos en este navegador. Si cierras la pestaña, no hay alerta.</div>
    </div>`;
  } else if (state.analystTab === "medir") {
    const cat = a.catalogo || [];
    const catSeguros = cat.filter((s) => s.seguro).length;
    const catRows = cat.map((s) => `<tr${s.seguro ? "" : ' class="low"'}>
      <td>${esc(s.name)}${s.seguro ? "" : ' <em class="low-tag">muestra baja</em>'}</td>
      <td>${s.n}</td>
      <td>${fmtPrice(s.win, 1)}%</td>
      <td>${s.r > 0 ? "+" : ""}${fmtPrice(s.r, 2)}R</td>
      <td>${fmtPrice(s.be, 1)}%</td>
      <td>${s.win - s.be >= 0 ? "+" : ""}${fmtPrice(s.win - s.be, 1)}</td>
    </tr>`).join("");
    tab = `<div class="ap-tab-body">
      <div class="ap-zone-top" style="margin-top:2px"><span>Especialista · setups medidos (12 meses oro)</span><b>${catSeguros} probados de ${cat.length}</b></div>
      <table class="ap-stats ap-cat">
        <thead><tr><th>Setup</th><th>Trades</th><th>Acierto</th><th>R medio</th><th>Necesita</th><th>Ventaja</th></tr></thead>
        <tbody>${catRows}</tbody>
      </table>
      <div class="ap-disclaimer" style="margin-top:4px">Solo se dan por operables los setups con muestra suficiente (≥60 trades) y R medio positivo; los de muestra baja se listan para aprender, no para operar. "Necesita" es el % de acierto mínimo para no perder con su R:R medio; "Ventaja" es cuánto supera ese mínimo. Datos: 802 trades simulados en 12 meses de oro M5, criterio pesimista y spread fijo.</div>
      <div class="ap-zone-top" style="margin-top:12px"><span>Líneas SMA en oro · ¿respeta el precio?</span><b>vs control</b></div>
      <div id="statsBox">${statsTableHtml()}</div>
      <div class="ap-disclaimer">Medición sobre M5 reciente del oro (histórico local). "Respecta" = se aleja 0,5 ATR en 25 min tras tocar la SMA. "Retest" = tras una ruptura real, el precio vuelve a tocar la línea en menos de 1 h. El "control" es una línea de referencia sin significado: si la SMA no la supera, el efecto no es de la SMA. No es consejo financiero.</div>
    </div>`;
    if (!statsCache || Date.now() - statsCache.ts > 600000) {
      loadStats().then(() => { if (state.analystTab === "medir") renderAnalyst(); });
    }
  } else {
    tab = `<div class="ap-tab-body">
      <div class="ap-list">
        <div class="ap-list-row"><span class="bullet"></span><span><b>Especialista</b>: cada plan lleva su historial medido (trades, acierto, R medio frente al breakeven). Solo se opera lo que tiene muestra suficiente (≥60 trades) y R medio positivo; lo demás se marca como muestra baja y se deja pasar.</span></div>
        <div class="ap-list-row"><span class="bullet"></span><span><b>BOS</b>: el precio rompe un swing en la dirección de la tendencia.</span></div>
        <div class="ap-list-row"><span class="bullet"></span><span><b>CHoCH</b>: rompe un swing contra la tendencia; posible cambio.</span></div>
        <div class="ap-list-row"><span class="bullet"></span><span><b>Order block</b>: la última vela contraria antes de un desplazamiento institucional.</span></div>
        <div class="ap-list-row"><span class="bullet"></span><span><b>FVG</b>: hueco de tres velas que el precio puede rellenar.</span></div>
        <div class="ap-list-row"><span class="bullet"></span><span><b>Premium/descuento</b>: mitad alta o baja del rango reciente. Comprar en descuento y vender en premium es la lógica base.</span></div>
        <div class="ap-list-row"><span class="bullet"></span><span><b>Barrido</b>: mecha que toma un swing y cierra de vuelta. Suele preceder una reversión.</span></div>
        <div class="ap-list-row"><span class="bullet"></span><span><b>HTF</b>: 15m, 1h y 4h deben acompañar el plan. Si van en contra, la nota baja.</span></div>
        <div class="ap-list-row"><span class="bullet"></span><span><b>Confluencia</b>: estructura + zona + sesión + barrido + R:R + spread. A ≥ 78, B ≥ 60, C el resto.</span></div>
      </div>
      <div class="ap-zone-card"><div class="ap-zone-top"><span>Patrón fractal (visual)</span><b>${state.context?.fractal?.stats?.signals ?? "—"} señales</b></div>
        <div class="ap-zone-top"><span>Acierto histórico 1:1</span><b>${state.context?.fractal?.stats?.winrate != null ? state.context.fractal.stats.winrate + "%" : "—"}</b></div>
        <div class="ap-disclaimer">${esc(state.context?.fractal?.stats?.note || "")}</div>
      </div>
      <div class="ap-disclaimer">${esc(a.disclaimer || "")}</div>
    </div>`;
  }

  body.innerHTML = `
    <div class="ap-headline">${esc(a.headline)}</div>
    <div class="ap-meta-row">
      <span class="pill ${biasCls}">${esc(a.bias)}</span>
      <span class="pill cyan">${esc(st)}</span>
      <span class="pill q${quality}">${quality} · ${esc(a.setup?.name || "sin setup")}${a.setup?.validado ? " ✓" : a.setup?.historial ? " ⚠" : ""}</span>
      <span class="pill">${esc(a.session?.name || "—")}</span>
      <span class="pill ${a.confidence >= 65 ? "green" : a.confidence >= 50 ? "amber" : "red"}">${a.confidence}% conf.</span>
      <span class="pill">${esc(a.updated || "")} NY</span>
    </div>
    ${confBar}
    ${planCardHtml(a)}
    <div class="ap-tabs">${tabs.map(([k, lab]) => `<button data-atab="${k}" class="${state.analystTab === k ? "on" : ""}">${lab}</button>`).join("")}</div>
    ${tab}
    ${state.analystChat.length ? `<div class="ap-chatlog">${state.analystChat.map((m) => `<div class="${m.role === "user" ? "ap-msg-user" : "ap-msg-bot"}">${esc(m.text)}${m.role !== "user" && m.src ? `<span class="ap-src">${m.src === "ia" ? "Analista IA" : "Respuesta del motor (sin IA)"}</span>` : ""}</div>`).join("")}</div>` : ""}
  `;
  if (state.analystChat.length) body.scrollTop = body.scrollHeight;
}

// Cálculos y acciones sobre el gráfico (lotes, marcar plan, alertas) se resuelven en local;
// el resto de la conversación la responde el analista (IA) con los datos del motor.
const LOCAL_INTENT = /lote|ganar|pierd|arriesg|cu[aá]nto|marc|dibuj|alert|avis/i;

async function askAnalyst(q) {
  if (!q) return;
  if (LOCAL_INTENT.test(q)) { askAnalystLocal(q); return; }
  const chat = state.analystChat;
  if (creditsLeft() <= 0) {
    chat.push({ role: "user", text: q }, { role: "bot", text: "Te quedaste sin créditos de análisis, así que no puedo responderte con el analista. Recarga o pásate a Pro. El gráfico, las zonas y tus operaciones siguen funcionando igual." });
    state.analystChat = chat.slice(-12);
    renderAnalyst();
    return;
  }
  const history = chat.filter((m) => !m.pending).slice(-6).map((m) => ({ role: m.role, text: m.text }));
  chat.push({ role: "user", text: q }, { role: "bot", text: "Pensando…", pending: true });
  renderAnalyst();
  const res = await askAnalystRemote({ q, tf: state.tf, symbol: state.symbol, history });
  const i = state.analystChat.findIndex((m) => m.pending);
  if (i >= 0) state.analystChat.splice(i, 1);
  if (res.ok && res.data?.ok && res.data.answer) {
    state.analystChat.push({ role: "bot", text: res.data.answer, src: "ia" });
    state.analystChat = state.analystChat.slice(-12);
    renderAnalyst();
  } else if (res.status === 402) {
    state.analystChat.push({ role: "bot", text: "Te quedaste sin créditos de análisis. Recarga o pásate a Pro; el gráfico sigue disponible." });
    renderAnalyst();
  } else {
    askAnalystLocal(q, true); // IA no disponible: respuesta local, sin cobrar crédito
  }
}

function askAnalystLocal(q, skipUser = false) {
  if (!q) return;
  if (!skipUser) state.analystChat.push({ role: "user", text: q });
  const a = state.context?.analyst;
  let answer = "Aún estoy cargando la estructura. Prueba en unos segundos.";
  if (a) {
    const l = q.toLowerCase();
    const acc = state.account || {};
    const riesgoUsd = Math.max(0, +acc.capital || 0) * Math.max(0, +acc.risk || 0) / 100;
    if (/ganar|pierd|arriesg|cu[aá]nto/.test(l) && a.risk != null) {
      answer = `Con ${fmtPrice(acc.capital)} $ de capital y ${acc.risk}% de riesgo, arriesgas ${fmtPrice(riesgoUsd)} $. El stop está en ${fmtPrice(a.invalid)}: te tocan ${fmtPrice(lotsFor(a.risk), 2)} lotes. Si toca el stop pierdes ${fmtPrice(riesgoUsd)} $; si llega al objetivo (${fmtPrice(a.target)}) ganas ${fmtPrice(riesgoUsd * (+a.rr || 0))} $.`;
    } else if (/lote|riesgo|tamaño|tamano|posici/.test(l)) {
      answer = `Con ${fmtPrice(state.account.capital, 2)} $ y ${state.account.risk}% de riesgo, el stop de ${a.risk != null ? fmtPrice(a.risk) : "la zona"} deja ${a.risk ? fmtPrice(lotsFor(a.risk), 2) : "—"} lotes. Si toca el stop pierdes ${fmtPrice(riesgoUsd)} $${a.rr != null ? ` y si llega al objetivo ganas ${fmtPrice(riesgoUsd * (+a.rr || 0))} $` : ""}. Revisa el tick value del bróker antes de entrar.`;
    } else if (/m[aá]rcame|m[aá]rcar|m[aá]rcalo|m[aá]rcala|m[aá]rqueme|dib[uú]jame|dibujar|plasma|p[ií]ntame|ponme/.test(l)) {
      state.analystTab = "marcar";
      const r = addScenarioDrawing();
      if (r.kind !== "none") focusAround((state.candles[state.candles.length - 1]?.time || Math.floor(Date.now() / 1000)) - 3600 * 2);
      answer = r.kind === "plan"
        ? `Listo, te marqué en el gráfico la zona de entrada (${r.info}) con la entrada, el stop y el objetivo. Es el único setup que doy por operable ahora mismo. No se mueve solo: pídemelo otra vez si cambia.`
        : r.kind === "watch"
          ? `Ahora mismo NO hay una entrada validada, así que no te puse entrada ni stop. Te marqué las áreas que estoy vigilando: ${r.info}. Si el precio llega y se confirma, te aviso con el plan completo.`
          : "No veo zonas cerca del precio para marcar y tampoco hay entrada. El gráfico sigue limpio; cuando se forme una zona te la dibujo.";
    } else if (/alerta|avís|avis/.test(l)) {
      state.analystTab = "alertas";
      answer = `Puedo avisarte en ${a.entry != null ? fmtPrice(a.entry) : "la entrada"}, ${a.target != null ? fmtPrice(a.target) : "el objetivo"} y ${a.invalid != null ? fmtPrice(a.invalid) : "la invalida"}. Usa los botones de la pestaña Alertas.`;
    } else if (/sesi[oó]n|\bhora\b|horario|londres|tokio|asia|nueva york|\bny\b|\bpre\b|apertura/.test(l)) {
      const nextTxt = a.session?.next ? ` Próxima referencia: ${a.session.next}${a.session.next_min != null ? ` en ${a.session.next_min} min` : ""}.` : "";
      answer = `Ahora: ${a.session?.name || "sin sesión activa"}.${nextTxt} El analista lee estructura, liquidez y zonas a cualquier hora: las sesiones de Londres y NY son contexto de volatilidad, no una restricción para operar. Gráfico (hora NY): Tokio 20-02, Londres 02-05, NY pre 07-09:30 y NY apertura 09:30-12.`;
    } else if (/caja|9:15|09:15/.test(l)) {
      const b = state.context?.box?.today || state.context?.box?.latest;
      answer = b ? `La caja NY (09:15–09:29) va de ${fmtPrice(b.low)} a ${fmtPrice(b.high)}. ${b.breakout ? `Ya rompió ${b.breakout.dir === "long" ? "arriba" : "abajo"} con entrada ${fmtPrice(b.breakout.entry)}; SL caja ${fmtPrice(b.breakout.sl_box)} o ${state.symbol === "XAUUSD" ? "$10" : "1 ATR"} ${fmtPrice(b.breakout.sl_fixed)}.` : "Todavía no hay ruptura confirmada con cierre."}` : "Aún no tengo la caja de hoy.";
    } else if (/espero|compro|vendo|entrar|operar|señal|senal/.test(l)) {
      answer = `${a.headline} ${a.narrative}`;
    } else if (/revisa|dibujo/.test(l)) {
      const d = view?.drawings?.items?.length || 0;
      answer = d ? `Tienes ${d} dibujos guardados en ${state.tf}. No los uso para cambiar el sesgo; mi lectura sale de estructura, sesión y liquidez.` : `No hay dibujos guardados en ${state.tf}. La lectura sale de estructura, sesión y liquidez.`;
    } else if (/fractal/.test(l)) {
      const s = state.context?.fractal?.stats;
      answer = `El patrón fractal es visual: ${s?.signals ?? "—"} señales, ${s?.winrate != null ? s.winrate + "% de acierto" : "sin muestra"} a 1:1. El backtest con spread quedó en −0,134 R por trade; no lo uses como sistema automático.`;
    } else if (/historial|estrategia|setup|especialista|valid|muestra/.test(l)) {
      const h = a.setup?.historial;
      const cat = (a.catalogo || []).filter((s) => s.seguro);
      if (h) {
        const ventaja = h.ventaja != null ? h.ventaja : h.win - h.be;
        answer = a.setup?.validado
          ? `Setup ${a.setup.name}: probado con ${h.n} trades en 12 meses de oro, ${fmtPrice(h.win, 1)}% de acierto y +${fmtPrice(h.r, 2)}R medio. Necesita ${fmtPrice(h.be, 1)}% para no perder; ventaja +${fmtPrice(ventaja, 1)} pts.`
          : `Setup ${a.setup.name}: solo ${h.n} trades medidos (${fmtPrice(h.win, 1)}% de acierto, +${fmtPrice(h.r, 2)}R medio). Muestra baja: no lo doy por seguro, mejor esperar un setup probado.`;
      } else if (cat.length) {
        answer = `Solo doy por operables los setups probados (≥60 trades y R medio positivo): ${cat.map((s) => `${s.name} (${s.n} trades, ${fmtPrice(s.win, 1)}%, +${fmtPrice(s.r, 2)}R)`).join("; ")}. Ahora mismo no hay zona con un setup medido.`;
      } else {
        answer = "El especialista solo opera setups con historial medido y ventaja positiva. Ahora mismo no hay un plan con zona.";
      }
    } else if (/confluencia|calidad|score|htf|temporalidad/.test(l)) {
      const h = (a.htf?.items || []).map((i) => `${i.tf} ${i.bias}`).join(" · ");
      answer = `Setup ${a.setup?.name || "-"} · nota ${a.quality || "-"} (${a.confidence}%). HTF ${a.htf?.alignment || "sin datos"}: ${h || "-"}. ${(a.warnings || []).length ? "Avisos: " + a.warnings.join(" · ") : "Sin filtros en contra."}`;
    } else {
      answer = `${a.headline}\n\n${a.narrative}\n\nPuedes preguntarme por lotes, historial del setup, sesiones, la caja NY, el fractal o pedirme que marque el plan.`;
    }
  }
  state.analystChat.push({ role: "bot", text: answer, src: "motor" });
  if (state.analystChat.length > 12) state.analystChat = state.analystChat.slice(-12);
  renderAnalyst();
}

function focusAround(ts) {
  const last = state.candles[state.candles.length - 1]?.time || ts;
  const sec = TF_SECONDS[state.tf] || 300;
  view.focusRange(Math.min(ts, last) - sec * 100, Math.min(ts, last) + sec * 60);
}

function lotsFor(riskDistance) {
  const cfg = state.config || {};
  const acc = state.account || {};
  const riskAmount = Math.max(0, (+acc.capital || 0) * (+acc.risk || 0) / 100);
  const tickSize = +cfg.tick_size || 0.01;
  const tickValue = +cfg.tick_value || 1;
  const contract = +cfg.contract_size || 0;
  const perPriceUnit = contract > 0 ? contract : tickValue / tickSize;
  // USDJPY cotiza en yenes: pasar el riesgo por lote a USD antes de dividir.
  const mid = +state.quote?.mid || 0;
  const quoteDiv = String(state.symbol || "").endsWith("JPY") && mid > 0 ? mid : 1;
  const minDist = Math.max(+cfg.point || 0, 1e-8);
  const dist = Math.max(minDist, +riskDistance || 0);
  const perLot = dist * perPriceUnit / quoteDiv;
  if (!perLot) return 0;
  let lots = riskAmount / perLot;
  const step = +cfg.volume_step || 0.01;
  lots = Math.floor(lots / step) * step;
  lots = clamp(lots, +cfg.volume_min || 0.01, +cfg.volume_max || 100);
  return +Math.max(0, lots).toFixed(2);
}

function copyPlan() {
  const a = state.context?.analyst;
  if (!a) return;
  let txt;
  if (a.state === "neutral" && a.scenario?.kind === "bilateral") {
    const L = a.scenario.long, S = a.scenario.short;
    txt = `${state.symbol} ${state.tf} · RUPTURA BILATERAL\n` +
      `Arriba: ${fmtPrice(L?.trigger)} → ${fmtPrice(L?.target)} (stop ${fmtPrice(L?.stop)}, R:R ${fmtPrice(L?.rr, 2)})\n` +
      `Abajo: ${fmtPrice(S?.trigger)} → ${fmtPrice(S?.target)} (stop ${fmtPrice(S?.stop)}, R:R ${fmtPrice(S?.rr, 2)})\n` +
      `Confianza ${a.confidence}% · ${a.quality || ""}\n${a.headline}`;
  } else {
    txt = `${state.symbol} ${state.tf} · ${a.direction === "long" ? "COMPRA" : "VENTA"}\n` +
      `Setup: ${a.setup?.name || "-"} · ${a.quality || ""}${a.setup?.historial ? ` · ${a.setup.historial.n} trades, ${fmtPrice(a.setup.historial.win, 1)}% acierto, ${a.setup.historial.r > 0 ? "+" : ""}${fmtPrice(a.setup.historial.r, 2)}R (${a.setup.validado ? "probado" : "muestra baja, no operar"})` : ""}\n` +
      `Entrada: ${fmtPrice(a.entry)}\nInvalida: ${fmtPrice(a.invalid)}\nObjetivo: ${fmtPrice(a.target)} (${a.target_label || ""})\n` +
      `R:R: ${fmtPrice(a.rr, 2)} · confianza ${a.confidence}%\n${a.headline}`;
  }
  navigator.clipboard?.writeText(txt).then(() => toast("Plan copiado.", "green"), () => prompt("Copia el plan:", txt));
}

/* ------------------------------------------------------------------ alerts UI */
function openAlerts(prefill = null) {
  const input = $("alertPrice");
  if (prefill) {
    input.value = +(+prefill.price).toFixed(pdigits());
    input.dataset.sym = state.symbol;
    $("alertDir").value = prefill.dir || "above";
  } else if (!input.value || input.dataset.sym !== state.symbol) {
    if (state.quote?.mid != null) {
      input.value = +state.quote.mid.toFixed(pdigits());
      input.dataset.sym = state.symbol;
    }
  }
  renderAlertQuick();
  renderAlertsModal();
  openModal("alertsModal");
}
function renderAlertQuick() {
  const a = state.context?.analyst;
  const box = state.context?.box?.today;
  const list = [];
  if (a?.entry != null) list.push(["Entrada", a.entry, "above"]);
  if (a?.target != null) list.push(["Objetivo", a.target, "above"]);
  if (a?.invalid != null) list.push(["Invalida", a.invalid, "below"]);
  if (box) { list.push(["Caja máx", box.high, "above"]); list.push(["Caja mín", box.low, "below"]); }
  if (state.quote?.mid) list.push(["Precio actual", state.quote.mid, "above"]);
  $("alertQuick").innerHTML = list.map(([lab, p, d]) => `<button data-quick-alert="${p}" data-quick-dir="${d}">${lab} ${fmtPrice(p)}</button>`).join("");
}
function addAlert(price, dir) {
  const p = +price;
  if (!Number.isFinite(p) || p <= 0) return toast("Precio inválido.", "red");
  state.alerts.push({ id: "a" + Date.now().toString(36), symbol: state.symbol, price: +p.toFixed(pdigits()), digits: pdigits(), dir, enabled: true, createdAt: Date.now() });
  state.alerts = state.alerts.slice(-40);
  saveLS("orodesk.alerts", state.alerts);
  renderAlertsModal();
  toast(`Alerta ${dir === "above" ? "arriba" : "abajo"} de ${px(p)} creada.`, "green");
}
function renderAlertsModal() {
  const el = $("alertList");
  if (!el) return;
  if (!state.alerts.length) { el.innerHTML = '<div class="empty">Sin alertas. Añade una o usa el escenario del analista.</div>'; return; }
  el.innerHTML = state.alerts.slice().reverse().map((a) => `<div class="alert-row">
    <svg class="ico"><use href="#i-bell"/></svg>
    <div class="a-main"><b>${a.symbol || "XAUUSD"} · ${a.dir === "above" ? "≥" : "≤"} ${fmtPrice(a.price, a.digits ?? ((a.symbol || state.symbol) === state.symbol ? pdigits() : 2))}</b><span>${a.enabled ? "activa" : "disparada" + (a.triggeredAt ? " · " + new Date(a.triggeredAt).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }) : "")}</span></div>
    <button class="a-toggle ${a.enabled ? "on" : ""}" data-alert-toggle="${a.id}" title="Activar/desactivar"></button>
    <button class="a-del" data-alert-del="${a.id}" title="Borrar"><svg class="ico"><use href="#i-trash"/></svg></button>
  </div>`).join("");
}

/* ------------------------------------------------------------------ account */
function renderAccount() {
  const cfg = state.config;
  const a = state.context?.analyst;
  const acc = state.account;
  const cap = $("accCapital"), risk = $("accRisk"), sl = $("accSl");
  if (cap && document.activeElement !== cap) cap.value = acc.capital;
  if (risk && document.activeElement !== risk) risk.value = acc.risk;
  if (sl && document.activeElement !== sl) sl.value = acc.sl;
  const atr = +(state.context?.smc?.atr || 0);
  const fixedStop = state.symbol === "XAUUSD" ? 10 : Math.max(atr, 10 * (+cfg?.point || 0.01));
  const fixedLabel = state.symbol === "XAUUSD" ? "fijo 10 $" : "fijo 1 ATR";
  const dist = acc.sl === "fixed10" ? fixedStop : (a?.risk ?? fixedStop);
  const fxOpt = document.querySelector('#accSl option[value="fixed10"]');
  if (fxOpt) fxOpt.textContent = state.symbol === "XAUUSD" ? "Fijo 10 $" : "Fijo (1 ATR)";
  if ($("accLots")) $("accLots").textContent = `${lotsFor(dist)} lotes`;
  if ($("accSpecs") && cfg) {
    $("accSpecs").innerHTML = [
      ["Punto", cfg.point], ["Tick value", fmtPrice(cfg.tick_value, 2) + " $"], ["Contrato", cfg.contract_size],
      ["Lote mínimo", cfg.volume_min], ["Paso", cfg.volume_step], ["Spread", cfg.spread_points + " pts"],
      ["Datos", `${nyDate(cfg.data_first)} → ${nyDate(cfg.data_last)}`], ["Fuente", cfg.source]
    ].map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("");
  }
  if ($("accNote")) $("accNote").textContent = `Riesgo de ${fmtPrice((acc.capital * acc.risk / 100), 2)} $ por trade. Stop usado: ${acc.sl === "fixed10" ? fixedLabel : acc.sl === "candle" ? "final de vela" : "estructura / caja"} (${fmtPrice(dist)}). Revisa el lote antes de enviar cualquier orden.`;
}

/* ------------------------------------------------------------------ sesiones visuales (color y horario) */
function fillSessionsForm(cfg) {
  const clean = normalizeVSessions(cfg);
  const rows = $("sessRows");
  if (rows) {
    rows.innerHTML = clean.items.map((it) => `
      <div class="sess-row" data-key="${esc(it.key)}">
        <input type="color" class="sess-color" data-field="color" value="${esc(it.color)}" title="Color de ${esc(it.name)}" aria-label="Color de ${esc(it.name)}">
        <input type="text" class="sess-name" data-field="name" value="${esc(it.name)}" maxlength="22" aria-label="Nombre de la sesión">
        <input type="time" class="sess-time" data-field="start" value="${esc(it.start)}" step="60" aria-label="Inicio (hora NY)">
        <input type="time" class="sess-time" data-field="end" value="${esc(it.end)}" step="60" aria-label="Fin (hora NY)">
      </div>`).join("");
  }
  const ov = $("sessOverlaps");
  if (ov) ov.checked = clean.overlaps !== false;
  updateSessionsPreview();
}

function readSessionsForm() {
  const base = normalizeVSessions(state.vsessions);
  const rows = $$("#sessRows .sess-row");
  const items = base.items.map((def, i) => {
    const row = rows[i];
    const val = (field) => row?.querySelector(`[data-field="${field}"]`)?.value ?? "";
    return {
      key: def.key,
      color: val("color") || def.color,
      name: val("name").replace(/\s+/g, " ").trim(),
      start: val("start") || def.start,
      end: val("end") || def.end
    };
  });
  return { version: 1, overlaps: $("sessOverlaps") ? $("sessOverlaps").checked : true, items };
}

function validateSessionsCfg(cfg) {
  if (!cfg || !Array.isArray(cfg.items)) return "No se pudieron leer las sesiones.";
  for (const it of cfg.items) {
    if (!it.name) return "Ponle nombre a cada sesión.";
    if (!/^\d{2}:\d{2}$/.test(it.start) || !/^\d{2}:\d{2}$/.test(it.end)) return `Revisa los horarios de ${it.name}.`;
    if (it.start === it.end) return `Inicio y fin de ${it.name} no pueden ser iguales.`;
  }
  return null;
}

function updateSessionsPreview() {
  const box = $("sessPreview");
  if (!box) return;
  const raw = readSessionsForm();
  const cfg = normalizeVSessions(raw);
  let line;
  if (!raw.overlaps) {
    line = "Solapes ocultos: cada tramo se pinta con la primera sesión activa.";
  } else {
    const ovs = overlapWindows(cfg);
    line = ovs.length
      ? ovs.map((o) => `<span class="sess-ov"><i class="sess-dot" style="background:${esc(o.color)}"></i>${esc(o.name)} <b>${esc(o.hours)}</b></span>`).join("")
      : "Sin solapes con estos horarios.";
  }
  box.innerHTML = `<div>${line}</div><span class="sess-dst">${esc(describeNyClock(Date.now()))}</span>`;
}

function applyVisualSessions() {
  if (view) view.setVisualSessions(state.vsessions);
  renderLayersChecks();
  if (state.context?.sessions) renderSession(state.context.sessions);
  else {
    const now = Date.now();
    renderSessionChip(null, currentVisualPhase(state.vsessions, now), nextVisualPhase(state.vsessions, now));
  }
}

function openSessionsModal() {
  fillSessionsForm(state.vsessions);
  openModal("sessionsModal");
}

function saveSessionsFromForm() {
  const raw = readSessionsForm();
  const err = validateSessionsCfg(raw);
  if (err) { toast(err, "red"); return; }
  state.vsessions = saveVSessions(raw);
  applyVisualSessions();
  closeModal("sessionsModal");
  toast("Sesiones guardadas: colores y horarios aplicados.", "green");
}

/* ------------------------------------------------------------------ layers */
function renderLayersChecks() {
  const map = { laySessions: "sessions", laySmc: "smc", layFvgs: "fvgs", layLevels: "levels", layFractal: "fractal", layDrawings: "drawings", layBox: "box" };
  for (const [id, key] of Object.entries(map)) { const e = $(id); if (e) e.checked = state.layers[key] !== false; }
  const sub = $("laySessionsSub");
  if (sub) {
    const cfg = normalizeVSessions(state.vsessions);
    const names = cfg.items.map((i) => i.name).join(" \u00b7 ");
    sub.textContent = cfg.overlaps ? `${names} + solapes` : names;
  }
  // El punto de la fila Sesiones hereda el color de la sesión activa (gris si no hay ninguna).
  const dot = $("laySessionsDot");
  if (dot) {
    const ph = currentVisualPhase(state.vsessions, Date.now());
    dot.style.setProperty("--ld", ph ? rgbCss(ph.rgb) : "#c5bfd0");
  }
}
function applyLayers() {
  saveLS("orodesk.layers", state.layers);
  view.setLayers(state.layers);
  renderLayersChecks();
}

/* ------------------------------------------------------------------ ranges / tf / style */
function renderRanges() {
  $$("#ranges button, #mtRanges button").forEach((b) => b.classList.toggle("on", b.dataset.range === state.range));
}
function adoptTf(tf) {
  state.tf = tf;
  saveLS("orodesk.tf", tf);
  $("tfLabel").textContent = TF_LABEL[tf];
  state.drawings = loadLS(drawKey(tf), []);
  view.setDrawings(state.drawings);
  view.setTf(tf);
  if ($("brandSub")) $("brandSub").textContent = `${state.symbol} · ${tf}`;
  $$("#tfGrid [data-tf]").forEach((b) => b.classList.toggle("on", b.dataset.tf === tf));
}
async function setRange(preset) {
  if (!RANGE_DAYS[preset]) preset = "1d";
  state.range = preset;
  saveLS("orodesk.range", preset);
  if (state.replay.active) { renderRanges(); return; }
  const fitTf = bestTfForRange(state.tf, preset);
  const tfChanged = fitTf !== state.tf;
  if (tfChanged) { adoptTf(fitTf); try { feed?.reconnect(); } catch {} }
  renderRanges();
  if (tfChanged) toast(`Rango ${RANGE_LABEL[preset]}: vista en ${TF_LABEL[fitTf]} para mostrarlo completo.`, "info");
  try {
    const data = await getJSON(withSym(`/api/candles?tf=${state.tf}&limit=${limitFor(state.tf, preset)}`));
    state.candles = data.candles || [];
    view.setData(state.candles, { tf: state.tf });
    state.candles = view.candles;
    view.setVisiblePreset(preset);
    updateOHLC(state.candles[state.candles.length - 1]);
    $("dataInfo").textContent = `${data.source || "MT5"} · ${data.count || state.candles.length} velas · ${state.tf}`;
    if (tfChanged) await refreshContext();
  } catch (e) { toast("No se pudo cambiar el rango.", "red"); }
}
async function setTf(tf) {
  if (!TF_LABEL[tf] || tf === state.tf) return;
  adoptTf(tf);
  try { feed?.reconnect(); } catch {}
  const fitRange = bestRangeForTf(tf, state.range);
  if (fitRange !== state.range) {
    state.range = fitRange;
    saveLS("orodesk.range", fitRange);
    renderRanges();
    toast(`${TF_LABEL[tf]} cubre hasta ${RANGE_LABEL[fitRange]}; ajusté el rango.`, "info");
  } else {
    toast(`Temporalidad ${TF_LABEL[tf]}`, "info");
  }
  closePops();
  try {
    await loadCandles({ fit: true });
    await refreshContext();
  } catch (e) { toast("No se pudo cargar la temporalidad.", "red"); }
}
function buildTfGrid() {
  const tfs = state.config?.timeframes || ["1m", "5m", "15m", "30m", "1h", "2h", "4h", "12h", "1d"];
  $("tfGrid").innerHTML = tfs.map((tf) => `<button data-tf="${tf}" class="${tf === state.tf ? "on" : ""}">${TF_LABEL[tf] || tf}</button>`).join("");
}
async function renderSymbolList() {
  const list = $("symbolList");
  if (!list) return;
  try {
    const d = await getJSON("/api/symbols");
    state.symbols = d.symbols || [];
  } catch {
    state.symbols = state.symbols || [{ symbol: "XAUUSD", name: "Oro" }];
  }
  list.innerHTML = (state.symbols || []).map((s) => `
    <div class="symbol-item ${s.symbol === state.symbol ? "on" : ""}" data-sym="${esc(s.symbol)}">
      <div><span class="sym">${esc(s.symbol)}</span> <span class="sym-name">${esc(s.name)}</span></div>
      ${s.hist ? '<span class="sym-badge">histórico</span>' : ""}
    </div>`).join("");
}
async function setSymbol(symbol) {
  if (GOLD_ONLY && symbol !== "XAUUSD") return;
  if (!symbol || symbol === state.symbol) return;
  state.symbol = symbol;
  saveLS("orodesk.symbol", symbol);
  closePops();
  updateAssetLabel();
  setScenario("Cargando " + symbol + "…");
  try { feed?.reconnect(); } catch {}
  await loadInitial();
}
function updateAssetLabel() {
  const s = (state.symbols || []).find((x) => x.symbol === state.symbol);
  const name = s?.name || (state.config?.display_symbol || state.symbol);
  if ($("assetName")) $("assetName").textContent = name;
  if ($("assetSym")) $("assetSym").textContent = state.symbol;
  if ($("brandSub")) $("brandSub").textContent = `${state.symbol} · ${state.tf}`;
  if ($("sideSub")) $("sideSub").textContent = `${name} · ${state.symbol}`;
  if ($("apAsset")) $("apAsset").textContent = name;
}
function applyLastLineOption() {
  if (!view?.mainSeries) return;
  view.mainSeries.applyOptions({ lastValueVisible: !!state.showLastLine, priceLineVisible: !!state.showLastLine });
}
function setStyle(style) {
  state.style = style;
  saveLS("orodesk.style", style);
  view.setStyle(style);
  applyLastLineOption();
  $$("#styleSeg button").forEach((b) => b.classList.toggle("on", b.dataset.style === style));
}
function initCandlesPop() {
  $$("#styleSeg button").forEach((b) => b.classList.toggle("on", b.dataset.style === state.style));
  $("optDayLines").checked = !!state.showDayLines;
  $("optLastLine").checked = !!state.showLastLine;
}

/* ------------------------------------------------------------------ replay */
function openReplay() {
  $("replayDate").value = nyInputNow(-86400000);
  const cfg = state.config;
  $("replayNote").textContent = cfg?.data_first ? `Datos desde ${nyDate(cfg.data_first)} hasta ${nyDate(cfg.data_last)}.` : "Datos 2009–2025 + MT5.";
  openModal("replayModal");
}
function nyDateBack(days, hhmm) {
  const now = new Date(Date.now() - days * 86400000);
  const p = nyParts(now.getTime());
  return `${p.y}-${String(p.m).padStart(2, "0")}-${String(p.d).padStart(2, "0")}T${hhmm}`;
}
function quickReplay(kind) {
  $("replayDate").value = kind === "london" ? nyDateBack(1, "02:00") : kind === "today" ? nyDateBack(0, "08:00") : kind === "week" ? nyDateBack(7, "08:00") : nyDateBack(1, "09:15");
}
async function loadReplay() {
  const val = $("replayDate").value;
  if (!val) return toast("Elige una fecha.", "red");
  const around = nyLocalToEpoch(val);
  try {
    const data = await getJSON(withSym(`/api/replay?tf=${state.tf}&around=${around}&context=700&future=700`));
    if (!data.candles?.length) return toast("No hay velas en esa fecha.", "red");
    state.replay.all = data.candles;
    let idx = data.candles.findIndex((c) => c.time > around) - 1;
    if (idx < 60) idx = Math.min(data.candles.length - 60, Math.max(0, idx));
    state.replay.idx = Math.max(30, idx);
    const at = data.candles[state.replay.idx]?.time || around;
    let repCtx = null;
    try { repCtx = await getJSON(withSym(`/api/replay/context?tf=${state.tf}&at=${at}`)); } catch (e) { console.error(e); }
    closeModal("replayModal");
    enterReplay(repCtx);
  } catch (e) { toast("No se pudo cargar el replay.", "red"); }
}
function enterReplay(repCtx = null) {
  if (!state.replay.all.length) return;
  state.replay.liveCtx = state.context;
  state.replay.liveQuote = state.quote;
  state.replay.active = true;
  state.replay.originalLayers = { ...state.layers };
  state.replay.playing = false;
  $("replayBar").hidden = false;
  $("scenarioPill").hidden = true;
  $("drawHint").hidden = true;
  const cc = $("candleCounter"); if (cc) cc.hidden = true;
  setTool("pointer", { keepMobile: true });
  stopReplayTimer();
  view.setLayers(state.layers);
  setReplayIndex(state.replay.idx, true);
  if (repCtx) applyReplayContext(repCtx);
  toast("Replay cargado. Usa ▶ o las flechas.", "info");
}
function applyReplayContext(ctx) {
  if (!ctx?.quote) return;
  state.replay.ctx = ctx;
  state.context = ctx;
  state.quote = ctx.quote;
  if (ctx.config) state.config = ctx.config;
  updateHeader(ctx.quote);
  view.setContext(ctx);
  renderSide();
  renderScenario();
  renderAccount();
  if (state.analystOpen) renderAnalyst();
  $("sideLive")?.classList.remove("on");
  $("dataInfo").textContent = `Replay histórico · ${nyDateTime(ctx.quote.time)} · ${ctx.build_ms ?? "—"} ms`;
  document.title = `Replay ${nyDateTime(ctx.quote.time)} · OroDesk`;
}
function scheduleReplayContext(delay = 220) {
  clearTimeout(state.replay.ctxTimer);
  state.replay.ctxTimer = setTimeout(async () => {
    const c = state.replay.all[state.replay.idx];
    if (!state.replay.active || !c) return;
    const token = ++state.replay.ctxToken;
    try {
      const ctx = await getJSON(withSym(`/api/replay/context?tf=${state.tf}&at=${c.time}`));
      if (token !== state.replay.ctxToken || !state.replay.active) return;
      applyReplayContext(ctx);
    } catch (e) { console.error(e); }
  }, delay);
}
function setReplayIndex(idx, first = false) {
  const all = state.replay.all;
  if (!all.length) return;
  state.replay.idx = clamp(idx, 0, all.length - 1);
  const subset = all.slice(0, state.replay.idx + 1);
  view.setData(subset, { tf: state.tf, keepRange: true });
  state.candles = view.candles;
  const last = subset[subset.length - 1];
  if (last) {
    const sec = TF_SECONDS[state.tf] || 300;
    view.focusRange(last.time - sec * 260, last.time + sec * 12);
    $("rpTime").textContent = nyDateTime(last.time);
    updateOHLC(last);
  }
  $("rpPlay").innerHTML = state.replay.playing ? '<svg class="ico"><use href="#i-pause"/></svg>' : '<svg class="ico"><use href="#i-play"/></svg>';
  $("rpPlay").title = state.replay.playing ? "Pausa" : "Reproducir";
  if (!first) scheduleReplayContext();
}
function stopReplayTimer() {
  if (state.replay.timer) { clearInterval(state.replay.timer); state.replay.timer = null; }
}
function toggleReplayPlay() {
  if (state.replay.playing) {
    state.replay.playing = false;
    stopReplayTimer();
    setReplayIndex(state.replay.idx, false);
    return;
  }
  if (state.replay.idx >= state.replay.all.length - 1) return;
  state.replay.playing = true;
  state.replay.timer = setInterval(() => {
    if (state.replay.idx >= state.replay.all.length - 1) {
      state.replay.playing = false;
      stopReplayTimer();
      setReplayIndex(state.replay.idx, false);
      return;
    }
    setReplayIndex(state.replay.idx + 1);
  }, state.replay.speed);
  $("rpPlay").innerHTML = '<svg class="ico"><use href="#i-pause"/></svg>';
}
function exitReplay() {
  state.replay.playing = false;
  stopReplayTimer();
  clearTimeout(state.replay.ctxTimer);
  state.replay.ctxToken++;
  state.replay.active = false;
  state.replay.ctx = null;
  $("replayBar").hidden = true;
  $("scenarioPill").hidden = false;
  const cc = $("candleCounter"); if (cc) cc.hidden = false;
  view.setLayers(state.layers);
  const live = state.replay.liveCtx;
  state.replay.liveCtx = null;
  if (live) {
    state.context = live;
    state.quote = state.replay.liveQuote || live.quote || state.quote;
    if (live.config) state.config = live.config;
    view.setContext(live);
    updateHeader(state.quote);
    renderSide();
    renderScenario();
    renderAccount();
    if (state.analystOpen) renderAnalyst();
    $("sideLive")?.classList.add("on");
    document.title = `${state.config?.display_symbol || state.symbol} ${px(state.quote?.mid)} ${state.quote?.change >= 0 ? "▲" : "▼"} — OroDesk`;
  } else if (state.context) {
    view.setContext(state.context);
  }
  state.replay.liveQuote = null;
  state.replay.all = [];
  loadCandles({ fit: true }).catch(() => {});
  refreshContext().catch(() => {});
  toast("Replay cerrado. Vuelves al mercado en vivo.", "info");
}

/* ------------------------------------------------------------------ persistence */
function saveDrawings(items) {
  state.drawings = items || [];
  saveLS(drawKey(), state.drawings);
}
function exportDrawings() {
  const txt = JSON.stringify(state.drawings, null, 2);
  const blob = new Blob([txt], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `orodesk-dibujos-${state.symbol}-${state.tf}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  toast("Dibujos exportados.", "green");
}

/* ------------------------------------------------------------------ toasts */
function toast(text, kind = "info") {
  const box = $("toasts");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  const icon = kind === "red" ? "i-bell" : kind === "green" ? "i-check" : "i-spark";
  el.innerHTML = `<svg class="ico"><use href="#${icon}"/></svg><div>${esc(text)}</div>`;
  box.appendChild(el);
  const id = ++toastSeq;
  setTimeout(() => { el.style.opacity = "0"; el.style.transform = "translateY(6px)"; }, 4200);
  setTimeout(() => el.remove(), 4700);
}

/* ------------------------------------------------------------------ ui bindings */
function bindUI() {
  $("btnIndicators").addEventListener("click", () => openIndicators());
  $("btnCandles").addEventListener("click", (e) => { initCandlesPop(); togglePop($("candlesPop"), e.currentTarget); });
  $("btnLayers").addEventListener("click", (e) => { renderLayersChecks(); togglePop($("layersPop"), e.currentTarget); });
  $("tfBtn").addEventListener("click", (e) => { buildTfGrid(); togglePop($("tfPop"), e.currentTarget); });
  $("btnReplay").addEventListener("click", openReplay);
  $("btnAlerts").addEventListener("click", () => openAlerts());
  $("btnPanel").addEventListener("click", () => { state.sideOpen = $("sidePanel").classList.contains("hidden"); saveLS("orodesk.side", state.sideOpen); updateSideOpen(); });
  $("sideClose").addEventListener("click", () => { state.sideOpen = false; saveLS("orodesk.side", false); updateSideOpen(); });
  $("btnAnalyst").addEventListener("click", openAnalyst);
  $("sideAnalyst").addEventListener("click", openAnalyst);
  $("scenarioPill").addEventListener("click", openAnalyst);
  $("scenarioClose").addEventListener("click", (e) => { e.stopPropagation(); clearScenarioDrawing(); });
  $("btnAccount").addEventListener("click", () => { renderAccount(); openModal("accountModal"); });
  $("assetBtn").addEventListener("click", async (e) => { const anchor = e.currentTarget; await renderSymbolList(); togglePop($("symbolPop"), anchor); });
  $("symbolList").addEventListener("click", (e) => {
    const item = e.target.closest("[data-sym]");
    if (item) setSymbol(item.dataset.sym);
  });

  $("indClose").addEventListener("click", () => closeModal("indModal"));
  $("indModal").addEventListener("pointerdown", (e) => { if (e.target === $("indModal")) closeModal("indModal"); });
  $("indSearch").addEventListener("input", (e) => { state.indSearch = e.target.value; renderIndicatorsModal(); });
  $("indTabs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-tab]"); if (!b) return;
    state.indTab = b.dataset.tab;
    $$("#indTabs button").forEach((x) => x.classList.toggle("on", x === b));
    renderIndicatorsModal();
  });
  $("indList").addEventListener("click", (e) => {
    const star = e.target.closest("[data-star]");
    if (star) {
      const id = star.dataset.star;
      state.favs = state.favs.includes(id) ? state.favs.filter((x) => x !== id) : [...state.favs, id];
      saveLS("orodesk.favs", state.favs);
      renderIndicatorsModal();
      return;
    }
    const add = e.target.closest("[data-add]");
    if (add) { toggleIndicator(add.dataset.add); return; }
    const rem = e.target.closest("[data-remove]");
    if (rem) removeIndicator(rem.dataset.remove);
  });
  $("indList").addEventListener("change", (e) => {
    const inp = e.target.closest("[data-param]"); if (!inp) return;
    updateParam(inp.dataset.uid, inp.dataset.param, inp.value);
    renderIndicatorsModal();
  });

  $("indLegend").addEventListener("click", (e) => {
    const b = e.target.closest("[data-uid]"); if (b) removeIndicator(b.dataset.uid);
  });

  $("analystClose").addEventListener("click", closeAnalyst);
  $("analystMin").addEventListener("click", () => { $("analystPanel").classList.toggle("min"); });
  // El arrastre del panel lo gestiona initAnalystDrag() (posición persistida).
  // Había un segundo handler aquí que lo movía dos veces por evento.
  $("analystPanel").addEventListener("click", (e) => {
    const tab = e.target.closest("[data-atab]");
    if (tab) { state.analystTab = tab.dataset.atab; renderAnalyst(); return; }
    const prompt = e.target.closest("[data-prompt]");
    if (prompt) { askAnalyst(prompt.dataset.prompt); return; }
    const action = e.target.closest("[data-action]");
    if (!action) return;
    const act = action.dataset.action;
    const a = state.context?.analyst;
    if (act === "mark-scenario") {
      addScenarioDrawing();
      if (a?.entry != null) focusAround((state.candles[state.candles.length - 1]?.time || Date.now() / 1000) - 3600);
      renderAnalyst();
    } else if (act === "clear-scenario") { clearScenarioDrawing(); renderAnalyst(); }
    else if (act === "alert-entry") openAlerts({ price: a?.entry, dir: "above" });
    else if (act === "alert-target") openAlerts({ price: a?.target, dir: "above" });
    else if (act === "alert-invalid") openAlerts({ price: a?.invalid, dir: "below" });
    else if (act === "alert-long-trigger") openAlerts({ price: a?.scenario?.long?.trigger, dir: "above" });
    else if (act === "alert-short-trigger") openAlerts({ price: a?.scenario?.short?.trigger, dir: "below" });
    else if (act === "copy-plan") copyPlan();
    else if (act === "zoom-plan") { if (a?.entry != null) focusAround((state.candles[state.candles.length - 1]?.time || Date.now() / 1000) - 3600); }
    else if (act === "mark-ob") addObDrawing();
    else if (act === "mark-box") addBoxDrawing();
    else if (act === "clear-drawings") { view.drawings.clear(); state.drawings = []; }
    else if (act === "open-alerts") openAlerts();
    else if (act === "open-account") { renderAccount(); openModal("accountModal"); }
  });
  $("analystSend").addEventListener("click", sendAnalystInput);
  $("analystInput").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); sendAnalystInput(); } });
  $("analystMic").addEventListener("click", dictate);

  $("alertsClose").addEventListener("click", () => closeModal("alertsModal"));
  $("alertsModal").addEventListener("pointerdown", (e) => { if (e.target === $("alertsModal")) closeModal("alertsModal"); });
  $("alertAdd").addEventListener("click", () => addAlert($("alertPrice").value, $("alertDir").value));
  $("alertQuick").addEventListener("click", (e) => {
    const b = e.target.closest("[data-quick-alert]"); if (!b) return;
    addAlert(b.dataset.quickAlert, b.dataset.quickDir);
  });
  $("alertList").addEventListener("click", (e) => {
    const t = e.target.closest("[data-alert-toggle]");
    if (t) { const a = state.alerts.find((x) => x.id === t.dataset.alertToggle); if (a) { a.enabled = !a.enabled; a.triggeredAt = null; saveLS("orodesk.alerts", state.alerts); renderAlertsModal(); } return; }
    const d = e.target.closest("[data-alert-del]");
    if (d) { state.alerts = state.alerts.filter((x) => x.id !== d.dataset.alertDel); saveLS("orodesk.alerts", state.alerts); renderAlertsModal(); }
  });
  $("alertsPermission").addEventListener("click", async () => {
    if (!window.Notification) return toast("Este navegador no soporta notificaciones.", "red");
    const p = await Notification.requestPermission();
    toast(p === "granted" ? "Notificaciones activadas." : "Permiso denegado.", p === "granted" ? "green" : "red");
  });

  $("accountClose").addEventListener("click", () => closeModal("accountModal"));
  $("accountModal").addEventListener("pointerdown", (e) => { if (e.target === $("accountModal")) closeModal("accountModal"); });
  ["accCapital", "accRisk", "accSl"].forEach((id) => $(id)?.addEventListener("input", () => {
    const a = state.context?.analyst;
    const atr = +(state.context?.smc?.atr || 0);
    const fixedStop = state.symbol === "XAUUSD" ? 10 : Math.max(atr, 10 * (+state.config?.point || 0.01));
    const dist = $("accSl").value === "fixed10" ? fixedStop : (a?.risk ?? fixedStop);
    const acc = { capital: +$("accCapital").value || 0, risk: +$("accRisk").value || 0, sl: $("accSl").value };
    const old = state.account; state.account = acc; renderAccount(); state.account = old;
    $("accLots").textContent = `${lotsFor(dist)} lotes`;
  }));
  $("accSave").addEventListener("click", () => {
    state.account = { capital: Math.max(0, +$("accCapital").value || 0), risk: clamp(+$("accRisk").value || 0, 0.1, 5), sl: $("accSl").value };
    saveLS("orodesk.account", state.account);
    renderAccount();
    if (state.analystOpen) renderAnalyst();
    closeModal("accountModal");
    toast("Riesgo guardado.", "green");
  });

  $("replayClose").addEventListener("click", () => closeModal("replayModal"));
  $("replayModal").addEventListener("pointerdown", (e) => { if (e.target === $("replayModal")) closeModal("replayModal"); });
  $("replayLoad").addEventListener("click", loadReplay);
  $("replayQuick").addEventListener("click", (e) => { const b = e.target.closest("[data-quick]"); if (b) quickReplay(b.dataset.quick); });
  $("rpPlay").addEventListener("click", toggleReplayPlay);
  $("rpPrev").addEventListener("click", () => { state.replay.playing = false; stopReplayTimer(); setReplayIndex(state.replay.idx - 1); });
  $("rpNext").addEventListener("click", () => { state.replay.playing = false; stopReplayTimer(); setReplayIndex(state.replay.idx + 1); });
  $("rpSpeed").addEventListener("change", (e) => { state.replay.speed = +e.target.value; if (state.replay.playing) { stopReplayTimer(); toggleReplayPlay(); toggleReplayPlay(); } });
  $("rpExit").addEventListener("click", exitReplay);

  $("helpClose").addEventListener("click", () => closeModal("helpModal"));
  $("helpModal").addEventListener("pointerdown", (e) => { if (e.target === $("helpModal")) closeModal("helpModal"); });
  $("importClose").addEventListener("click", () => closeModal("importModal"));
  $("importModal").addEventListener("pointerdown", (e) => { if (e.target === $("importModal")) closeModal("importModal"); });
  $("moreImport").addEventListener("click", () => { closeMenus(); openModal("importModal"); });
  $("importApply").addEventListener("click", () => {
    try {
      const arr = JSON.parse($("importText").value);
      if (!Array.isArray(arr)) throw new Error("no es un array");
      view.setDrawings(arr); state.drawings = arr; saveDrawings(arr);
      closeModal("importModal"); toast("Dibujos importados.", "green");
    } catch { toast("JSON inválido.", "red"); }
  });

  ["laySessions", "laySmc", "layFvgs", "layLevels", "layFractal", "layDrawings", "layBox"].forEach((id) => {
    $(id)?.addEventListener("change", () => {
      const map = { laySessions: "sessions", laySmc: "smc", layFvgs: "fvgs", layLevels: "levels", layFractal: "fractal", layDrawings: "drawings", layBox: "box" };
      state.layers[map[id]] = $(id).checked;
      applyLayers();
      if (map[id] === "drawings") view.setDrawingsHidden(false);
    });
  });
  $("layReset").addEventListener("click", () => { state.layers = { ...DEFAULT_LAYERS }; applyLayers(); });
  $("btnSessionsCfg")?.addEventListener("click", openSessionsModal);
  $("sessionsClose")?.addEventListener("click", () => closeModal("sessionsModal"));
  $("sessionsModal")?.addEventListener("pointerdown", (e) => { if (e.target === $("sessionsModal")) closeModal("sessionsModal"); });
  $("sessRows")?.addEventListener("input", updateSessionsPreview);
  $("sessRows")?.addEventListener("change", updateSessionsPreview);
  $("sessOverlaps")?.addEventListener("change", updateSessionsPreview);
  $("sessReset")?.addEventListener("click", () => fillSessionsForm(DEFAULT_VSESSIONS));
  $("sessSave")?.addEventListener("click", saveSessionsFromForm);
  $("tfGrid").addEventListener("click", (e) => { const b = e.target.closest("[data-tf]"); if (b) setTf(b.dataset.tf); });
  $("ranges").addEventListener("click", (e) => { const b = e.target.closest("[data-range]"); if (b) setRange(b.dataset.range); });
  $$("#styleSeg button").forEach((b) => b.addEventListener("click", () => setStyle(b.dataset.style)));
  $("optDayLines").addEventListener("change", (e) => { state.showDayLines = e.target.checked; saveLS("orodesk.daylines", state.showDayLines); view.setDayLines(state.showDayLines); });
  $("optLastLine").addEventListener("change", (e) => { state.showLastLine = e.target.checked; saveLS("orodesk.lastline", state.showLastLine); applyLastLineOption(); });

  $("toolLines").addEventListener("click", (e) => { e.stopPropagation(); const m = $("lineMenu"); m.hidden = !m.hidden; $("zoneMenu").hidden = true; $("moreMenu").hidden = true; });
  $("toolZones").addEventListener("click", (e) => { e.stopPropagation(); const m = $("zoneMenu"); m.hidden = !m.hidden; $("lineMenu").hidden = true; $("moreMenu").hidden = true; });
  $("toolMore").addEventListener("click", (e) => { e.stopPropagation(); const m = $("moreMenu"); m.hidden = !m.hidden; $("lineMenu").hidden = true; $("zoneMenu").hidden = true; });
  $("lineMenu").addEventListener("click", (e) => { const b = e.target.closest("[data-tool]"); if (b) { setTool(b.dataset.tool); $("lineMenu").hidden = true; } });
  $("zoneMenu").addEventListener("click", (e) => { const b = e.target.closest("[data-tool]"); if (b) { setTool(b.dataset.tool); $("zoneMenu").hidden = true; } });
  $("moreClear").addEventListener("click", () => { closeMenus(); view.drawings.clear(); state.drawings = []; });
  $("moreExport").addEventListener("click", () => { closeMenus(); exportDrawings(); });
  $("moreHelp").addEventListener("click", () => { closeMenus(); openModal("helpModal"); });
  $("toolUndo").addEventListener("click", () => { if (!view.drawings.undo()) toast("Nada que deshacer.", "info"); });
  $("toolRedo").addEventListener("click", () => { if (!view.drawings.redo()) toast("Nada que rehacer.", "info"); });
  $("toolDelete").addEventListener("click", () => { if (view.drawings.selected) view.drawings.removeSelected(); else toast("Selecciona un dibujo con el puntero.", "info"); });
  $("toolEye").addEventListener("click", toggleDrawingsHidden);
  $("toolMagnet")?.addEventListener("click", () => toggleMagnet());
  $("drawbarCollapse").addEventListener("click", () => { state.drawbarCollapsed = !state.drawbarCollapsed; saveLS("orodesk.drawbarCollapsed", state.drawbarCollapsed); updateDrawbar(); });
  $$("[data-tool]").forEach((b) => b.addEventListener("click", () => setTool(b.dataset.tool)));
  $("toolLines").addEventListener("click", (e) => e.stopPropagation());

  $$(".mobile-nav button").forEach((b) => b.addEventListener("click", () => {
    const a = b.dataset.mobile;
    $$(".mobile-nav button").forEach((x) => x.classList.toggle("on", x === b));
    if (a !== "more") closeMobileTools();
    if (a === "pointer") { $("drawbar").classList.remove("mobile-open"); setTool("pointer"); }
    if (a === "draw") { $("drawbar").classList.toggle("mobile-open"); }
    if (a === "alerts") openAlerts();
    if (a === "indicators") openIndicators();
    if (a === "analyst") openAnalyst();
    if (a === "more") { $("mobileTools").hidden = !$("mobileTools").hidden; }
  }));

  $("mtClose").addEventListener("click", closeMobileTools);
  $("mobLayers").addEventListener("click", () => { closeMobileTools(); renderLayersChecks(); openMobileToolsPop("layersPop"); });
  $("mobCandles").addEventListener("click", () => { closeMobileTools(); initCandlesPop(); openMobileToolsPop("candlesPop"); });
  $("mobReplay").addEventListener("click", () => { closeMobileTools(); openReplay(); });
  $("mobPanel").addEventListener("click", () => {
    closeMobileTools();
    state.sideOpen = true;
    saveLS("orodesk.side", true);
    updateSideOpen();
    $("sidePanel").classList.add("mobile-show");
  });
  $("mobAccount").addEventListener("click", () => { closeMobileTools(); renderAccount(); openModal("accountModal"); });
  $("mobHelp").addEventListener("click", () => { closeMobileTools(); openModal("helpModal"); });
  $("mtRanges").addEventListener("click", (e) => {
    const b = e.target.closest("[data-range]");
    if (!b) return;
    closeMobileTools();
    setRange(b.dataset.range);
  });

  // side panel delegated actions
  $("sidePanel").addEventListener("click", (e) => {
    const box = e.target.closest("[data-box-alert]");
    if (box) {
      const b = state.context?.box?.today || state.context?.box?.latest;
      if (b) openAlerts({ price: b[box.dataset.boxAlert], dir: box.dataset.boxAlert === "high" ? "above" : "below" });
      return;
    }
    const level = e.target.closest("[data-level]");
    if (level) { addHorizontal(level.dataset.level); return; }
  });

  document.addEventListener("pointerdown", (e) => {
    // Blindaje: e.target puede ser el documento (eventos sintéticos) y no tiene closest.
    const tgt = e.target && typeof e.target.closest === "function" ? e.target : null;
    if (openPop && (!tgt || !tgt.closest(".pop")) && !(openPopAnchor && openPopAnchor.contains(e.target))) closePops();
    if (!tgt || (!tgt.closest(".line-menu") && !tgt.closest("#toolLines"))) $("lineMenu").hidden = true;
    if (!tgt || (!tgt.closest(".zone-menu") && !tgt.closest("#toolZones"))) $("zoneMenu").hidden = true;
    if (!tgt || (!tgt.closest(".more-menu") && !tgt.closest("#toolMore"))) $("moreMenu").hidden = true;
    const mt = $("mobileTools");
    if (mt && !mt.hidden && !e.target.closest("#mobileTools") && !e.target.closest('[data-mobile="more"]')) mt.hidden = true;
  });

  document.addEventListener("keydown", (e) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "") || document.activeElement?.isContentEditable;
    if (e.key === "Escape") {
      if (openPop) { closePops(); return; }
      if (closeTopModal()) return;
      if (!$("analystPanel").hidden) { closeAnalyst(); return; }
      if (!$("sidePanel").classList.contains("hidden") && window.innerWidth <= 1050) return;
      if (state.tool !== "pointer") { setTool("pointer"); return; }
      view.drawings.draft = null; view.draw();
      return;
    }
    if (typing) return;
    if (e.key === "v" || e.key === "V") setTool("pointer");
    else if (e.key === "l" || e.key === "L") setTool("trend");
    else if (e.key === "h" || e.key === "H") setTool("horizontal");
    else if (e.key === "i" || e.key === "I") openIndicators();
    else if (e.key === "a" || e.key === "A") openAnalyst();
    else if (e.key === "r" || e.key === "R") openReplay();
    else if (e.key === "s" || e.key === "S") { clearScenarioDrawing(); }
    else if ((e.key === "m" || e.key === "M") && !e.ctrlKey && !e.metaKey && !e.altKey) toggleMagnet();
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); view.drawings.undo(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") { e.preventDefault(); view.drawings.redo(); }
  });

  window.addEventListener("resize", () => { closePops(); updateSideOpen(); if (openPop) positionPop(openPop, openPopAnchor); });
}

function initAnalystDrag() {
  const panel = $("analystPanel");
  const head = panel ? panel.querySelector(".ap-head") : null;
  if (!panel || !head) return;
  const applySaved = () => {
    if (window.innerWidth <= 720) { panel.style.left = ""; panel.style.top = ""; return; }
    const saved = loadLS("orodesk.analystPos", null);
    if (saved && typeof saved.x === "number" && typeof saved.y === "number") {
      const maxX = Math.max(4, window.innerWidth - Math.min(640, window.innerWidth - 8) - 4);
      const maxY = Math.max(0, window.innerHeight - 80);
      panel.style.left = Math.min(Math.max(4, saved.x), maxX) + "px";
      panel.style.top = Math.min(Math.max(0, saved.y), maxY) + "px";
    }
  };
  applySaved();
  window.addEventListener("resize", applySaved);
  head.addEventListener("pointerdown", (e) => {
    if (window.innerWidth <= 720) return;
    if (e.target.closest("button")) return;
    e.preventDefault();
    const r = panel.getBoundingClientRect();
    const dx = e.clientX - r.left;
    const dy = e.clientY - r.top;
    panel.classList.add("dragging");
    try { head.setPointerCapture(e.pointerId); } catch (_) {}
    const move = (ev) => {
      const maxX = Math.max(4, window.innerWidth - panel.offsetWidth - 4);
      const maxY = Math.max(0, window.innerHeight - 56);
      const x = Math.min(Math.max(4, ev.clientX - dx), maxX);
      const y = Math.min(Math.max(0, ev.clientY - dy), maxY);
      panel.style.left = x + "px";
      panel.style.top = y + "px";
    };
    const up = () => {
      panel.classList.remove("dragging");
      head.removeEventListener("pointermove", move);
      head.removeEventListener("pointerup", up);
      head.removeEventListener("pointercancel", up);
      saveLS("orodesk.analystPos", { x: parseFloat(panel.style.left) || 0, y: parseFloat(panel.style.top) || 0 });
    };
    head.addEventListener("pointermove", move);
    head.addEventListener("pointerup", up);
    head.addEventListener("pointercancel", up);
  });
}

function updateSideOpen() {
  const side = $("sidePanel");
  side.classList.toggle("hidden", !state.sideOpen);
  if (!state.sideOpen) side.classList.remove("mobile-show");
}
function openIndicators() {
  state.indTab = state.indTab || "all";
  renderIndicatorsModal();
  openModal("indModal");
  setTimeout(() => $("indSearch").focus({ preventScroll: true }), 60);
}
function sendAnalystInput() {
  const v = $("analystInput").value.trim();
  if (!v) return;
  $("analystInput").value = "";
  askAnalyst(v);
}
function dictate() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return toast("Este navegador no permite dictar. Escribe la pregunta.", "info");
  try {
    const r = new SR();
    r.lang = "es-ES"; r.interimResults = false; r.maxAlternatives = 1;
    r.onresult = (ev) => { const t = ev.results[0][0].transcript; $("analystInput").value = t; askAnalyst(t); };
    r.onerror = () => toast("No te pude oír.", "red");
    r.start();
    toast("Escuchando…", "info");
  } catch { toast("No se pudo activar el micrófono.", "red"); }
}

/* names used in inline handlers above (avoid lint warnings) */
void fmtCompact; void chartCrosshair; void emphasizeLegend; void defaultsFor;

/* ------------------------------------------------------------------ portada + arranque */
function initLandingHours() {
  // Reloj de sesiones de la portada: mismas ventanas que engine/sessions.py (hora NY).
  const land = document.getElementById("landing");
  const needle = document.getElementById("lndHrsNeedle");
  if (!land || !needle) return;
  const SESS = [
    // Ventanas en minutos de Nueva York. Asia cruza medianoche: 20:00–02:00 (+1 día).
    { key: "asia", name: "Asia", start: 1200, end: 1560 },
    { key: "londres", name: "Londres", start: 120, end: 300 },
    { key: "ny", name: "Nueva York", start: 480, end: 720 },
    { key: "caja", name: "Caja NY", start: 555, end: 570 },
  ];
  const inSess = (x, mod) => (x.end <= 1440 ? mod >= x.start && mod < x.end : mod >= x.start || mod < x.end - 1440);
  const minsLeft = (x, mod) => (x.end <= 1440 ? x.end : mod >= x.start ? x.end : x.end - 1440) - mod;
  const fmtNyT = new Intl.DateTimeFormat("es-ES", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  const fmtNyD = new Intl.DateTimeFormat("es-ES", { timeZone: "America/New_York", weekday: "short", day: "numeric", month: "short" });
  const fmtLoc = new Intl.DateTimeFormat("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  const partsOf = (fmt, d) => { const o = {}; for (const p of fmt.formatToParts(d)) if (p.type !== "literal") o[p.type] = p.value; return o; };
  const off = -new Date().getTimezoneOffset();
  const offAbs = Math.abs(off);
  const tzTxt = `UTC${off >= 0 ? "+" : "−"}${Math.floor(offAbs / 60)}${offAbs % 60 ? ":" + String(offAbs % 60).padStart(2, "0") : ""}`;
  const $id = (id) => document.getElementById(id);
  const refs = {
    nyT: $id("lndNyClock"), nyD: $id("lndNyDate"), locT: $id("lndLocalClock"), locZ: $id("lndLocalZone"),
    pill: $id("lndHoursPill"), state: $id("lndHoursState"), next: $id("lndHoursNext"),
    needleT: $id("lndHrsNeedleTime"), fClock: $id("lndFloatClock"), fState: $id("lndFloatState"),
  };
  const bands = [...land.querySelectorAll(".lnd-band[data-sess]")];
  const legs = [...land.querySelectorAll(".lnd-hours-legend li[data-sess]")];
  const setTxt = (node, v) => { if (node && node.textContent !== v) node.textContent = v; };
  const p2 = (n) => String(n).padStart(2, "0");
  const dur = (mins) => {
    const m = Math.max(1, Math.round(mins));
    if (m < 60) return `${m} min`;
    const h = Math.floor(m / 60), r = m % 60;
    return r ? `${h} h ${r} min` : `${h} h`;
  };
  if (refs.locZ) refs.locZ.textContent = tzTxt;
  const tick = () => {
    const now = new Date();
    const ny = partsOf(fmtNyT, now);
    const h = Number(ny.hour) % 24, m = Number(ny.minute), s = Number(ny.second);
    const mod = h * 60 + m + s / 60;
    const hmNow = `${p2(h)}:${p2(m)}`;
    const p = Math.min(100, Math.max(0, (mod / 1440) * 100));
    needle.style.left = p.toFixed(3) + "%";
    needle.style.setProperty("--tx", p < 5 ? "0%" : p > 95 ? "-100%" : "-50%");
    setTxt(refs.nyT, `${hmNow}:${p2(s)}`);
    setTxt(refs.nyD, fmtNyD.format(now));
    setTxt(refs.locT, fmtLoc.format(now));
    setTxt(refs.needleT, hmNow);
    const active = SESS.filter((x) => inSess(x, mod));
    const keys = new Set(active.map((x) => x.key));
    for (const b of bands) b.classList.toggle("is-on", keys.has(b.dataset.sess));
    for (const li of legs) li.classList.toggle("is-on", keys.has(li.dataset.sess));
    const caja = active.find((x) => x.key === "caja");
    const rest = active.filter((x) => x.key !== "caja");
    let state, nextTxt;
    if (active.length) {
      if (caja) {
        state = rest.length ? `En ventana: ${rest.map((x) => x.name).join(" + ")} · caja abierta` : "Caja NY abierta";
        nextTxt = `La caja NY cierra en ${dur(minsLeft(caja, mod))}`;
      } else {
        state = `En ventana: ${active.map((x) => x.name).join(" + ")}`;
        nextTxt = `Cierra en ${dur(Math.max(...active.map((x) => minsLeft(x, mod))))}`;
      }
    } else {
      let best = null;
      for (const x of SESS) {
        const d = (x.start - mod + 1440) % 1440;
        if (d > 0 && (!best || d < best.d)) best = { d, name: x.name };
      }
      state = "Fuera de ventana";
      nextTxt = best ? `Próxima: ${best.name} en ${dur(best.d)}` : "";
    }
    setTxt(refs.state, state);
    setTxt(refs.next, nextTxt);
    if (refs.pill) refs.pill.classList.toggle("is-off", !active.length);
    setTxt(refs.fClock, `Nueva York · ${hmNow}`);
    setTxt(refs.fState, active.length ? `${active.map((x) => x.name).join(" + ")} · hora NY` : "Fuera de ventana · hora NY");
  };
  tick();
  requestAnimationFrame(() => needle.classList.add("is-live"));
  setInterval(() => { if (!land.hidden) tick(); }, 1000);
}

function initLandingFx() {
  const land = document.getElementById("landing");
  if (!land) return;
  initLandingHours();
  const progress = document.getElementById("lndProgress");
  const sections = ["sesiones", "metodo", "funciones", "planes", "preguntas"]
    .map((id) => document.getElementById(id))
    .filter(Boolean);
  const navLinks = [...document.querySelectorAll(".lnd-nav a")];
  const update = () => {
    const max = land.scrollHeight - land.clientHeight;
    const p = max > 0 ? land.scrollTop / max : 0;
    if (progress) progress.style.transform = `scaleX(${p})`;
    let current = null;
    for (const sec of sections) {
      if (sec.getBoundingClientRect().top <= 110) current = sec;
    }
    for (const a of navLinks) {
      a.classList.toggle("is-active", !!(current && a.getAttribute("href") === "#" + current.id));
    }
  };
  update();
  land.addEventListener("scroll", update, { passive: true });
  // Stagger por grupo: cada grid declara .lnd-stagger y sus hijos .lnd-reveal esperan su turno.
  for (const grid of land.querySelectorAll(".lnd-stagger")) {
    [...grid.querySelectorAll(":scope > .lnd-reveal")].forEach((el, i) => {
      el.style.transitionDelay = `${Math.min(i * 90, 300)}ms`;
    });
  }
  const revealEls = [...land.querySelectorAll(".lnd-reveal")];
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver((entries, obs) => {
      for (const e of entries) {
        if (e.isIntersecting) {
          e.target.classList.add("is-in");
          obs.unobserve(e.target);
        }
      }
    }, { root: land, threshold: 0.12 });
    for (const el of revealEls) io.observe(el);
  } else {
    for (const el of revealEls) el.classList.add("is-in");
  }
}

let appStarted = false;

function showLanding() {
  const landing = $("landing");
  if (landing) landing.hidden = false;
  const app = $("app");
  if (app) app.hidden = true;
}

function startApp() {
  if (appStarted) return;
  appStarted = true;
  const landing = $("landing");
  if (landing) landing.hidden = true;
  const app = $("app");
  if (app) app.hidden = false;
  init();
}

async function bootstrap() {
  // Detalles de la portada: barra de progreso, reveal al bajar y enlace activo.
  initLandingFx();
  // Un 401 en cualquier fetch (api.js) detiene la app y vuelve a la portada.
  let leaving = false;
  window.addEventListener("orodesk:unauthorized", () => {
    if (leaving) return;
    leaving = true;
    try { sessionStorage.setItem("orodesk.authNotice", "Tu sesión caducó. Entra de nuevo."); } catch {}
    location.reload();
  });
  // Sin sesión válida no se inicializa nada del escritorio: solo se ve la portada.
  onAuthChange((ev) => {
    if (ev?.type === "login" || ev?.type === "register" || ev?.type === "reset") { startApp(); return; }
    if (ev?.type === "logout") { location.reload(); return; }
    if (ev?.type === "expired") {
      // Si ya estábamos dentro del escritorio, se recarga en la portada con aviso.
      // Si pasa durante el arranque, auth.js ya abrió el modal de login.
      if (!appStarted) return;
      try { sessionStorage.setItem("orodesk.authNotice", "Tu sesión caducó. Entra de nuevo."); } catch {}
      location.reload();
    }
  });
  const ok = await initAuth();
  if (ok) startApp();
  else showLanding();
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bootstrap);
else bootstrap();
