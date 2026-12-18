/* Gráfico principal: velas, EMA 9, VWAP, sesiones (Tokio/Londres/NY pre/NY apertura) y dibujos. El plan del analista solo se pinta si el usuario lo marca. */
import { chartTick, chartCrosshair, fmtPrice, nyTime } from "./api.js?v=20261217-29";
import { IndicatorEngine } from "./indicators.js?v=20261217-29";
import { DEFAULT_VSESSIONS, buildVisualBands, maxSessionSeconds } from "./vsessions.js?v=20261217-29";

const COLORS = {
  up: "#0c9b62",
  down: "#e5484d",
  upSoft: "rgba(12,155,98,.10)",
  downSoft: "rgba(229,72,77,.09)",
  purple: "#7a1fe0",
  cyan: "#0891b2",
  ink: "#16131d",
  muted: "#8b8597"
};

// Las franjas de sesión se configuran en vsessions.js (color, nombre y horario NY).
const CAJA_FILL = "rgba(246,196,69,.14)";
const LABEL_ROWS_MAX = 4;
const LABEL_GAP = 6;

// Abreviaturas de sesiones para las etiquetas del gráfico (para que quepan
// todas y no se vean apretadas). Los solapes se abrevian por partes: LDN+NY.
const SHORT_BY_KEY = { asia: "ASIA", londres: "LDN", ny_pre: "NY pre", ny_am: "NY" };
function shortBandLabel(b) {
  const one = (k) => SHORT_BY_KEY[k] || (b.name && b.name.length <= 8 ? b.name : String(k || "?").slice(0, 6));
  if (Array.isArray(b.parts) && b.parts.length > 1) return b.parts.map((k) => SHORT_BY_KEY[k] || k).join("+");
  return one(b.key);
}

/* Niveles por defecto del Fibonacci (estilo TradingView, con paleta propia).
 * Cada figura guarda su propia copia (valor, visible y color) en `levels`. */
export const FIB_LEVELS = [
  { v: 0, on: true, color: "#9aa0aa" },
  { v: 0.236, on: true, color: "#e5484d" },
  { v: 0.382, on: true, color: "#f0a020" },
  { v: 0.5, on: true, color: "#0c9b62" },
  { v: 0.618, on: true, color: "#0891b2" },
  { v: 0.786, on: true, color: "#7a1fe0" },
  { v: 1, on: true, color: "#9aa0aa" }
];

// Canal paralelo: base por A,B; paralela por C (mismo ángulo); mediana entre ambas.
// Las tres líneas se extienden por todo el ancho del plot.
function channelGeom(a, b, c, W, H) {
  if (Math.abs(b.x - a.x) < 1e-6) {
    const mx = (a.x + c.x) / 2;
    return { vert: true, m: 0, d: 0, base: [[a.x, 0], [a.x, H]], par: [[c.x, 0], [c.x, H]], mid: [[mx, 0], [mx, H]] };
  }
  const m = (b.y - a.y) / (b.x - a.x);
  const d = c.y - a.y - m * (c.x - a.x);
  const y0 = a.y - m * a.x, y1 = y0 + m * W;
  return { vert: false, m, d, base: [[0, y0], [W, y1]], par: [[0, y0 + d], [W, y1 + d]], mid: [[0, y0 + d / 2], [W, y1 + d / 2]] };
}

// Posición: proyección de la caja (velas a la derecha) y tamaño de lote por defecto.
// XAUUSD: 1 lote = 100 oz → cada $1 de movimiento de precio son $100 por lote.
const POS_DEFAULT_PROJ = 20;
const POS_DEFAULT_LOTS = 0.1;
const XAU_CONTRACT = 100;

function posProj(it) {
  const n = Math.round(+it?.projection);
  return Number.isFinite(n) && n > 0 ? Math.min(1000, n) : POS_DEFAULT_PROJ;
}
function posLots(it) {
  const l = +it?.lots;
  return Number.isFinite(l) && l > 0 ? Math.min(1000, l) : POS_DEFAULT_LOTS;
}
function fmtMoney(v) {
  const a = Math.abs(Number(v) || 0);
  return "$" + (a >= 10000 ? a.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : a.toFixed(2));
}

// Geometría en pantalla de la Posición: entrada + SL + 1..n TP. La caja va de la
// vela de entrada a `proyección` velas a la derecha (nunca hasta el borde por defecto)
// y se recorta al ancho visible del plot.
function posGeom(view, it, plotW) {
  const raw = Array.isArray(it?.points) ? it.points : [];
  if (raw.length < 3) return null;
  const enX = view.xForTime(raw[0].time), enY = view.yForPrice(raw[0].price);
  if (enX == null || enY == null) return null;
  const levels = [];
  for (let i = 1; i < raw.length; i++) {
    const y = view.yForPrice(raw[i].price);
    if (y == null) return null;
    levels.push({ idx: i, x: enX, y, price: raw[i].price, time: raw[i].time });
  }
  const sl = levels[0], tps = levels.slice(1);
  const xr = view.xForTimeAfter(raw[0].time, posProj(it));
  const right = Math.min(plotW, Math.max(enX + 6, xr == null ? enX + 6 : xr));
  const ys = [enY, ...levels.map((l) => l.y)];
  const top = Math.min(...ys), bot = Math.max(...ys);
  return { en: { x: enX, y: enY, price: raw[0].price, time: raw[0].time }, sl, tps, right, top, bot };
}

// Riesgo/beneficio de la Posición: riesgo en $, ganancia potencial y R:R de cada TP.
function posCalc(it) {
  const raw = Array.isArray(it?.points) ? it.points : [];
  if (raw.length < 3) return null;
  const entry = +raw[0].price, stop = +raw[1].price;
  const lots = posLots(it);
  const riskPts = Math.abs(entry - stop);
  const riskUsd = riskPts * lots * XAU_CONTRACT;
  const tps = raw.slice(2).map((p, i) => {
    const gainPts = Math.abs(+p.price - entry);
    return { n: i + 1, price: +p.price, gainUsd: gainPts * lots * XAU_CONTRACT, rr: riskPts ? gainPts / riskPts : 0 };
  });
  return { entry, stop, lots, riskPts, riskUsd, tps };
}

function hexA(hex, a) {
  const n = parseInt(String(hex).replace("#", ""), 16) || 0;
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

// Duración nominal de cada vela según la temporalidad (segundos).
function tfSeconds(tf) {
  return tf === "1m" ? 60 : tf === "5m" ? 300 : tf === "15m" ? 900 : tf === "30m" ? 1800
    : tf === "1h" ? 3600 : tf === "2h" ? 7200 : tf === "4h" ? 14400 : tf === "12h" ? 43200 : 86400;
}

function rounded(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

export class ChartView {
  constructor({ el, overlay, LC, onCrosshair, onLegend, onDrawingsChange, onSelectDrawing, onToolFinish }) {
    this.el = el;
    this.overlay = overlay;
    this.ctx2d = overlay.getContext("2d");
    this.LC = LC;
    this.tf = "5m";
    this.candles = [];
    this.style = "candles";
    this.layers = {};
    this.context = null;
    this.vsessionsCfg = null;
    this.tool = "pointer";
    this.onCrosshair = onCrosshair;
    this.onLegend = onLegend;
    this.onDrawingsChange = onDrawingsChange;
    this.onSelectDrawing = onSelectDrawing;
    this.onToolFinish = onToolFinish;
    this.priceLines = [];
    this.markersApi = null;
    this.lastBar = null;
    this.showDayLines = true;
    this._size = { w: 0, h: 0 };
    this._watermark = null;
    this.digits = 2;
    this.symbol = "XAUUSD";
    // --- render por frame (rAF) con caché de capas estáticas y región sucia ---
    this._raf = 0;            // id del frame programado (0 = ninguno)
    this._painted = false;    // ¿hay un frame válido en el overlay?
    this._keys = null;        // claves de capas estáticas del último frame
    this._lastKey = "";       // clave global del último frame (para saltar repintados inútiles)
    this._dynBox = null;      // última caja ocupada por dibujos/borrador (px CSS, recortada al canvas)
    this._cache = {};         // capas estáticas en canvas fuera de pantalla
    this._lastFrame = null;   // { mode, area, layers } del último pintado
    this._stats = {
      frames: 0, skipped: 0, full: 0, partial: 0,
      static: {
        sessions: { paints: 0, reuses: 0 },
        smc: { paints: 0, reuses: 0 },
        fractal: { paints: 0, reuses: 0 },
        box: { paints: 0, reuses: 0 },
        levels: { paints: 0, reuses: 0 }
      }
    };

    this.chart = LC.createChart(el, {
      autoSize: true,
      layout: {
        background: { type: "solid", color: "#ffffff" },
        textColor: "#948da1",
        fontFamily: "Inter, system-ui, -apple-system, Segoe UI, sans-serif",
        fontSize: 10,
        attributionLogo: false
      },
      grid: {
        vertLines: { color: "#f7f3fa" },
        horzLines: { color: "#f5f1f9" }
      },
      rightPriceScale: {
        borderVisible: false,
        entireTextOnly: false,
        minimumWidth: 62,
        scaleMargins: { top: 0.08, bottom: 0.15 }
      },
      leftPriceScale: { visible: false },
      timeScale: {
        borderVisible: false,
        rightOffset: 7,
        barSpacing: 7.5,
        minBarSpacing: 0.02,
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time) => chartTick(time, this.tf)
      },
      crosshair: {
        mode: 1,
        vertLine: { color: "#a78bfa", width: 1, style: 2, labelBackgroundColor: "#7a1fe0" },
        horzLine: { color: "#c4b5fd", width: 1, style: 2, labelBackgroundColor: "#7a1fe0" }
      },
      localization: {
        locale: "es-ES",
        priceFormatter: (p) => Number(p).toFixed(2),
        timeFormatter: (t) => chartCrosshair(t)
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
      kineticScroll: { touch: true, mouse: false }
    });

    this.indicatorEngine = new IndicatorEngine(this.chart, LC, onLegend);
    this._createPriceSeries();

    try {
      this._watermark = LC.createTextWatermark(this.chart.panes()[0], {
        horzAlign: "center",
        vertAlign: "center",
        lines: [
          { text: "OroDesk", color: "rgba(33,24,48,.035)", fontSize: 88, fontFamily: "Inter, system-ui, sans-serif", fontStyle: "bold" },
          { text: "XAUUSD · 5m", color: "rgba(33,24,48,.045)", fontSize: 22, fontFamily: "Inter, system-ui, sans-serif" }
        ]
      });
    } catch {}

    this.chart.subscribeCrosshairMove((param) => {
      if (!param || !param.time) { this.onCrosshair?.(this.candles[this.candles.length - 1] || null); return; }
      const c = this.candles.find((x) => x.time === param.time);
      this.onCrosshair?.(c || this.candles[this.candles.length - 1] || null);
    });
    this.chart.subscribeClick((param) => {
      if (this.tool !== "pointer" || !param?.point) return;
      const hit = this.drawings?.hitTest(param.point.x, param.point.y);
      this.drawings?.select(hit);
      this.onSelectDrawing?.(hit);
      this.draw();
    });
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(() => this.draw());

    this.drawings = new DrawingLayer(this, {
      onChange: (items) => this.onDrawingsChange?.(items),
      // Al terminar de colocar una figura volvemos solo a la herramienta Puntero
      // (como TradingView/Yupa) para que se pueda seleccionar y modificar al toque.
      onFinish: () => this.onToolFinish?.()
    });

    this._ro = new ResizeObserver(() => this._resize());
    this._ro.observe(this.el);
    this._resize();
    // Arrastrar el eje de precio (escala vertical) o hacer zoom sobre él no
    // dispara el ResizeObserver del contenedor ni cambia el rango lógico: el
    // overlay se quedaría con las coordenadas viejas. Repintamos en cada
    // interacción con el gráfico para que las figuras sigan al precio al instante.
    this._pressing = false;
    this._raf = 0;
    // El rAF corre después de que lightweight-charts procese el evento, así la
    // escala ya está actualizada cuando se repinta el overlay.
    this._queueDraw = () => {
      if (this._raf) return;
      this._raf = requestAnimationFrame(() => { this._raf = 0; this.draw(); });
    };
    this.el.addEventListener("pointerdown", () => { this._pressing = true; }, true);
    this._onMove = () => { if (this._pressing) this._queueDraw(); };
    this._onUp = () => { if (this._pressing) { this._pressing = false; this.draw(); this._queueDraw(); } };
    window.addEventListener("pointermove", this._onMove, { passive: true });
    window.addEventListener("pointerup", this._onUp, true);
    window.addEventListener("pointercancel", this._onUp, true);
    this.el.addEventListener("wheel", this._queueDraw, { passive: true });
    // Red de seguridad: repinta solo el overlay 1 vez por segundo.
    // Toasts/data/layers/ranges ya llaman draw() directo.
    this._tick = setInterval(() => this.draw(), 1000);
  }

  _resize() {
    const r = this.el.getBoundingClientRect();
    this._size = { w: r.width, h: r.height };
    const dpr = window.devicePixelRatio || 1;
    this.overlay.width = Math.max(1, Math.round(r.width * dpr));
    this.overlay.height = Math.max(1, Math.round(r.height * dpr));
    this.overlay.style.width = r.width + "px";
    this.overlay.style.height = r.height + "px";
    this.ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
    // El canvas se redimensiona (se borra): el próximo frame debe ser completo.
    this._painted = false;
    this.draw();
  }

  get width() { return this._size.w || this.el.clientWidth; }
  get height() { return this._size.h || this.el.clientHeight; }
  get plotWidth() {
    try {
      const w = this.chart.priceScale("right").width();
      return Math.max(10, this.width - (w || 62));
    } catch { return Math.max(10, this.width - 62); }
  }
  get plotHeight() {
    try {
      const ts = this.chart.timeScale();
      if (typeof ts.height === "function") return this.height - (ts.height() || 26);
    } catch {}
    return this.height - 26;
  }

  xForTime(t) {
    if (t == null) return null;
    try { return this.chart.timeScale().timeToCoordinate(t); } catch { return null; }
  }
  // Como xForTime, pero cubre los tiempos que no son vela exacta:
  // - Fuera de la serie: extrapola con la separación de velas.
  // - Dentro de un hueco (finde/feriado, el eje comprime los huecos): interpola
  //   entre las dos velas que lo rodean (error máximo ~1 vela).
  // Así una figura con un punto así se sigue dibujando/acotando en vez de
  // desaparecer. Devuelve null solo si no se puede situar.
  xForTimeAny(t) {
    const x = this.xForTime(t);
    if (x != null) return x;
    const cs = this.candles;
    if (!cs || cs.length < 2 || t == null || !Number.isFinite(+t)) return null;
    const first = cs[0], last = cs[cs.length - 1];
    if (t > last.time) {
      const xl = this.xForTime(last.time);
      const step = last.time - cs[cs.length - 2].time;
      if (xl == null || !(step > 0)) return null;
      return xl + ((t - last.time) / step) * this._barSpacingPx(cs.length - 1);
    }
    if (t < first.time) {
      const xf = this.xForTime(first.time);
      const step = cs[1].time - first.time;
      if (xf == null || !(step > 0)) return null;
      return xf - ((first.time - t) / step) * this._barSpacingPx(0);
    }
    let lo = 0, hi = cs.length - 1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const mt = cs[mid].time;
      if (mt === t) return this.xForTime(t);
      if (mt < t) lo = mid + 1; else hi = mid - 1;
    }
    const a = cs[Math.max(0, hi)], b = cs[Math.min(cs.length - 1, lo)];
    if (!a || !b || !(b.time > a.time)) return null;
    const xa = this.xForTime(a.time), xb = this.xForTime(b.time);
    if (xa == null || xb == null) return null;
    return xa + ((t - a.time) / (b.time - a.time)) * (xb - xa);
  }
  yForPrice(p) {
    if (p == null || !this.mainSeries) return null;
    try { return this.mainSeries.priceToCoordinate(p); } catch { return null; }
  }
  // Coordenada x de la vela situada `bars` velas a la derecha de `t` (índice lógico
  // en la serie). Si se pasa de la última vela, extrapola con la separación entre
  // velas para que la caja de Posición conserve su ancho real (proyección).
  xForTimeAfter(t, bars) {
    const n = Math.max(0, Math.round(+bars || 0));
    const x0 = this.xForTime(t);
    if (x0 == null) return null;
    if (!n) return x0;
    const cs = this.candles;
    if (!cs || !cs.length) return x0;
    let idx = -1, lo = 0, hi = cs.length - 1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const mt = cs[mid].time;
      if (mt === t) { idx = mid; break; }
      if (mt < t) lo = mid + 1; else hi = mid - 1;
    }
    if (idx < 0) {
      // t no está en la serie (hueco): desplaza con la separación de la vela más cercana.
      const k = Math.max(0, Math.min(cs.length - 1, lo - 1));
      const xk = this.xForTime(cs[k].time);
      const sp = this._barSpacingPx(k);
      return (xk != null ? xk : x0) + (n + Math.max(0, lo - 1 - k)) * sp + (x0 - (xk ?? x0));
    }
    const j = idx + n;
    if (j < cs.length) {
      const xj = this.xForTime(cs[j].time);
      if (xj != null) return xj;
    }
    const lastI = cs.length - 1;
    const xl = this.xForTime(cs[lastI].time);
    if (xl == null) return x0;
    return xl + (j - lastI) * this._barSpacingPx(lastI);
  }
  _barSpacingPx(i) {
    const cs = this.candles;
    if (cs && cs.length >= 2) {
      const k = Math.max(0, Math.min(cs.length - 2, i - 1));
      const xa = this.xForTime(cs[k].time), xb = this.xForTime(cs[k + 1].time);
      if (xa != null && xb != null && Math.abs(xb - xa) > 1e-9) return xb - xa;
    }
    try { const s = this.chart.timeScale().options?.().barSpacing; if (Number.isFinite(s) && s > 0) return s; } catch {}
    return 8;
  }
  timeAt(x) {
    try { return this.chart.timeScale().coordinateToTime(x); } catch { return null; }
  }
  priceAt(y) {
    try { return this.mainSeries.coordinateToPrice(y); } catch { return null; }
  }

  _createPriceSeries() {
    if (this.mainSeries) {
      try { this.chart.removeSeries(this.mainSeries); } catch {}
      this.mainSeries = null;
    }
    const style = this.style;
    if (style === "bars") {
      this.mainSeries = this.chart.addSeries(this.LC.BarSeries, {
        upColor: COLORS.up, downColor: COLORS.down,
        thinBars: false, priceLineVisible: true, priceLineColor: "#b9b1c7",
        priceLineStyle: 2, lastValueVisible: true
      }, 0);
    } else if (style === "line") {
      this.mainSeries = this.chart.addSeries(this.LC.LineSeries, {
        color: COLORS.purple, lineWidth: 2, priceLineVisible: true,
        priceLineColor: "#b9b1c7", priceLineStyle: 2, lastValueVisible: true,
        crosshairMarkerVisible: true, crosshairMarkerRadius: 3
      }, 0);
    } else {
      this.mainSeries = this.chart.addSeries(this.LC.CandlestickSeries, {
        upColor: COLORS.up, downColor: COLORS.down,
        wickUpColor: COLORS.up, wickDownColor: COLORS.down,
        borderUpColor: COLORS.up, borderDownColor: COLORS.down,
        priceLineVisible: true, priceLineColor: "#b9b1c7", priceLineStyle: 2,
        lastValueVisible: true
      }, 0);
    }
    try { this.markersApi = this.LC.createSeriesMarkers(this.mainSeries, []); } catch { this.markersApi = null; }
    if (this.candles.length) {
      this.mainSeries.setData(this.candles);
      this._applyPriceLines();
      this._applyMarkers();
    }
  }

  setStyle(style) {
    if (style === this.style) return;
    this.style = style;
    this._createPriceSeries();
    this.draw();
  }

  setTf(tf) {
    this.tf = tf;
    this.chart.applyOptions({
      timeScale: { tickMarkFormatter: (time) => chartTick(time, this.tf) }
    });
    try {
      if (this._watermark) {
        this._watermark.applyOptions({
          lines: [
            { text: "OroDesk", color: "rgba(33,24,48,.035)", fontSize: 88, fontFamily: "Inter, system-ui, sans-serif", fontStyle: "bold" },
            { text: `${this.symbol} · ${tf}`, color: "rgba(33,24,48,.045)", fontSize: 22, fontFamily: "Inter, system-ui, sans-serif" }
          ]
        });
      }
    } catch {}
  }

  setSymbol(symbol) {
    this.symbol = symbol || "XAUUSD";
    this.setTf(this.tf);
  }

  setPriceDigits(digits, point) {
    const nd = Number.isFinite(+digits) ? +digits : 2;
    this.digits = nd;
    const minMove = point && +point > 0 ? +point : Math.pow(10, -nd);
    this.chart.applyOptions({
      localization: {
        locale: "es-ES",
        priceFormatter: (p) => (+p).toLocaleString("en-US", { minimumFractionDigits: nd, maximumFractionDigits: nd }),
        timeFormatter: (t) => chartCrosshair(t)
      }
    });
    try {
      this.mainSeries.applyOptions({ priceFormat: { type: "price", precision: nd, minMove } });
    } catch {}
  }

  setData(candles, { tf, fit = false, keepRange = true } = {}) {
    if (tf) this.setTf(tf);
    this.candles = (candles || []).slice().sort((a, b) => a.time - b.time);
    this.mainSeries.setData(this.candles);
    this.indicatorEngine.setCandles(this.candles, true);
    this._applyPriceLines();
    this._applyMarkers();
    if (fit) this.fitContent();
    else if (!keepRange) this.setPreset("1d");
    this.draw();
  }

  updateBar(bar) {
    if (!bar || !this.candles.length) return false;
    const last = this.candles[this.candles.length - 1];
    if (bar.time === last.time) {
      this.candles[this.candles.length - 1] = bar;
      try { this.mainSeries.update(bar); } catch {}
      return false;
    }
    if (bar.time > last.time) {
      this.candles.push(bar);
      try { this.mainSeries.update(bar); } catch {}
      this.indicatorEngine.setCandles(this.candles, true);
      this._applyPriceLines();
      this._applyMarkers();
      this.draw();
      return true;
    }
    return false;
  }

  setVisiblePreset(preset) {
    const c = this.candles;
    if (!c.length) return;
    if (preset === "all") { this.fitContent(); return; }
    const last = c[c.length - 1].time;
    const barSec = tfSeconds(this.tf);
    const days = { "1d": 1, "5d": 5, "1m": 30, "3m": 90, "6m": 180, ytd: 365 }[preset] || 1;
    let from = last - days * 86400;
    if (preset === "ytd") {
      const d = new Date(last * 1000);
      from = Date.UTC(d.getUTCFullYear(), 0, 1) / 1000;
    }
    const to = last + barSec * 8;
    try { this.chart.timeScale().setVisibleRange({ from, to }); } catch {}
    this.draw();
  }

  fitContent() {
    try { this.chart.timeScale().fitContent(); } catch {}
    this.draw();
  }

  focusRange(from, to) {
    try { this.chart.timeScale().setVisibleRange({ from, to }); } catch {}
    this.draw();
  }

  setIndicators(instances) {
    this.indicatorEngine.setInstances(instances);
    this.draw();
  }

  setDrawings(items) {
    this.drawings.setItems(items);
    this.draw();
  }

  setLayers(layers) {
    this.layers = { ...layers };
    this._applyPriceLines();
    this._applyMarkers();
    this.draw();
  }

  setContext(ctx) {
    this.context = ctx;
    this._applyPriceLines();
    this._applyMarkers();
    this.draw();
  }

  setVisualSessions(cfg) {
    this.vsessionsCfg = cfg || null;
    this.draw();
  }

  setTool(tool) {
    this.tool = tool;
    const active = tool !== "pointer";
    this.overlay.classList.toggle("active", active);
    try {
      this.chart.applyOptions({ handleScroll: !active, handleScale: !active });
    } catch {}
    this.drawings?.setTool(tool);
  }

  setDrawingsHidden(hidden) {
    this.drawings.hidden = hidden;
    this.draw();
  }

  setDayLines(on) {
    this.showDayLines = !!on;
    this._applyPriceLines();
    this.draw();
  }

  _applyPriceLines() {
    if (!this.mainSeries) return;
    for (const l of this.priceLines) { try { this.mainSeries.removePriceLine(l); } catch {} }
    this.priceLines = [];
    const add = (price, title, color, style, axis = true, width = 1) => {
      if (price == null || !Number.isFinite(+price)) return;
      try {
        this.priceLines.push(this.mainSeries.createPriceLine({
          price: +price, color, lineWidth: width, lineStyle: style,
          axisLabelVisible: axis, title
        }));
      } catch {}
    };
    if (this.showDayLines && this.layers.levels !== false && this.context?.quote) {
      const q = this.context.quote;
      if (q.day_high) add(q.day_high, "Máx día", "rgba(229,72,77,.5)", 3, false);
      if (q.day_low) add(q.day_low, "Mín día", "rgba(12,155,98,.5)", 3, false);
    }
  }

  _applyMarkers() {
    // SMC y fractales se pintan en el overlay (con capas estáticas cacheadas):
    // así no dependen de que el timestamp caiga exacto en una vela cargada y
    // funcionan en cualquier temporalidad. Los marcadores nativos quedan vacíos.
    if (!this.markersApi) return;
    try { this.markersApi.setMarkers([]); } catch {}
  }

  // Agenda el pintado para el próximo frame. Varias llamadas dentro del mismo
  // frame se funden en una sola (requestAnimationFrame).
  draw() {
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => { this._raf = 0; this.renderNow(); });
  }

  // Claves de las capas estáticas: si no cambian, su bitmap en caché se reutiliza
  // (no se vuelven a ejecutar _drawSessions / _drawSmc / _drawBox / _drawLevels).
  _layerKeys(plotW, plotH) {
    const dpr = window.devicePixelRatio || 1;
    const W = this.width, H = this.height;
    let visFrom = "", visTo = "", lFrom = "", lTo = "";
    let lr = null;
    try { const vr = this.chart.timeScale().getVisibleRange(); if (vr) { visFrom = Math.round(vr.from * 100) / 100; visTo = Math.round(vr.to * 100) / 100; } } catch {}
    try { lr = this.chart.timeScale().getVisibleLogicalRange(); if (lr) { lFrom = Math.round(lr.from * 100) / 100; lTo = Math.round(lr.to * 100) / 100; } } catch {}
    const lastT = this.candles.length ? this.candles[this.candles.length - 1].time : "";
    const xview = `${W}x${H}@${dpr}|${plotW.toFixed(2)}x${plotH.toFixed(2)}|v${visFrom}-${visTo}|l${lFrom}-${lTo}|n${this.candles.length}:${lastT}`;
    // Referencia de la escala vertical con una vela visible (precios reales):
    // yForPrice(0)/yForPrice(1) queda fuera de rango y no refleja el zoom
    // vertical que se hace arrastrando el eje de precio.
    const ri = lr ? Math.max(0, Math.min(this.candles.length - 1, Math.round(lr.to))) : this.candles.length - 1;
    const ref = this.candles.length ? (this.candles[ri] || this.candles[this.candles.length - 1]) : null;
    const ylo = ref ? this.yForPrice(ref.low) : null;
    const yhi = ref ? this.yForPrice(ref.high) : null;
    const yview = `y${ylo == null ? "" : (+ylo).toFixed(2)}-${yhi == null ? "" : (+yhi).toFixed(2)}`;
    const c = this.context;
    const off = "off";
    const keys = { xview, yview, size: `${W}x${H}@${dpr}`, sessions: off, smc: off, box: off, levels: off, fractal: off };
    if (!c) return keys;
    if (this.layers.sessions !== false) {
      // Sesiones: dependen de la vista horizontal, tf, config, velas y del minuto
      // actual (franja "en vivo", bombillita y paso de hora). No del precio.
      keys.sessions = `${xview}|h${this.tf}|m${Math.floor(Date.now() / 60000)}|${JSON.stringify(this.vsessionsCfg || DEFAULT_VSESSIONS)}`;
    }
    const showSmc = this.layers.smc !== false;
    const showFvgs = this.layers.fvgs !== false;
    if (showSmc || showFvgs) {
      // Clave única para la caché de SMC+FVG; los toggles van dentro para que
      // activar solo FVG (sin SMC) o solo SMC fuerce repintado.
      const smc = c.smc || null;
      const data = smc ? [
        showSmc ? smc.orderBlocks || null : null,
        showSmc ? smc.events || null : null,
        showSmc ? smc.swings || null : null,
        showSmc ? smc.liquidity || null : null,
        showFvgs ? smc.fvgs || null : null
      ] : null;
      keys.smc = `${xview}|${yview}|s${showSmc ? 1 : 0}|f${showFvgs ? 1 : 0}|${JSON.stringify(data)}`;
    }
    if (this.layers.box !== false) keys.box = `${xview}|${yview}|${JSON.stringify(c.box?.today || c.box?.latest || null)}`;
    if (this.layers.levels !== false) keys.levels = `${xview}|${yview}|${JSON.stringify(c.levels?.levels || null)}`;
    if (this.layers.fractal) {
      keys.fractal = `${xview}|${yview}|h${this.tf}|${JSON.stringify(c.fractal?.signals || null)}`;
    }
    return keys;
  }

  // Firma del contenido dinámico (dibujos + selección + borrador + marcador).
  _dynKey() {
    const d = this.drawings;
    if (!d || this.layers.drawings === false) return "off";
    if (d.hidden) return "hidden";
    return `${d.selected || ""}|${JSON.stringify(d.draft || null)}|${d.snap ? d.snap.x + "," + d.snap.y : ""}|${JSON.stringify(d.items)}`;
  }

  // Caja (conservadora) que ocupa todo lo dinámico que DrawingLayer.render puede pintar.
  // Si algo no se puede acotar con seguridad, se amplía de más: nunca de menos.
  _dynBounds(plotW, plotH, W, H) {
    const d = this.drawings;
    if (!d || this.layers.drawings === false || d.hidden) return null;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    const add = (x, y, pad = 0) => {
      if (x == null || y == null || !Number.isFinite(x) || !Number.isFinite(y)) return;
      if (x - pad < x0) x0 = x - pad;
      if (x + pad > x1) x1 = x + pad;
      if (y - pad < y0) y0 = y - pad;
      if (y + pad > y1) y1 = y + pad;
    };
    const X = (t) => { try { return this.xForTimeAny(t); } catch { return null; } };
    const Y = (p) => this.yForPrice(p);
    for (const it of d.items) {
      const pts = [];
      for (const p of it.points || []) { const x = X(p.time), y = Y(p.price); if (x != null && y != null) pts.push({ x, y, price: p.price, time: p.time }); }
      if (!pts.length) continue;
      const selected = it.id === d.selected;
      const lw = (it.width || 1.5) + (selected ? 0.7 : 0);
      const pad = Math.max(7, lw + 5);
      if (it.type === "channel") {
        if (pts.length >= 3) {
          const g = channelGeom(pts[0], pts[1], pts[2], plotW, H);
          for (const sg of [g.base, g.par, g.mid]) { add(sg[0][0], sg[0][1], pad); add(sg[1][0], sg[1][1], pad); }
          for (const p of pts) add(p.x, p.y, 9);
        }
      } else if (it.type === "trend" || it.type === "ray") {
        const a = pts[0], b = pts[pts.length - 1];
        add(a.x, a.y, pad); add(b.x, b.y, pad);
        if (it.type === "ray" && b.x !== a.x) {
          // El rayo se prolonga hasta el borde derecho del plot (puede irse muy arriba/abajo).
          const m = (b.y - a.y) / (b.x - a.x);
          const yEnd = a.y + m * (plotW - a.x);
          add(plotW, Math.max(-pad, Math.min(H + pad, yEnd)), pad);
        }
      } else if (it.type === "horizontal") {
        add(0, pts[0].y, 12); add(plotW, pts[0].y, 12);
      } else if (it.type === "vertical") {
        add(pts[0].x, 0, 9); add(pts[0].x, H, 9);
      } else if (it.type === "rect" || it.type === "measure") {
        for (const p of pts) add(p.x, p.y, pad);
        if (it.type === "measure") {
          const L = Math.min(pts[0].x, pts[1].x), T = Math.min(pts[0].y, pts[1].y);
          add(L + 4 + 170, T + 26, 0); // etiqueta de medición (puede sobresalir de la caja)
        }
      } else if (it.type === "fib") {
        if (pts.length < 2) continue;
        const a = pts[0], b = pts[1];
        const left = Math.min(a.x, b.x), right = Math.max(a.x, b.x);
        const levels = (Array.isArray(it.levels) && it.levels.length ? it.levels : FIB_LEVELS).filter((l) => l.on !== false);
        add(left, a.y, pad); add(right, b.y, pad);
        for (const l of levels) {
          const y = a.y + (b.y - a.y) * l.v;
          add(left, y, pad); add(right, y, pad); add(left + 4 + 130, y - 12, 0); // línea + etiqueta del nivel
        }
      } else if (it.type === "text") {
        const txt = it.text || "Nota";
        let tw = 260;
        try { const c2 = this.ctx2d; c2.save(); c2.font = "600 10px Inter, system-ui, sans-serif"; tw = c2.measureText(txt).width + 14; c2.restore(); } catch {}
        add(pts[0].x + 4, pts[0].y - 22, pad); add(pts[0].x + 4 + tw, pts[0].y - 3, pad);
      } else if (it.type === "position") {
        const g = posGeom(this, it, plotW);
        if (!g) continue;
        add(g.en.x, g.top, 14); add(g.right, g.bot, 14); // caja, líneas y etiquetas
        add(g.en.x + 6 + 180, g.en.y - 10, 14); // etiqueta "Entrada … · lotes"
        // Etiquetas de SL/TP: alineadas a la derecha de la caja o, si la caja es
        // estrecha, a la izquierda de la entrada.
        if (g.right >= 175) add(g.en.x - 205, g.top, 14);
        else add(Math.max(g.right, g.en.x + 6) + 215, g.bot, 14);
        for (const tp of g.tps) add(g.en.x, tp.y, 9);
        add(g.en.x, g.sl.y, 9);
      }
      if (selected) for (const p of pts) add(p.x, p.y, 9);
    }
    // Borrador en curso.
    if (d.draft && d.draft.cur) {
      const dr = d.draft, a = dr.points[0], b = dr.cur;
      if (dr.type === "channel" && dr.points.length >= 2) {
        const g = channelGeom(dr.points[0], dr.points[1], b, plotW, H);
        for (const sg of [g.base, g.par, g.mid]) { add(sg[0][0], sg[0][1], 10); add(sg[1][0], sg[1][1], 10); }
        for (const p of dr.points) add(p.x, p.y, 10);
        add(b.x, b.y, 10);
      } else {
        if (a) add(a.x, a.y, 9);
        add(b.x, b.y, 9);
      }
    }
    // Marcador del imán.
    if (d.snap && (d.draft || d.drag)) add(d.snap.x, d.snap.y, 13);
    if (!Number.isFinite(x0) || !Number.isFinite(y0)) return null;
    return { x0, y0, x1, y1 };
  }

  _layerCache(name, dw, dh) {
    let lc = this._cache[name];
    if (!lc) {
      const cv = document.createElement("canvas");
      lc = this._cache[name] = { canvas: cv, ctx: cv.getContext("2d"), key: "" };
    }
    dw = Math.max(1, Math.round(dw)); dh = Math.max(1, Math.round(dh));
    if (lc.canvas.width !== dw || lc.canvas.height !== dh) { lc.canvas.width = dw; lc.canvas.height = dh; lc.key = ""; }
    return lc;
  }

  // Pinta el overlay: como máximo una vez por frame. Reutiliza las capas estáticas
  // que no cambiaron y, si solo cambió el dibujo activo, repinta solo su región.
  renderNow() {
    const ctx = this.ctx2d;
    if (!ctx) return null;
    const W = this.width, H = this.height;
    const dpr = window.devicePixelRatio || 1;
    // Estado base limpio: si un frame anterior dejó transform, alpha o guiones
    // raros, las coordenadas en px CSS (clip/clearRect) se descontrolan.
    try { ctx.setTransform(dpr, 0, 0, dpr, 0, 0); } catch {}
    ctx.globalAlpha = 1;
    ctx.setLineDash([]);
    const plotW = this.plotWidth, plotH = this.plotHeight;
    const st = this._stats;
    const keys = this._layerKeys(plotW, plotH);
    const dynKey = this._dynKey();
    const frameKey = `${keys.size}|${keys.xview}|${keys.yview}|${keys.sessions}|${keys.smc}|${keys.fractal}|${keys.box}|${keys.levels}|${dynKey}`;
    // Nada cambió desde el último frame: no se toca el canvas.
    if (this._painted && frameKey === this._lastKey) { st.skipped++; return st; }
    const prev = this._keys;
    const staticChanged = !this._painted || !prev || prev.size !== keys.size || prev.xview !== keys.xview ||
      prev.yview !== keys.yview || prev.sessions !== keys.sessions || prev.smc !== keys.smc ||
      prev.fractal !== keys.fractal || prev.box !== keys.box || prev.levels !== keys.levels;

    // 1) Capas estáticas → caché fuera de pantalla; solo se repintan si su clave cambió.
    const layers = [];
    const paint = (name, key, fn) => {
      if (key === "off") return;
      const lc = this._layerCache(name, W * dpr, H * dpr);
      const s = st.static[name];
      if (lc.key !== key) {
        const c2 = lc.ctx;
        c2.save();
        c2.setTransform(dpr, 0, 0, dpr, 0, 0);
        c2.clearRect(0, 0, W, H);
        try { fn(c2, plotW, plotH); } catch (e) { console.error(e); }
        c2.restore();
        lc.key = key;
        s.paints++;
      } else s.reuses++;
      layers.push(lc);
    };
    if (keys.sessions !== "off") paint("sessions", keys.sessions, (c2, w, h) => this._drawSessions(c2, w, h));
    if (keys.smc !== "off") paint("smc", keys.smc, (c2, w, h) => this._drawSmc(c2, this.context.smc, w, h));
    if (keys.fractal !== "off") paint("fractal", keys.fractal, (c2, w, h) => this._drawFractal(c2, w, h));
    if (keys.box !== "off") paint("box", keys.box, (c2, w, h) => this._drawBox(c2, this.context.box, w, h));
    if (keys.levels !== "off") paint("levels", keys.levels, (c2, w, h) => this._drawLevels(c2, this.context.levels, w, h));

    // 2) Contenido dinámico (dibujos, borrador, marcador del imán).
    const drawActive = !!this.drawings && this.layers.drawings !== false && !this.drawings.hidden;
    const clipBox = (b) => {
      if (!b) return null;
      const xa = Math.max(0, b.x0), ya = Math.max(0, b.y0), xb = Math.min(W, b.x1), yb = Math.min(H, b.y1);
      return xb > xa && yb > ya ? { x0: xa, y0: ya, x1: xb, y1: yb } : null;
    };
    const newBox = clipBox(drawActive ? this._dynBounds(plotW, plotH, W, H) : null);
    const oldBox = this._dynBox;

    let mode = "full", area = { x: 0, y: 0, w: W, h: H };
    if (!staticChanged) {
      // Solo cambió lo dinámico: región = unión de la caja anterior y la nueva.
      if (!oldBox && !newBox) {
        this._keys = keys; this._lastKey = frameKey; st.skipped++;
        return st;
      }
      const ux0 = Math.min(oldBox ? oldBox.x0 : Infinity, newBox ? newBox.x0 : Infinity);
      const uy0 = Math.min(oldBox ? oldBox.y0 : Infinity, newBox ? newBox.y0 : Infinity);
      const ux1 = Math.max(oldBox ? oldBox.x1 : -Infinity, newBox ? newBox.x1 : -Infinity);
      const uy1 = Math.max(oldBox ? oldBox.y1 : -Infinity, newBox ? newBox.y1 : -Infinity);
      // Alineado a píxeles de dispositivo (+2 px de margen para antialias).
      const x = Math.max(0, Math.floor((ux0 - 2) * dpr) / dpr), y = Math.max(0, Math.floor((uy0 - 2) * dpr) / dpr);
      const x2 = Math.min(W, Math.ceil((ux1 + 2) * dpr) / dpr), y2 = Math.min(H, Math.ceil((uy1 + 2) * dpr) / dpr);
      const w = x2 - x, h = y2 - y;
      if (w > 0 && h > 0 && w * h < W * H * 0.85) { mode = "partial"; area = { x, y, w, h }; }
    }

    const blit = (lc, a) => {
      // La caché está en píxeles de dispositivo: se copia 1:1 a su misma posición.
      const sx = Math.round(a.x * dpr), sy = Math.round(a.y * dpr);
      const sw = Math.round(a.w * dpr), sh = Math.round(a.h * dpr);
      if (sw <= 0 || sh <= 0) return;
      ctx.drawImage(lc.canvas, sx, sy, sw, sh, sx / dpr, sy / dpr, sw / dpr, sh / dpr);
    };

    ctx.save();
    try {
      if (mode === "partial") {
        ctx.beginPath();
        ctx.rect(area.x, area.y, area.w, area.h);
        ctx.clip();
        ctx.clearRect(area.x, area.y, area.w, area.h);
      } else {
        ctx.clearRect(0, 0, W, H);
      }
      for (const lc of layers) blit(lc, area);
      if (drawActive) this.drawings.render(ctx, plotW, plotH);
    } finally {
      // Pase lo que pase dentro del render, el clip/estado de este frame se cierra.
      ctx.restore();
    }

    this._dynBox = newBox;
    this._keys = keys;
    this._lastKey = frameKey;
    this._painted = true;
    st.frames++;
    if (mode === "partial") st.partial++; else st.full++;
    this._lastFrame = { mode, area, layers: layers.length };
    return st;
  }

  _drawSessions(ctx, plotW, plotH) {
    // En velas diarias cada barra ya es un día completo: no se pintan franjas
    // intradía (se vería como un bloque de color sin sentido).
    if (this.tf === "1d") return;
    const cfg = this.vsessionsCfg || DEFAULT_VSESSIONS;
    let vis = null;
    try { vis = this.chart.timeScale().getVisibleRange(); } catch {}
    const nowMs = Date.now();
    const nowSec = Math.floor(nowMs / 1000);
    // Vista muy comprimida (p. ej. 6M en 15m): ninguna franja llegaría a 0.6 px.
    if (vis && vis.to > vis.from) {
      const pxPerSec = plotW / (vis.to - vis.from);
      if (maxSessionSeconds(cfg) * pxPerSec < 0.6) return;
    }
    // Al ampliar 3M/6M/YTD o en replay se generan las franjas que cubren la vista.
    let daysBack = 31;
    if (vis?.from != null) {
      daysBack = Math.max(31, Math.min(12000, Math.ceil(Math.max(0, nowSec - vis.from) / 86400) + 3));
    }
    const bands = buildVisualBands(cfg, nowMs, { daysBack, daysAhead: 1 });
    if (!bands.length) return;
    const lastT = this.candles.length ? this.candles[this.candles.length - 1].time : null;
    const lastX = lastT != null ? this.xForTime(lastT) : null;
    const stepSec = tfSeconds(this.tf);
    // timeToCoordinate solo acierta en timestamps de velas existentes. Si el
    // inicio/fin de sesión cae entre dos velas (p. ej. 09:30 en 1h) se interpola;
    // si cae en un hueco de mercado (finde) o fuera de la vista, se descarta o
    // se pega al borde del plot.
    const toX = (t) => {
      const x = this.xForTime(t);
      if (x != null) return x;
      if (vis) {
        if (t <= vis.from) return 0;
        if (t >= vis.to) return plotW;
      }
      const c = this.candles;
      if (!c || c.length < 2 || !(stepSec > 0) || t < c[0].time || t > c[c.length - 1].time) return null;
      let lo = 0, hi = c.length - 1;
      while (lo + 1 < hi) {
        const mid = (lo + hi) >> 1;
        if (c[mid].time <= t) lo = mid; else hi = mid;
      }
      const a = c[lo], b = c[lo + 1];
      if (!b || b.time <= a.time || b.time - a.time > stepSec * 1.5) return null;
      const xa = this.xForTime(a.time), xb = this.xForTime(b.time);
      if (xa == null || xb == null) return null;
      return xa + (xb - xa) * ((t - a.time) / (b.time - a.time));
    };
    const labelCand = [];
    const gradCache = new Map();
    ctx.save();
    for (const b of bands) {
      if (lastT != null && b.start > lastT) continue; // sin velas futuras
      const x1 = toX(b.start);
      if (x1 == null) continue;
      // Franja en curso o que llega más allá de la última vela: se recorta a la última vela.
      let x2;
      if (lastT != null && b.end > lastT && b.start <= lastT) x2 = lastX != null ? lastX + 1 : null;
      else x2 = toX(b.end);
      if (x2 == null) continue;
      const a = Math.max(0, Math.min(x1, x2));
      const z = Math.min(plotW, Math.max(x1, x2));
      const w = z - a;
      if (z <= 0 || a >= plotW || w < 0.6) continue;
      // En rangos muy comprimidos (p. ej. 1M en 5m) las franjas se suavizan
      // para que el gráfico no parezca un código de barras; en 1D/5D van a color completo.
      const k = Math.max(0.34, Math.min(1, w / 26));
      // Solo la franja que cubre "ahora" va en color; el resto queda en grises
      // con un toque del color de su sesión (identidad sin ruido visual).
      const live = nowSec >= b.start && nowSec < b.end;
      const rgb = live ? b.rgb : b.rgb.map((v) => Math.round(v + (136 - v) * 0.72));
      const [r, g, bl] = rgb;
      // Sin bordes: relleno en degradado suave, más marcado arriba y limpio abajo.
      const stops = b.overlap ? (live ? [0.24, 0.15, 0.07] : [0.15, 0.1, 0.045]) : live ? [0.16, 0.09, 0.035] : [0.1, 0.06, 0.022];
      const gk = `${r},${g},${bl},${stops[0]}`;
      let grad = gradCache.get(gk);
      if (!grad) {
        grad = ctx.createLinearGradient(0, 0, 0, plotH);
        grad.addColorStop(0, `rgba(${r},${g},${bl},${stops[0]})`);
        grad.addColorStop(0.55, `rgba(${r},${g},${bl},${stops[1]})`);
        grad.addColorStop(1, `rgba(${r},${g},${bl},${stops[2]})`);
        gradCache.set(gk, grad);
      }
      ctx.globalAlpha = k;
      ctx.fillStyle = grad;
      ctx.fillRect(a, 0, w, plotH);
      ctx.globalAlpha = 1;
      if (w >= 18) labelCand.push({ a, z, w, b });
    }
    // Etiquetas abajo (nombre + horario NY), sin bordes y en filas para que las
    // franjas estrechas (solapes de 1 h) no se pisen entre sí.
    const rows = [];
    const placed = [];
    for (const c of labelCand) {
      c.live = nowSec >= c.b.start && nowSec < c.b.end;
      // Nombre abreviado (NY, LDN, ASIA…) y horario solo si la franja es ancha.
      c.label = shortBandLabel(c.b);
      c.showHours = c.w >= 64;
      ctx.font = "800 9.5px Inter, system-ui, sans-serif";
      const nameW = ctx.measureText(c.label).width;
      let hoursW = 0;
      if (c.showHours) {
        ctx.font = "650 8.5px Inter, system-ui, sans-serif";
        hoursW = ctx.measureText(c.b.hours).width;
      }
      const bw = Math.round(Math.max(nameW, hoursW)) + 12 + (c.live ? 9 : 0);
      const bh = c.showHours ? 27 : 17;
      const center = (c.a + c.z) / 2;
      const lx = Math.round(Math.max(4, Math.min(plotW - bw - 4, center - bw / 2)));
      let row = -1;
      for (let r = 0; r < LABEL_ROWS_MAX; r++) {
        const boxes = rows[r] || (rows[r] = []);
        if (!boxes.some((o) => lx < o.x + o.w + LABEL_GAP && lx + bw + LABEL_GAP > o.x)) {
          boxes.push({ x: lx, w: bw });
          row = r;
          break;
        }
      }
      if (row < 0) continue;
      placed.push({ x: lx, y: Math.max(6, plotH - 24 - bh - row * 32), bw, bh, b: c.b, c });
    }
    for (const p of placed) {
      ctx.save();
      ctx.shadowColor = "rgba(28,18,44,.12)";
      ctx.shadowBlur = 10;
      ctx.shadowOffsetY = 2;
      ctx.fillStyle = "rgba(255,255,255,.94)";
      rounded(ctx, p.x, p.y, p.bw, p.bh, 7);
      ctx.fill();
      ctx.restore();
      const tx = p.x + 6 + (p.c.live ? 9 : 0);
      if (p.c.live) {
        // Bombillita de la etiqueta en vivo: mismo verde que el chip del header.
        ctx.fillStyle = "#17b978";
        ctx.beginPath();
        ctx.arc(p.x + 10.5, p.y + 8.5, 2.6, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.font = "800 9.5px Inter, system-ui, sans-serif";
      ctx.fillStyle = p.c.live ? (p.b.textColor || "#3b3350") : "#8b8597";
      ctx.fillText(p.c.label, tx, p.c.showHours ? p.y + 11.5 : p.y + p.bh / 2 + 3.3);
      if (p.c.showHours) {
        ctx.font = "650 8.5px Inter, system-ui, sans-serif";
        ctx.fillStyle = p.c.live ? "rgba(84,76,100,.84)" : "rgba(139,133,151,.72)";
        ctx.fillText(p.b.hours, tx, p.y + 21.5);
      }
    }
    ctx.restore();
  }

  _drawSmc(ctx, smc, plotW, plotH) {
    if (!smc) return;
    // Cada interruptor manda sobre lo suyo: SMC (OB, BOS/CHoCH, liquidez y swings)
    // y FVG son independientes; activar FVG con SMC apagado ya pinta los huecos.
    const showSmc = this.layers.smc !== false;
    const showFvg = this.layers.fvgs !== false;
    if (!showSmc && !showFvg) return;
    ctx.save();
    const zones = [];
    if (showFvg) for (const z of smc.fvgs || []) zones.push({ ...z, kind: "FVG" });
    if (showSmc) for (const z of smc.orderBlocks || []) zones.push({ ...z, kind: "OB" });
    for (const z of zones) {
      if (z.top == null || z.bottom == null) continue;
      const x1 = this.xForTime(z.time);
      if (x1 == null || x1 >= plotW) continue;
      const a = Math.max(0, x1);
      const b = plotW; // zona desde la vela que la genera hasta el borde derecho
      if (b <= a) continue;
      const y1 = this.yForPrice(z.top);
      const y2 = this.yForPrice(z.bottom);
      if (y1 == null || y2 == null) continue;
      const top = Math.min(y1, y2);
      const h = Math.max(2, Math.abs(y2 - y1));
      if (top + h < 0 || top > plotH) continue;
      const bull = z.dir === "bull";
      const fvg = z.kind === "FVG";
      ctx.fillStyle = bull
        ? (fvg ? "rgba(12,155,98,.15)" : "rgba(12,155,98,.17)")
        : (fvg ? "rgba(229,72,77,.14)" : "rgba(229,72,77,.16)");
      ctx.fillRect(a, Math.max(0, top), Math.max(1, b - a), Math.min(plotH, h));
      ctx.strokeStyle = bull
        ? (fvg ? "rgba(12,155,98,.44)" : "rgba(12,155,98,.66)")
        : (fvg ? "rgba(229,72,77,.42)" : "rgba(229,72,77,.64)");
      ctx.lineWidth = fvg ? 1 : 1.2;
      ctx.setLineDash(fvg ? [4, 3] : []);
      ctx.strokeRect(a + 0.5, Math.max(0, top) + 0.5, Math.max(1, b - a) - 1, Math.max(1, Math.min(plotH, h)) - 1);
      ctx.setLineDash([]);
      if (b - a > 34 && top > 0 && top < plotH - 12) {
        ctx.font = "800 8px Inter, system-ui, sans-serif";
        ctx.fillStyle = bull ? "rgba(4,90,60,.92)" : "rgba(150,30,35,.92)";
        ctx.fillText(`${fvg ? "FVG" : z.kind}${bull ? "+" : "-"}`, a + 4, Math.max(12, top + 12));
      }
    }
    if (!showSmc) { ctx.restore(); return; }
    // Eventos de estructura (BOS/CHoCH): el nivel roto se prolonga como referencia.
    for (const e of (smc.events || []).slice(-8)) {
      if (e.level == null) continue;
      const x = this.xForTime(e.time);
      if (x == null || x < 0 || x >= plotW - 8) continue;
      const y = this.yForPrice(e.level);
      if (y == null || y < 6 || y > plotH - 6) continue;
      const up = e.dir === "up";
      ctx.strokeStyle = up ? "rgba(12,155,98,.5)" : "rgba(229,72,77,.5)";
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(plotW, y); ctx.stroke();
      ctx.setLineDash([]);
      ctx.font = "800 7.5px Inter, system-ui, sans-serif";
      ctx.fillStyle = up ? "rgba(4,110,72,.9)" : "rgba(160,34,40,.9)";
      ctx.fillText(`${e.type} ${up ? "\u2191" : "\u2193"}`, Math.min(x + 3, plotW - 44), Math.max(9, y - 3));
    }
    // Liquidez EQH/EQL (niveles con toques repetidos).
    for (const l of (smc.liquidity || []).slice(0, 6)) {
      if (l.price == null) continue;
      const x = this.xForTime(l.time);
      if (x == null || x < 0 || x >= plotW - 8) continue;
      const y = this.yForPrice(l.price);
      if (y == null || y < 6 || y > plotH - 6) continue;
      ctx.strokeStyle = "rgba(240,167,42,.62)";
      ctx.lineWidth = 1;
      ctx.setLineDash([2, 3]);
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(plotW, y); ctx.stroke();
      ctx.setLineDash([]);
      ctx.font = "800 7.5px Inter, system-ui, sans-serif";
      ctx.fillStyle = "rgba(150,96,8,.92)";
      ctx.fillText(`${l.type}${l.touches ? " \u00d7" + l.touches : ""}`, Math.min(x + 3, plotW - 48), Math.max(9, y - 3));
    }
    // Swings confirmados (SH/SL, HH/LH/HL/LL): puntos con etiqueta de estructura.
    let prevHigh = null, prevLow = null;
    for (const s of smc.swings || []) {
      if (s.price == null) continue;
      const x = this.xForTime(s.time);
      const y = this.yForPrice(s.price);
      if (x == null || y == null || x < 0 || x > plotW || y < 4 || y > plotH - 4) continue;
      const high = s.type === "high";
      let tag;
      if (high) { tag = prevHigh == null ? "SH" : (s.price > prevHigh ? "HH" : "LH"); prevHigh = s.price; }
      else { tag = prevLow == null ? "SL" : (s.price > prevLow ? "HL" : "LL"); prevLow = s.price; }
      ctx.fillStyle = high ? "#e5484d" : "#0c9b62";
      ctx.beginPath(); ctx.arc(x, y, 2.6, 0, Math.PI * 2); ctx.fill();
      ctx.font = "800 7.5px Inter, system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(tag, Math.max(12, Math.min(plotW - 12, x)), Math.max(9, Math.min(plotH - 3, high ? y - 6 : y + 12)));
    }
    ctx.textAlign = "start";
    ctx.restore();
  }

  _drawFractal(ctx, plotW, plotH) {
    const sigs = this.context?.fractal?.signals || [];
    const cs = this.candles;
    if (!sigs.length || !cs.length) return;
    const step = tfSeconds(this.tf);
    // Vela más cercana al instante de la señal: el patrón se calcula en 5m y en
    // otras temporalidades se ancla a la vela que contiene ese momento.
    const nearest = (t) => {
      let lo = 0, hi = cs.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (cs[mid].time < t) lo = mid + 1; else hi = mid;
      }
      let best = cs[lo];
      if (lo > 0 && Math.abs(cs[lo - 1].time - t) <= Math.abs(best.time - t)) best = cs[lo - 1];
      return best;
    };
    ctx.save();
    for (const s of sigs) {
      if (s.time == null) continue;
      const t = +s.time;
      const c = nearest(t);
      if (!c || Math.abs(c.time - t) > step * 1.5) continue;
      const x = this.xForTime(c.time);
      if (x == null || x < -6 || x > plotW + 6) continue;
      const long = s.dir === "long";
      const y = this.yForPrice(long ? c.low : c.high);
      if (y == null || y < 2 || y > plotH - 2) continue;
      const color = long ? "#0891b2" : "#d6318f";
      const dy = long ? 11 : -11;
      ctx.strokeStyle = color;
      ctx.globalAlpha = 0.85;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x, y + dy); ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.fillStyle = color;
      ctx.beginPath(); ctx.arc(x, y + dy, 3, 0, Math.PI * 2); ctx.fill();
      ctx.font = "800 7.5px Inter, system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("F", x, Math.max(8, Math.min(plotH - 2, y + dy + (long ? 11 : -6))));
    }
    ctx.textAlign = "start";
    ctx.restore();
  }

  _drawBox(ctx, box, plotW, plotH) {
    const b = box?.today || box?.latest;
    if (!b) return;
    // Inicio/fin pueden no caer en una vela exacta (p. ej. en 1h): se interpolan.
    const x1 = this.xForTimeAny(b.start);
    const x2 = this.xForTimeAny(b.end);
    if (x1 == null || x2 == null) return;
    const a = Math.max(0, Math.min(x1, x2));
    const z = Math.min(plotW, Math.max(x1, x2));
    const y1 = this.yForPrice(b.high);
    const y2 = this.yForPrice(b.low);
    if (y1 == null || y2 == null) return;
    const top = Math.min(y1, y2);
    const h = Math.max(2, Math.abs(y2 - y1));
    ctx.save();
    const w = z - a;
    if (w >= 2) {
      ctx.fillStyle = CAJA_FILL;
      ctx.fillRect(a, top, w, h);
      ctx.strokeStyle = "rgba(214,158,25,.72)";
      ctx.lineWidth = 1;
      ctx.setLineDash([2, 2]);
      ctx.strokeRect(a + 0.5, top + 0.5, Math.max(1, w - 1), Math.max(1, h - 1));
      ctx.setLineDash([]);
    }
    // Proyección del máximo/mínimo de la caja hasta el borde derecho: en rangos
    // largos la caja de 15 min mide pocos píxeles y así sigue siendo legible.
    if (a < plotW - 2) {
      ctx.strokeStyle = "rgba(214,158,25,.5)";
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(a, Math.max(0, Math.min(plotH, top))); ctx.lineTo(plotW, Math.max(0, Math.min(plotH, top)));
      ctx.moveTo(a, Math.max(0, Math.min(plotH, top + h))); ctx.lineTo(plotW, Math.max(0, Math.min(plotH, top + h)));
      ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.font = "700 8px Inter, system-ui, sans-serif";
    ctx.fillStyle = "rgba(166,114,10,.9)";
    ctx.fillText("CAJA NY", Math.max(3, Math.min(plotW - 52, a + 3)), Math.max(10, top - 4));
    ctx.restore();
  }

  _drawLevels(ctx, levels, plotW, plotH) {
    const list = (levels?.levels || []).filter((x) => ["pdh", "pdl", "box", "day", "week", "session", "week-open", "open"].includes(x.source));
    const chosen = [];
    for (const l of list) {
      if (chosen.length >= 5) break;
      const y = this.yForPrice(l.price);
      if (y == null || y < 4 || y > plotH - 4) continue;
      if (chosen.some((c) => Math.abs(c.y - y) < 12)) continue;
      chosen.push({ ...l, y });
    }
    ctx.save();
    for (const l of chosen) {
      const isHigh = ["pdh", "box", "day", "week", "session"].includes(l.source) && (l.side === "arriba" || l.kind === "high" || l.kind === "pdh");
      ctx.strokeStyle = isHigh ? "rgba(229,72,77,.23)" : "rgba(12,155,98,.22)";
      ctx.setLineDash([2, 4]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, l.y);
      ctx.lineTo(plotW, l.y);
      ctx.stroke();
      ctx.setLineDash([]);
      const txt = `${l.label.replace(/ · .*/, "")} ${fmtPrice(l.price)}`;
      ctx.font = "600 7.5px Inter, system-ui, sans-serif";
      const w = ctx.measureText(txt).width + 8;
      ctx.fillStyle = "rgba(255,255,255,.82)";
      rounded(ctx, 4, l.y - 7, w, 13, 3);
      ctx.fill();
      ctx.fillStyle = isHigh ? "rgba(165,42,47,.62)" : "rgba(8,112,71,.62)";
      ctx.fillText(txt, 8, l.y + 2.5);
    }
    ctx.restore();
  }

}

/* ------------------------------------------------------------------ dibujos */
export class DrawingLayer {
  constructor(view, { onChange, onFinish } = {}) {
    this.view = view;
    this.canvas = view.overlay;
    this.onChange = onChange;
    this.onFinish = onFinish;
    this.items = [];
    this.hidden = false;
    this.tool = "pointer";
    this.draft = null;
    this.drag = null;
    this.selected = null;
    this.undoStack = [];
    this.redoStack = [];
    // Imán: engancha el punto al OHLC más cercano de la vela si cae a ≤ magnetPx
    // píxeles en pantalla. Se activa con la tecla M o el botón de la barra.
    this.magnetOn = false;
    this.magnetPx = 15;
    this.snap = null; // último punto enganchado (para el marcador visual)
    this.colors = { trend: "#7a1fe0", horizontal: "#7a1fe0", ray: "#7a1fe0", vertical: "#7a1fe0", channel: "#7a1fe0", rect: "#7a1fe0", fib: "#7a1fe0", measure: "#0891b2", text: "#7a1fe0", position: "#0c9b62" };
    this._bind();
  }

  _bind() {
    // El overlay (donde caen los clics con herramienta activa) NO es hijo del
    // contenedor del chart, y con el puntero tiene pointer-events:none para no
    // bloquear el paneo. Por eso escuchamos pointerdown en DOCUMENT en fase de
    // captura: corre antes que lightweight-charts y un clic sobre una figura se
    // la queda (stopPropagation) en lugar de convertirse en paneo. Los clics de
    // botones, modales y paneles se ignoran (solo nos interesan chart/overlay).
    this._onDocDown = (e) => {
      if (e.target !== this.canvas && !this.view.el.contains(e.target)) return;
      this._down(e);
    };
    document.addEventListener("pointerdown", this._onDocDown, true);
    window.addEventListener("pointermove", (e) => this._move(e));
    window.addEventListener("pointerup", (e) => this._up(e));
    this.canvas.addEventListener("pointerleave", () => { if (this.draft) { this.draft.cur = null; this.snap = null; this.view.draw(); } });
    window.addEventListener("keydown", (e) => {
      const el = document.activeElement;
      if (el && (/INPUT|TEXTAREA|SELECT/.test(el.tagName) || el.isContentEditable)) return;
      if (e.key === "Escape") {
        // Esc cancela el borrador o, si se está arrastrando, devuelve la figura a su sitio.
        if (this.drag) {
          const it = this.items.find((i) => i.id === this.drag.id);
          if (it) { it.points = this.drag.orig; this.emit(); }
          this.drag = null;
          this.view.el.style.cursor = "";
        }
        this.draft = null;
        this.snap = null;
        if (this.selected) this.select(null); else this.view.draw();
      }
      if ((e.key === "Delete" || e.key === "Backspace") && this.selected) { this.removeSelected(); e.preventDefault(); }
    });
  }

  setTool(tool) { this.tool = tool; this.draft = null; this.drag = null; this.snap = null; this.view.el.style.cursor = ""; this.view.draw(); }
  setMagnet(on, px) {
    this.magnetOn = !!on;
    if (px != null && Number.isFinite(+px)) this.magnetPx = Math.max(3, Math.min(60, +px));
    if (!this.magnetOn) this.snap = null;
    this.view.draw();
  }
  setMagnetPx(px) {
    const v = Math.max(3, Math.min(60, Math.round(+px || 15)));
    this.magnetPx = v;
    return v;
  }
  // Si el imán está activo, atrae el punto (x, y) al OHLC más cercano de la vela
  // bajo el cursor (o de sus vecinas) siempre que la distancia vertical en
  // pantalla sea ≤ magnetPx. Devuelve el punto enganchado o el original.
  _snap(p) {
    this.snap = null;
    if (!this.magnetOn || !p) return p;
    const cs = this.view.candles;
    if (!cs || !cs.length) return p;
    const px = Math.max(0, +this.magnetPx || 0);
    if (!(px > 0)) return p;
    // Vela bajo el cursor: última con time ≤ p.time.
    let lo = 0, hi = cs.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (cs[mid].time <= p.time) lo = mid; else hi = mid - 1;
    }
    // Alcance horizontal: vecinas inmediatas (≈ un ancho de vela a cada lado).
    let spacing = 0;
    const x0 = this.view.xForTime(cs[lo].time);
    if (x0 != null) {
      for (const j of [lo - 1, lo + 1]) {
        if (!cs[j]) continue;
        const xj = this.view.xForTime(cs[j].time);
        if (xj != null) spacing = Math.max(spacing, Math.abs(xj - x0));
      }
    }
    const maxDx = Math.max(14, spacing * 0.75);
    let best = null;
    for (let i = Math.max(0, lo - 1); i <= Math.min(cs.length - 1, lo + 1); i++) {
      const c = cs[i];
      const qx = this.view.xForTime(c.time);
      if (qx == null) continue;
      const dx = Math.abs(p.x - qx);
      if (dx > maxDx) continue;
      for (const k of ["open", "high", "low", "close"]) {
        const val = +c[k];
        if (!Number.isFinite(val)) continue;
        const qy = this.view.yForPrice(val);
        if (qy == null) continue;
        const dy = Math.abs(p.y - qy);
        if (dy > px) continue;
        const score = dy + dx * 0.35;
        if (!best || score < best.score) best = { score, x: qx, y: qy, time: c.time, price: val };
      }
    }
    if (!best) return p;
    this.snap = { x: best.x, y: best.y };
    return { ...p, x: best.x, y: best.y, time: best.time, price: best.price, snapped: true };
  }
  setItems(items) {
    this.items = Array.isArray(items) ? items : [];
    this.selected = null;
    this.undoStack = [];
    this.redoStack = [];
    this.view.onSelectDrawing?.(null);
    this.view.draw();
  }
  snapshot() {
    this.undoStack.push(JSON.stringify(this.items));
    if (this.undoStack.length > 60) this.undoStack.shift();
    this.redoStack = [];
  }
  undo() {
    if (!this.undoStack.length) return false;
    this.redoStack.push(JSON.stringify(this.items));
    this.items = JSON.parse(this.undoStack.pop());
    this.selected = null; this.emit(); this.view.onSelectDrawing?.(null); this.view.draw(); return true;
  }
  redo() {
    if (!this.redoStack.length) return false;
    this.undoStack.push(JSON.stringify(this.items));
    this.items = JSON.parse(this.redoStack.pop());
    this.selected = null; this.emit(); this.view.onSelectDrawing?.(null); this.view.draw(); return true;
  }
  emit() {
    // Si la figura seleccionada dejó de existir, se suelta la selección
    // (oculta los puntos de agarre y la barra de propiedades), pero SIEMPRE
    // se notifica el cambio para persistir también borrados/limpiezas.
    if (this.selected && !this.items.some((i) => i.id === this.selected)) this.select(null);
    this.onChange?.(this.items);
  }

  _pt(e) {
    const r = this.canvas.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    if (x < 0 || y < 0 || x > this.view.plotWidth || y > this.view.plotHeight) return null;
    const t = this.view.timeAt(x);
    const p = this.view.priceAt(y);
    if (p == null) return null;
    let time = t;
    if (!time && this.view.candles.length) time = this.view.candles[this.view.candles.length - 1].time;
    return { x, y, time, price: p };
  }

  _down(e) {
    if (e.button != null && e.button !== 0) return;
    this.snap = null;
    if (this.tool === "pointer") {
      // Con el puntero: clic sobre una figura la selecciona y empieza a arrastrarla
      // (punto de agarre si toca un extremo, figura completa si toca el cuerpo).
      if (this.hidden) return;
      const p0 = this._pt(e);
      if (!p0) return;
      const id = this.hitTest(p0.x, p0.y);
      if (!id) { this.select(null); return; } // clic en vacío: deselecciona y el chart panea normal
      e.stopPropagation(); // el drag es nuestro, no un paneo del gráfico
      e.preventDefault();
      this.select(id);
      const it = this.items.find((i) => i.id === id);
      if (!it) return;
      let mode = "move", idx = -1;
      if (it.type === "position") {
        // Posición: los agarres de entrada/SL/TP están todos en la vertical de la entrada.
        const g = posGeom(this.view, it, this.view.plotWidth);
        if (g) {
          const hs = [{ x: g.en.x, y: g.en.y }, { x: g.en.x, y: g.sl.y }, ...g.tps.map((t) => ({ x: g.en.x, y: t.y }))];
          let best = 9;
          hs.forEach((q, i) => {
            const dist = Math.hypot(p0.x - q.x, p0.y - q.y);
            if (dist < best) { best = dist; mode = "point"; idx = i; }
          });
        }
      } else {
        it.points.forEach((q, i) => {
          const qx = this.view.xForTime(q.time), qy = this.view.yForPrice(q.price);
          if (qx != null && qy != null && Math.hypot(p0.x - qx, p0.y - qy) < 9) { mode = "point"; idx = i; }
        });
      }
      this.drag = {
        id, mode, idx, start: p0,
        orig: it.points.map((q) => ({ ...q })),
        moved: false,
        snapLen: this.undoStack.length
      };
      this.snapshot();
      this.view.el.style.cursor = "grabbing";
      return;
    }
    const p = this._pt(e);
    if (!p) return;
    if (this.tool === "zoom") {
      const ts = this.view.chart.timeScale();
      const r = ts.getVisibleLogicalRange();
      if (r) {
        const mid = (r.from + r.to) / 2;
        const span = (r.to - r.from) * 0.38;
        ts.setVisibleLogicalRange({ from: mid - span, to: mid + span });
      }
      return;
    }
    // Imán: el clic se engancha al OHLC cercano (crear cualquier figura).
    const sp = this._snap(p);
    if (!this.draft) {
      this.draft = { type: this.tool, points: [sp], cur: sp, color: this.colors[this.tool] || "#7a1fe0" };
      if (["horizontal", "vertical", "text", "measure"].includes(this.tool)) {
        if (this.tool === "text") {
          const txt = prompt("Texto de la nota:", "Revisar esta zona");
          if (txt == null) { this.draft = null; this.snap = null; this.view.draw(); return; }
          this._finish({ text: txt });
          return;
        }
        if (this.tool === "horizontal" || this.tool === "vertical") { this._finish(); return; }
      }
    } else {
      this.draft.points.push(sp);
      this.draft.cur = sp;
      const need = this.tool === "position" || this.tool === "channel" ? 3 : 2;
      if (this.draft.points.length >= need) this._finish();
    }
    this.view.draw();
  }

  _move(e) {
    if (this.drag) { this._dragTo(e); return; }
    if (this.draft) {
      const raw = this._pt(e);
      if (!raw) {
        if (this.snap) { this.snap = null; this.view.draw(); }
        return;
      }
      const p = this._snap(raw);
      const prev = this.draft.cur;
      // Mismo punto que el frame anterior (p. ej. el imán sujeto al mismo OHLC):
      // el mouse se movió pero nada cambió → no se repinta.
      if (prev && prev.x === p.x && prev.y === p.y && prev.time === p.time && prev.price === p.price && !!prev.snapped === !!p.snapped) return;
      this.draft.cur = p;
      this.view.draw();
      return;
    }
    // Cursor de "se puede mover" al pasar sobre una figura con el puntero.
    if (this.tool === "pointer" && !this.hidden) {
      const p = this._pt(e);
      const over = p ? this.hitTest(p.x, p.y) : null;
      this.view.el.style.cursor = over ? "grab" : "";
    }
  }

  // Tiempo de vela real más cercano a `t` (clampeado a la serie). Evita guardar
  // en una figura tiempos que no existen en las velas: xForTime() devolvería
  // null y la figura desaparecería del gráfico aunque sus datos sigan ahí.
  _barTime(t) {
    const cs = this.view.candles;
    if (!cs || !cs.length || t == null || !Number.isFinite(+t)) return t;
    const first = cs[0].time, last = cs[cs.length - 1].time;
    if (t <= first) return first;
    if (t >= last) return last;
    let lo = 0, hi = cs.length - 1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const mt = cs[mid].time;
      if (mt === t) return mt;
      if (mt < t) lo = mid + 1; else hi = mid - 1;
    }
    const a = cs[Math.max(0, hi)], b = cs[Math.min(cs.length - 1, lo)];
    return (t - a.time) <= (b.time - t) ? a.time : b.time;
  }

  _dragTo(e) {
    const raw = this._pt(e);
    if (!raw) return;
    // Imán al arrastrar: extremo agarrado o figura completa (el punto de agarre
    // se engancha al OHLC y el resto se desplaza con el mismo delta).
    const p = this._snap(raw);
    const it = this.items.find((i) => i.id === this.drag.id);
    if (!it) { this.drag = null; this.snap = null; return; }
    const nd = Number.isFinite(+this.view.digits) ? +this.view.digits : 2;
    if (this.drag.mode === "point") {
      let next = { time: this._barTime(p.time), price: +p.price.toFixed(nd) };
      // Posición: SL y TP son niveles horizontales anclados a la entrada; al
      // arrastrarlos solo cambia su precio (nunca su tiempo).
      if (it.type === "position" && this.drag.idx >= 1) next = { time: it.points[0].time, price: next.price };
      const cur = it.points[this.drag.idx];
      // Sin cambio real (p. ej. imán sujeto al mismo OHLC): ni emitir ni repintar.
      if (cur && cur.time === next.time && cur.price === next.price) return;
      it.points[this.drag.idx] = next;
    } else {
      const cs = this.view.candles;
      let dt = p.time - this.drag.start.time;
      const dp = p.price - this.drag.start.price;
      if (cs && cs.length) {
        // El desplazamiento no puede sacar la figura del rango de velas: se
        // recorta dt (conservando la forma) en vez de mandarla al futuro.
        const tMin = cs[0].time, tMax = cs[cs.length - 1].time;
        const lo = Math.min(...this.drag.orig.map((q) => q.time));
        const hi = Math.max(...this.drag.orig.map((q) => q.time));
        dt = Math.max(tMin - lo, Math.min(tMax - hi, dt));
      }
      const next = this.drag.orig.map((q) => ({ time: this._barTime(q.time + dt), price: +(q.price + dp).toFixed(nd) }));
      if (next.length === it.points.length && next.every((q, i) => q.time === it.points[i].time && q.price === it.points[i].price)) return;
      it.points = next;
    }
    this.drag.moved = true;
    this.emit();
    this.view.draw();
  }

  _up() {
    if (!this.drag) return;
    const moved = this.drag.moved;
    // Clic sin arrastre: no ensuciamos el historial de undo.
    if (!moved) this.undoStack.length = Math.min(this.undoStack.length, this.drag.snapLen);
    this.drag = null;
    this.snap = null;
    this.view.el.style.cursor = "";
    // Al soltar después de ajustar desaparecen los puntos de agarre (se deselecciona).
    if (moved) this.select(null); else this.view.draw();
  }

  _finish(extra = {}) {
    if (!this.draft) return;
    const pts = this.draft.points;
    // Redondeo con los decimales del símbolo (toFixed(2) cuantizaba forex a 1 pip).
    const nd = Number.isFinite(+this.view.digits) ? +this.view.digits : 2;
    const item = {
      id: "d" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5),
      type: this.draft.type,
      points: pts.map((p) => ({ time: p.time, price: +p.price.toFixed(nd) })),
      color: this.draft.color,
      ...extra
    };
    if (item.type === "position" && pts.length >= 3) {
      const [en, sl] = pts;
      if (Math.abs(en.price - sl.price) < 1e-6) {
        // Entrada y stop no pueden coincidir: se cancela el borrador (no queda colgado).
        this.draft = null; this.snap = null; this.view.draw();
        return;
      }
      item.points = pts.map((p) => ({ time: p.time, price: +p.price.toFixed(nd) }));
      item.projection = POS_DEFAULT_PROJ;
      item.lots = POS_DEFAULT_LOTS;
    }
    if (item.type === "channel") item.median = true;
    this.snapshot();
    this.items.push(item);
    this.draft = null;
    this.snap = null;
    this.emit();
    // select() (no asignación directa) para que la barra de propiedades aparezca.
    this.select(item.id);
    // Figura colocada: volvemos al puntero para poder moverla/modificarla al toque.
    this.onFinish?.();
  }

  hitTest(x, y) {
    for (let i = this.items.length - 1; i >= 0; i--) {
      const it = this.items[i];
      const pts = it.points.map((p) => ({ x: this.view.xForTimeAny(p.time), y: this.view.yForPrice(p.price) })).filter((p) => p.x != null && p.y != null);
      if (!pts.length) continue;
      if (it.type === "horizontal") { if (Math.abs(y - pts[0].y) < 7) return it.id; continue; }
      if (it.type === "vertical") { if (Math.abs(x - pts[0].x) < 7) return it.id; continue; }
      if (it.type === "channel") {
        if (pts.length >= 3) {
          const a = pts[0], b = pts[1], c = pts[2];
          if (Math.abs(b.x - a.x) < 1e-6) {
            const xs = [a.x, c.x, ...(it.median !== false ? [(a.x + c.x) / 2] : [])];
            if (xs.some((lx) => Math.abs(x - lx) < 7)) return it.id;
          } else {
            const m = (b.y - a.y) / (b.x - a.x);
            const y0 = a.y - m * a.x;
            const d = c.y - a.y - m * (c.x - a.x);
            const h = Math.hypot(m, 1);
            const ks = [0, d, ...(it.median !== false ? [d / 2] : [])];
            if (ks.some((k) => Math.abs(y - (y0 + m * x + k)) < 7 * h)) return it.id;
          }
        }
        continue;
      }
      if (it.type === "position") {
        // Posición: se agarra por la entrada, el borde derecho de la caja o las
        // líneas de entrada/SL/TP, siempre dentro de la proyección dibujada.
        const g = posGeom(this.view, it, this.view.plotWidth);
        if (g) {
          const inX = x >= g.en.x - 6 && x <= g.right + 7;
          const inY = y >= g.top - 6 && y <= g.bot + 6;
          if (inY && (Math.abs(x - g.en.x) < 7 || Math.abs(x - g.right) < 8)) return it.id;
          const ys = [g.en.y, g.sl.y, ...g.tps.map((t) => t.y)];
          if (inX && ys.some((ly) => Math.abs(y - ly) < 6)) return it.id;
        }
        continue;
      }
      for (let j = 1; j < pts.length; j++) {
        if (this._distToSeg(x, y, pts[j - 1], pts[j]) < 7) return it.id;
      }
      // Rectángulos/medición: agarrar también por los bordes, no solo la diagonal.
      if ((it.type === "rect" || it.type === "measure") && pts.length >= 2) {
        const [p, q] = pts;
        const x1 = Math.min(p.x, q.x), x2 = Math.max(p.x, q.x), y1 = Math.min(p.y, q.y), y2 = Math.max(p.y, q.y);
        if ((Math.abs(x - x1) < 7 || Math.abs(x - x2) < 7) && y >= y1 - 7 && y <= y2 + 7) return it.id;
        if ((Math.abs(y - y1) < 7 || Math.abs(y - y2) < 7) && x >= x1 - 7 && x <= x2 + 7) return it.id;
      }
    }
    return null;
  }
  _distToSeg(x, y, a, b) {
    const dx = b.x - a.x, dy = b.y - a.y;
    const l2 = dx * dx + dy * dy;
    if (!l2) return Math.hypot(x - a.x, y - a.y);
    let t = ((x - a.x) * dx + (y - a.y) * dy) / l2;
    t = Math.max(0, Math.min(1, t));
    return Math.hypot(x - (a.x + t * dx), y - (a.y + t * dy));
  }
  select(id) {
    const changed = this.selected !== id;
    this.selected = id;
    if (changed) this.view.draw();
    // Avisa a la UI (barra de color/grosor/borrar) qué figura quedó seleccionada.
    this.view.onSelectDrawing?.(id ? this.items.find((i) => i.id === id) || null : null);
  }
  updateSelected(patch) {
    const it = this.items.find((i) => i.id === this.selected);
    if (!it) return null;
    this.snapshot();
    Object.assign(it, patch);
    this.emit();
    this.view.draw();
    this.view.onSelectDrawing?.(it);
    return it;
  }
  removeSelected() {
    if (!this.selected) return;
    this.snapshot();
    this.items = this.items.filter((x) => x.id !== this.selected);
    this.emit();
    this.select(null);
    this.view.draw(); // FORZA repaint tras borrar figura (BUG 1: sesiones se congelaban)
  }
  clear() {
    if (!this.items.length) return;
    this.snapshot();
    this.items = [];
    this.emit();
    this.select(null);
  }

  render(ctx, plotW, plotH) {
    if (this.hidden) return;
    const pts = (arr) => arr.map((p) => ({ x: this.view.xForTimeAny(p.time), y: this.view.yForPrice(p.price), price: p.price, time: p.time })).filter((p) => p.x != null && p.y != null);
    for (const it of this.items) {
      const ps = pts(it.points);
      if (!ps.length) continue;
      const selected = it.id === this.selected;
      const lw = it.width || 1.5;
      ctx.save();
      try {
        ctx.strokeStyle = it.color || "#7a1fe0";
        ctx.fillStyle = it.color || "#7a1fe0";
        ctx.lineWidth = selected ? lw + 0.7 : lw;
        ctx.setLineDash([]);
        if (it.type === "channel") {
          if (ps.length >= 3) {
            const g = channelGeom(ps[0], ps[1], ps[2], plotW, plotH);
            const segs = [g.base, g.par, ...(it.median !== false ? [g.mid] : [])];
            segs.forEach((sg, i) => {
              const isMid = i === 2;
              ctx.globalAlpha = isMid ? 0.55 : (i === 1 ? 0.9 : 1);
              ctx.lineWidth = isMid ? Math.max(1, lw * 0.75) : (selected ? lw + 0.7 : lw);
              if (isMid) ctx.setLineDash([5, 4]);
              ctx.beginPath(); ctx.moveTo(sg[0][0], sg[0][1]); ctx.lineTo(sg[1][0], sg[1][1]); ctx.stroke();
              if (isMid) ctx.setLineDash([]);
            });
            ctx.globalAlpha = 1;
            ctx.lineWidth = selected ? lw + 0.7 : lw;
            this._handle(ctx, ps[0], selected); this._handle(ctx, ps[1], selected); this._handle(ctx, ps[2], selected);
          }
        } else if (it.type === "trend" || it.type === "ray") {
          const a = ps[0], b = ps[ps.length - 1];
          if (!a || !b) continue;
          let x2 = b.x, y2 = b.y;
          if (it.type === "ray" && b.x !== a.x) {
            const m = (b.y - a.y) / (b.x - a.x);
            x2 = plotW; y2 = a.y + m * (plotW - a.x);
          }
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(x2, y2); ctx.stroke();
          this._handle(ctx, a, selected); this._handle(ctx, b, selected);
        } else if (it.type === "horizontal") {
          ctx.setLineDash([5, 4]);
          ctx.beginPath(); ctx.moveTo(0, ps[0].y); ctx.lineTo(plotW, ps[0].y); ctx.stroke();
          ctx.setLineDash([]);
          this._priceTag(ctx, plotW - 2, ps[0].y, fmtPrice(ps[0].price), it.color, "right");
          if (selected) this._handle(ctx, ps[0], true);
        } else if (it.type === "vertical") {
          ctx.setLineDash([4, 4]);
          ctx.beginPath(); ctx.moveTo(ps[0].x, 0); ctx.lineTo(ps[0].x, plotH); ctx.stroke();
          ctx.setLineDash([]);
          if (selected) this._handle(ctx, ps[0], true);
        } else if (it.type === "rect" || it.type === "measure") {
          if (ps.length < 2) continue;
          const x = Math.min(ps[0].x, ps[1].x), y = Math.min(ps[0].y, ps[1].y);
          const w = Math.abs(ps[1].x - ps[0].x), h = Math.abs(ps[1].y - ps[0].y);
          ctx.globalAlpha = it.type === "measure" ? 0.11 : 0.08;
          ctx.fillRect(x, y, w, h);
          ctx.globalAlpha = 1;
          if (it.type === "measure") ctx.setLineDash([4, 3]);
          ctx.strokeRect(x, y, w, h);
          ctx.setLineDash([]);
          if (selected) { this._handle(ctx, ps[0], true); this._handle(ctx, ps[1], true); }
          if (it.type === "measure") {
            const diff = ps[1].price - ps[0].price;
            const pct = ps[0].price ? diff / ps[0].price * 100 : 0;
            const txt = `${diff >= 0 ? "+" : ""}${fmtPrice(diff)}  (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)`;
            const tw = ctx.measureText(txt).width;
            ctx.fillStyle = "rgba(8,145,178,.92)";
            rounded(ctx, x + 4, y + 4, tw + 12, 18, 5); ctx.fill();
            ctx.fillStyle = "#fff"; ctx.font = "700 9px Inter, system-ui, sans-serif";
            ctx.fillText(txt, x + 10, y + 16);
          }
        } else if (it.type === "fib") {
          if (ps.length < 2) continue;
          const a = ps[0], b = ps[1];
          const left = Math.min(a.x, b.x), right = Math.max(a.x, b.x);
          const defs = (Array.isArray(it.levels) && it.levels.length ? it.levels : FIB_LEVELS).filter((l) => l.on !== false);
          const sorted = [...defs].sort((p, q) => p.v - q.v);
          // Bandas de color suaves entre niveles consecutivos (estilo TradingView).
          for (let i = 0; i < sorted.length - 1; i++) {
            const y1 = a.y + (b.y - a.y) * sorted[i].v;
            const y2 = a.y + (b.y - a.y) * sorted[i + 1].v;
            ctx.fillStyle = hexA(sorted[i + 1].color, 0.05);
            ctx.fillRect(left, Math.min(y1, y2), Math.max(2, right - left), Math.abs(y2 - y1));
          }
          for (const l of sorted) {
            const y = a.y + (b.y - a.y) * l.v;
            const price = a.price + (b.price - a.price) * l.v;
            const main = l.v === 0.5;
            ctx.strokeStyle = l.color;
            ctx.globalAlpha = main ? 0.9 : 0.6;
            ctx.lineWidth = Math.max(1, lw * (main ? 1.15 : 0.7));
            if (!main) ctx.setLineDash([3, 3]);
            ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
            ctx.setLineDash([]); ctx.globalAlpha = 1;
            ctx.font = "700 8px Inter, system-ui, sans-serif";
            ctx.fillStyle = l.color;
            ctx.fillText(`${(l.v * 100).toFixed(1)}% · ${fmtPrice(price)}`, left + 4, y - 3);
          }
          if (selected) { this._handle(ctx, a, true); this._handle(ctx, b, true); }
        } else if (it.type === "text") {
          const txt = it.text || "Nota";
          ctx.font = "600 10px Inter, system-ui, sans-serif";
          const w = ctx.measureText(txt).width + 14;
          ctx.fillStyle = "rgba(255,255,255,.92)";
          rounded(ctx, ps[0].x + 4, ps[0].y - 22, w, 19, 5); ctx.fill();
          ctx.strokeStyle = it.color; ctx.stroke();
          ctx.fillStyle = it.color; ctx.fillText(txt, ps[0].x + 11, ps[0].y - 9);
        } else if (it.type === "position") {
          const g = posGeom(this.view, it, plotW);
          if (g) {
            const { en, sl, tps, right, top, bot } = g;
            const calc = posCalc(it);
            const lots = calc.lots;
            // Fondos: riesgo (rojo) entre entrada y SL; ganancia (verde) hasta el TP
            // más lejano de cada lado de la entrada.
            ctx.fillStyle = "rgba(229,72,77,.10)";
            ctx.fillRect(en.x, Math.min(en.y, sl.y), Math.max(4, right - en.x), Math.abs(en.y - sl.y));
            for (const side of [-1, 1]) {
              const cand = tps.filter((t) => Math.sign(t.y - en.y) === side);
              if (!cand.length) continue;
              const far = cand.reduce((a, b) => (Math.abs(b.y - en.y) > Math.abs(a.y - en.y) ? b : a));
              ctx.fillStyle = "rgba(12,155,98,.12)";
              ctx.fillRect(en.x, Math.min(en.y, far.y), Math.max(4, right - en.x), Math.abs(en.y - far.y));
            }
            // Borde derecho de la caja (a la proyección configurada, no al borde del gráfico).
            ctx.strokeStyle = "rgba(22,19,29,.18)";
            ctx.setLineDash([3, 3]);
            ctx.beginPath(); ctx.moveTo(right, top); ctx.lineTo(right, bot); ctx.stroke();
            ctx.setLineDash([]);
            // Líneas de niveles.
            ctx.strokeStyle = "rgba(22,19,29,.25)";
            ctx.beginPath(); ctx.moveTo(en.x, en.y); ctx.lineTo(right, en.y); ctx.stroke();
            ctx.fillStyle = "rgba(229,72,77,.85)";
            ctx.fillRect(en.x, Math.min(en.y, sl.y) - 0.75, Math.max(4, right - en.x), 1.5);
            ctx.fillStyle = "rgba(12,155,98,.9)";
            for (const tp of tps) ctx.fillRect(en.x, Math.min(en.y, tp.y) - 0.75, Math.max(4, right - en.x), 1.5);
            // Etiquetas sobre la caja: lotes, riesgo en $, ganancia y R:R por TP.
            const align = right >= 175 ? "right" : "left";
            const tx = align === "right" ? right - 4 : en.x + 6;
            this._priceTag(ctx, en.x + 6, en.y - 10, `Entrada ${fmtPrice(en.price)} · ${lots.toFixed(2)} lotes`, "#26313d", "left");
            this._priceTag(ctx, tx, sl.y, `SL ${fmtPrice(sl.price)} · Riesgo ${fmtMoney(calc.riskUsd)}`, "#cf3c42", align);
            const multi = tps.length > 1;
            tps.forEach((tp, i) => {
              const c = calc.tps[i];
              this._priceTag(ctx, tx, tp.y, `${multi ? "TP" + (i + 1) : "TP"} ${fmtPrice(tp.price)} · +${fmtMoney(c.gainUsd)} · R:R ${c.rr.toFixed(2)}`, "#0c8a58", align);
            });
            if (selected) {
              this._handle(ctx, { x: en.x, y: en.y }, true);
              this._handle(ctx, { x: en.x, y: sl.y }, true);
              for (const tp of tps) this._handle(ctx, { x: en.x, y: tp.y }, true);
            }
          }
        }
      } finally {
        ctx.restore();
      }
    }
    // borrador
    if (this.draft && this.draft.cur) {
      const dr = this.draft, a = dr.points[0], b = dr.cur;
      ctx.save();
      ctx.strokeStyle = dr.color || "#7a1fe0";
      ctx.lineWidth = 1.5;
      ctx.globalAlpha = 0.7;
      ctx.setLineDash([4, 3]);
      if (dr.type === "channel" && dr.points.length >= 2) {
        const g = channelGeom(dr.points[0], dr.points[1], b, plotW, plotH);
        const segs = [g.base, g.par, g.mid];
        segs.forEach((sg, i) => {
          const isMid = i === 2;
          ctx.globalAlpha = isMid ? 0.45 : 0.85;
          ctx.lineWidth = isMid ? 1 : 1.5;
          ctx.setLineDash(isMid ? [5, 4] : [4, 3]);
          ctx.beginPath(); ctx.moveTo(sg[0][0], sg[0][1]); ctx.lineTo(sg[1][0], sg[1][1]); ctx.stroke();
        });
        ctx.setLineDash([]);
        this._handle(ctx, dr.points[0], false); this._handle(ctx, dr.points[1], false); this._handle(ctx, b, false);
      } else {
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      }
      ctx.setLineDash([]);
      ctx.restore();
    }
    // Marcador del imán: anillo ámbar sobre el OHLC al que está enganchado el
    // punto mientras se crea o se arrastra una figura.
    if (this.snap && (this.draft || this.drag)) {
      ctx.save();
      ctx.beginPath();
      ctx.arc(this.snap.x, this.snap.y, 6.5, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(232,148,10,.18)";
      ctx.fill();
      ctx.strokeStyle = "#e8940a";
      ctx.lineWidth = 1.6;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(this.snap.x, this.snap.y, 2.2, 0, Math.PI * 2);
      ctx.fillStyle = "#e8940a";
      ctx.fill();
      ctx.restore();
    }
  }

  _handle(ctx, p, selected) {
    ctx.beginPath();
    ctx.arc(p.x, p.y, selected ? 4 : 2.6, 0, Math.PI * 2);
    ctx.fillStyle = "#fff";
    ctx.fill();
    ctx.strokeStyle = "#7a1fe0";
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }
  _priceTag(ctx, x, y, txt, color, align = "right") {
    ctx.save();
    ctx.font = "700 8.5px Inter, system-ui, sans-serif";
    const w = ctx.measureText(txt).width + 10;
    const bx = align === "right" ? x - w : x;
    ctx.fillStyle = color;
    rounded(ctx, bx, y - 8, w, 16, 4);
    ctx.fill();
    ctx.fillStyle = "#fff";
    ctx.fillText(txt, bx + 5, y + 3);
    ctx.restore();
  }
}
