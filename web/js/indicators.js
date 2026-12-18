/* Catálogo e indicadores propios (sin copiar el código de YupaChart). */
import { nyParts } from "./api.js?v=20261218-40";

export const CATALOG = [
  {
    id: "ema", name: "Media móvil exponencial (EMA)", short: "EMA", cat: "Tendencia", pane: 0, multi: true,
    desc: "Suaviza el precio y marca la dirección. Periodos cortos reaccionan antes.",
    defaults: { periodo: 20 }, fields: [{ key: "periodo", label: "Periodo", type: "number", min: 2, max: 500, step: 1 }],
    aliases: "media movil exponencial tendencia"
  },
  {
    id: "sma", name: "Media móvil simple (SMA)", short: "SMA", cat: "Tendencia", pane: 0, multi: true,
    desc: "El promedio clásico de las últimas velas.",
    defaults: { periodo: 50 }, fields: [{ key: "periodo", label: "Periodo", type: "number", min: 2, max: 500, step: 1 }],
    aliases: "media movil simple promedio tendencia"
  },
  {
    id: "vwap", name: "VWAP del día", short: "VWAP", cat: "Volumen", pane: 0, multi: false,
    desc: "Precio medio ponderado por volumen desde la apertura NY. Referencia intradía.",
    defaults: {}, fields: [], aliases: "volumen precio medio institucional"
  },
  {
    id: "bb", name: "Bandas de Bollinger", short: "BB", cat: "Volatilidad", pane: 0, multi: false,
    desc: "Media ± desviaciones. Compresión = poca volatilidad; expansión = impulso.",
    defaults: { periodo: 20, mult: 2 }, fields: [{ key: "periodo", label: "Periodo", type: "number", min: 5, max: 200, step: 1 }, { key: "mult", label: "Desv.", type: "number", min: 0.5, max: 4, step: 0.1 }],
    aliases: "bollinger volatilidad bandas"
  },
  {
    id: "supertrend", name: "Supertrend", short: "ST", cat: "Tendencia", pane: 0, multi: false,
    desc: "Stop dinámico basado en ATR. Verde por encima, rojo por debajo.",
    defaults: { periodo: 10, mult: 3 }, fields: [{ key: "periodo", label: "ATR", type: "number", min: 2, max: 50, step: 1 }, { key: "mult", label: "Factor", type: "number", min: 0.5, max: 8, step: 0.1 }],
    aliases: "tendencia atr stop trailing"
  },
  {
    id: "donchian", name: "Canal Donchian", short: "DC", cat: "Tendencia", pane: 0, multi: false,
    desc: "Máximo y mínimo de las últimas N velas. Rupturas y rangos.",
    defaults: { periodo: 20 }, fields: [{ key: "periodo", label: "Periodo", type: "number", min: 5, max: 300, step: 1 }],
    aliases: "canal maximo minimo ruptura"
  },
  {
    id: "keltner", name: "Canal Keltner", short: "KC", cat: "Volatilidad", pane: 0, multi: false,
    desc: "EMA ± ATR. Útil para tendencias con volatilidad estable.",
    defaults: { periodo: 20, mult: 2 }, fields: [{ key: "periodo", label: "EMA", type: "number", min: 5, max: 200, step: 1 }, { key: "mult", label: "ATR", type: "number", min: 0.5, max: 6, step: 0.1 }],
    aliases: "keltner volatilidad atr"
  },
  {
    id: "rsi", name: "RSI", short: "RSI", cat: "Osciladores", pane: 1, multi: false,
    desc: "Fuerza relativa 0–100. Sobre 70 caro, bajo 30 barato (en tendencia no es todo).",
    defaults: { periodo: 14, arriba: 70, abajo: 30 }, fields: [{ key: "periodo", label: "Periodo", type: "number", min: 2, max: 100, step: 1 }, { key: "arriba", label: "Alto", type: "number", min: 50, max: 100, step: 1 }, { key: "abajo", label: "Bajo", type: "number", min: 0, max: 50, step: 1 }],
    aliases: "fuerza relativa sobrecompra sobreventa momento"
  },
  {
    id: "stoch", name: "Estocástico", short: "STOCH", cat: "Osciladores", pane: 1, multi: false,
    desc: "Dónde cierra el precio dentro del rango reciente.",
    defaults: { k: 14, d: 3, suave: 3, arriba: 80, abajo: 20 }, fields: [{ key: "k", label: "%K", type: "number", min: 2, max: 100, step: 1 }, { key: "suave", label: "Suave", type: "number", min: 1, max: 20, step: 1 }, { key: "d", label: "%D", type: "number", min: 1, max: 20, step: 1 }],
    aliases: "estocastico sobrecompra sobreventa momento"
  },
  {
    id: "macd", name: "MACD", short: "MACD", cat: "Osciladores", pane: 1, multi: false,
    desc: "Diferencia de dos EMAs y su señal. Cruces y momentum.",
    defaults: { rapida: 12, lenta: 26, senal: 9 }, fields: [{ key: "rapida", label: "Rápida", type: "number", min: 2, max: 100, step: 1 }, { key: "lenta", label: "Lenta", type: "number", min: 3, max: 200, step: 1 }, { key: "senal", label: "Señal", type: "number", min: 2, max: 50, step: 1 }],
    aliases: "momentum convergencia divergencia"
  },
  {
    id: "atr", name: "ATR · rango medio", short: "ATR", cat: "Volatilidad", pane: 1, multi: false,
    desc: "Cuánto se mueve el precio por vela. Base para stops y tamaño de posición.",
    defaults: { periodo: 14 }, fields: [{ key: "periodo", label: "Periodo", type: "number", min: 2, max: 100, step: 1 }],
    aliases: "volatilidad rango stop riesgo"
  }
];

const COLORS = {
  ema: ["#f59e0b", "#8b5cf6", "#64748b", "#0ea5e9", "#ec4899"],
  sma: ["#0891b2", "#a855f7", "#84cc16"],
  vwap: ["#0891b2"],
  bb: ["#6366f1"],
  supertrend: ["#0c9b62"],
  donchian: ["#64748b"],
  keltner: ["#d97706"],
  rsi: ["#7a1fe0"],
  stoch: ["#8b5cf6", "#f59e0b"],
  macd: ["#0ea5e9", "#f59e0b"],
  atr: ["#e5484d"]
};

let seq = 0;
export function uid(prefix = "i") {
  seq++;
  return `${prefix}${Date.now().toString(36)}${seq.toString(36)}${Math.random().toString(36).slice(2, 5)}`;
}

export function defaultsFor(id, extra = {}) {
  const cat = CATALOG.find((x) => x.id === id);
  if (!cat) return null;
  return { uid: uid(id), id, params: { ...cat.defaults, ...extra } };
}

export function catFor(id) { return CATALOG.find((x) => x.id === id); }

export function indicatorLabel(inst) {
  const cat = catFor(inst.id);
  if (!cat) return inst.id;
  if (cat.multi && inst.params?.periodo) return `${cat.short} ${inst.params.periodo}`;
  return cat.short;
}

export function colorFor(inst, index = 0) {
  const colors = COLORS[inst.id] || ["#7a1fe0"];
  if (inst.id === "ema" || inst.id === "sma") {
    const p = +inst.params?.periodo;
    if (p <= 25) return colors[0];
    if (p <= 75) return colors[1];
    return colors[2] || colors[0];
  }
  return colors[index % colors.length];
}

/* ---------------------------------------------------------------- cálculos */
const clampN = (v, a, b) => Math.max(a, Math.min(b, v));

function smaArr(v, p) {
  const out = Array(v.length).fill(null);
  let sum = 0;
  for (let i = 0; i < v.length; i++) {
    sum += v[i];
    if (i >= p) sum -= v[i - p];
    if (i >= p - 1) out[i] = sum / p;
  }
  return out;
}
function emaArr(v, p) {
  const out = Array(v.length).fill(null);
  const k = 2 / (p + 1);
  let prev = null;
  for (let i = 0; i < v.length; i++) {
    const x = v[i];
    if (x == null) { out[i] = null; continue; }
    if (prev == null) prev = x;
    else prev = x * k + prev * (1 - k);
    if (i >= p - 1) out[i] = prev;
  }
  return out;
}
function stdevArr(v, p) {
  const out = Array(v.length).fill(null);
  for (let i = p - 1; i < v.length; i++) {
    let m = 0;
    for (let j = i - p + 1; j <= i; j++) m += v[j];
    m /= p;
    let s = 0;
    for (let j = i - p + 1; j <= i; j++) { const d = v[j] - m; s += d * d; }
    out[i] = Math.sqrt(s / p);
  }
  return out;
}
function rsiArr(c, p) {
  const out = Array(c.length).fill(null);
  if (c.length <= p) return out;
  let g = 0, l = 0;
  for (let i = 1; i <= p; i++) {
    const d = c[i] - c[i - 1];
    if (d > 0) g += d; else l -= d;
  }
  let ag = g / p, al = l / p;
  out[p] = al === 0 ? 100 : 100 - 100 / (1 + ag / al);
  for (let i = p + 1; i < c.length; i++) {
    const d = c[i] - c[i - 1];
    const gain = d > 0 ? d : 0, loss = d < 0 ? -d : 0;
    ag = (ag * (p - 1) + gain) / p;
    al = (al * (p - 1) + loss) / p;
    out[i] = al === 0 ? 100 : 100 - 100 / (1 + ag / al);
  }
  return out;
}
function atrArr(candles, p) {
  const n = candles.length;
  const out = Array(n).fill(null);
  const tr = [];
  for (let i = 0; i < n; i++) {
    const h = candles[i].high, l = candles[i].low;
    if (i === 0) tr.push(h - l);
    else tr.push(Math.max(h - l, Math.abs(h - candles[i - 1].close), Math.abs(l - candles[i - 1].close)));
  }
  if (n <= p) return out;
  let sum = 0;
  for (let i = 0; i < p; i++) sum += tr[i];
  out[p - 1] = sum / p;
  for (let i = p; i < n; i++) out[i] = (out[i - 1] * (p - 1) + tr[i]) / p;
  return out;
}
const vwapDayFmt = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" });
function vwapArr(candles) {
  const out = Array(candles.length).fill(null);
  let day = null, pv = 0, vol = 0, sum = 0, n = 0;
  for (let i = 0; i < candles.length; i++) {
    const c = candles[i];
    const d = vwapDayFmt.format(new Date(c.time * 1000));
    if (d !== day) { day = d; pv = 0; vol = 0; sum = 0; n = 0; }
    const typ = (c.high + c.low + c.close) / 3;
    sum += typ; n++;
    if (c.volume > 0) { pv += typ * c.volume; vol += c.volume; }
    out[i] = vol > 0 ? pv / vol : sum / n;
  }
  return out;
}
function stochArr(candles, kp, smooth, dp) {
  const n = candles.length;
  const raw = Array(n).fill(null);
  let hh = -Infinity, ll = Infinity;
  for (let i = 0; i < n; i++) {
    hh = Math.max(hh, candles[i].high);
    ll = Math.min(ll, candles[i].low);
    if (i >= kp) {
      hh = -Infinity; ll = Infinity;
      for (let j = i - kp + 1; j <= i; j++) { hh = Math.max(hh, candles[j].high); ll = Math.min(ll, candles[j].low); }
    }
    if (i >= kp - 1) raw[i] = hh === ll ? 50 : (candles[i].close - ll) / (hh - ll) * 100;
  }
  const k = smaNullable(raw, smooth);
  const d = smaNullable(k, dp);
  return { k, d };
}
function smaNullable(v, p) {
  const out = Array(v.length).fill(null);
  for (let i = p - 1; i < v.length; i++) {
    let s = 0, n = 0;
    let ok = true;
    for (let j = i - p + 1; j <= i; j++) {
      if (v[j] == null) { ok = false; break; }
      s += v[j]; n++;
    }
    if (ok) out[i] = s / n;
  }
  return out;
}
function supertrendArr(candles, p, mult) {
  const n = candles.length;
  const atr = atrArr(candles, p);
  const up = Array(n).fill(null);
  const down = Array(n).fill(null);
  const fu = Array(n).fill(null), fl = Array(n).fill(null);
  let trend = 1;
  for (let i = 0; i < n; i++) {
    if (atr[i] == null) continue;
    const hl2 = (candles[i].high + candles[i].low) / 2;
    let ub = hl2 + mult * atr[i];
    let lb = hl2 - mult * atr[i];
    if (i > 0 && fu[i - 1] != null) {
      if (ub > fu[i - 1] && candles[i - 1].close <= fu[i - 1]) ub = fu[i - 1];
      if (lb < fl[i - 1] && candles[i - 1].close >= fl[i - 1]) lb = fl[i - 1];
    }
    fu[i] = ub; fl[i] = lb;
    if (i > 0) {
      if (candles[i].close > fu[i - 1]) trend = 1;
      else if (candles[i].close < fl[i - 1]) trend = -1;
    }
    if (trend === 1) up[i] = fl[i]; else down[i] = fu[i];
  }
  return { up, down };
}

/* ---------------------------------------------------------------- motor */
export class IndicatorEngine {
  constructor(chart, LC, onLegend) {
    this.chart = chart;
    this.LC = LC;
    this.onLegend = onLegend;
    this.candles = [];
    this.instances = [];
    this.series = [];
    this.renderedKey = "";
  }

  setCandles(candles, rebuild = false) {
    this.candles = candles || [];
    if (rebuild || !this.renderedKey) this.render();
    else this.refresh();
  }

  setInstances(instances) {
    this.instances = instances || [];
    this.render();
  }

  _clear() {
    for (const s of this.series) {
      try { this.chart.removeSeries(s); } catch {}
    }
    this.series = [];
    try {
      while (this.chart.panes().length > 1) this.chart.removePane(this.chart.panes().length - 1);
    } catch {}
  }

  render() {
    this._clear();
    const candles = this.candles;
    if (!candles.length) { this.onLegend?.([]); return; }
    const times = candles.map((c) => c.time);
    const closes = candles.map((c) => c.close);
    const highs = candles.map((c) => c.high);
    const lows = candles.map((c) => c.low);
    const legend = [];
    let oscCount = 0;

    for (const inst of this.instances) {
      const cat = catFor(inst.id);
      if (!cat) continue;
      const color = colorFor(inst, 0);
      if (cat.pane === 1) {
        oscCount++;
        const paneIndex = oscCount; // 1,2,3…
        while (this.chart.panes().length <= paneIndex) this.chart.addPane();
        const pane = this.chart.panes()[paneIndex];
        try { pane.setHeight(window.innerHeight < 640 ? 64 : 84); } catch {}
      }
      const paneIndex = cat.pane === 1 ? oscCount : 0;
      this._renderInstance(inst, { candles, times, closes, highs, lows, color, paneIndex, legend });
    }

    try {
      const panes = this.chart.panes();
      if (panes.length > 1) {
        panes.forEach((p, i) => {
          if (i === 0) p.setStretchFactor?.(4);
          else p.setStretchFactor?.(1);
        });
      }
    } catch {}
    this.renderedKey = JSON.stringify(this.instances);
    this.onLegend?.(legend.slice(0, 7));
  }

  refresh() {
    if (!this.candles.length || !this.instances.length) return;
    // Recalcular series existentes sin destruir paneles
    this.render();
  }

  _line(name, color, width = 1.5, extra = {}) {
    const s = this.chart.addSeries(this.LC.LineSeries, {
      color, lineWidth: width, priceLineVisible: false, lastValueVisible: false,
      crosshairMarkerVisible: false, ...extra
    }, this._pane ?? 0);
    this.series.push(s);
    return s;
  }

  _renderInstance(inst, ctx) {
    const { candles, times, closes, highs, lows, color, paneIndex, legend } = ctx;
    const cat = catFor(inst.id);
    const p = inst.params || {};
    this._pane = paneIndex;

    const addLine = (vals, opts = {}) => {
      if (!vals) return null;
      const data = [];
      for (let i = 0; i < vals.length; i++) if (vals[i] != null && Number.isFinite(vals[i])) data.push({ time: times[i], value: +vals[i].toFixed(4) });
      const s = this._line(inst.id, opts.color || color, opts.width || 1.5, opts.extra || {});
      s.setData(data);
      return s;
    };

    let last = null;
    if (inst.id === "ema" || inst.id === "sma") {
      const period = Math.max(2, Math.min(500, +p.periodo || 20));
      const vals = inst.id === "ema" ? emaArr(closes, period) : smaArr(closes, period);
      addLine(vals);
      last = vals[vals.length - 1];
      legend.push({ label: `${inst.id.toUpperCase()} ${period}`, color, value: last });
    } else if (inst.id === "vwap") {
      const vals = vwapArr(candles);
      addLine(vals, { width: 1.7 });
      last = vals[vals.length - 1];
      legend.push({ label: "VWAP", color, value: last });
    } else if (inst.id === "bb") {
      const period = Math.max(5, Math.min(200, +p.periodo || 20));
      const mult = Math.max(0.5, Math.min(4, +p.mult || 2));
      const mid = smaArr(closes, period);
      const sd = stdevArr(closes, period);
      const up = mid.map((m, i) => m == null || sd[i] == null ? null : m + sd[i] * mult);
      const lo = mid.map((m, i) => m == null || sd[i] == null ? null : m - sd[i] * mult);
      addLine(up, { color: "#a5b4fc", width: 1, extra: { lineStyle: 2 } });
      addLine(mid, { color: "#6366f1", width: 1.2 });
      addLine(lo, { color: "#a5b4fc", width: 1, extra: { lineStyle: 2 } });
      last = mid[mid.length - 1];
      legend.push({ label: `BB ${period}`, color: "#6366f1", value: last });
    } else if (inst.id === "supertrend") {
      const period = Math.max(2, Math.min(50, +p.periodo || 10));
      const mult = Math.max(0.5, Math.min(8, +p.mult || 3));
      const st = supertrendArr(candles, period, mult);
      const mk = (vals) => {
        const out = [];
        let started = false;
        vals.forEach((v, i) => {
          if (v == null) { if (started) out.push({ time: times[i] }); }
          else { started = true; out.push({ time: times[i], value: +v.toFixed(2) }); }
        });
        return out;
      };
      const su = this._line("supertrend", "#0c9b62", 1.6);
      su.setData(mk(st.up));
      const sd = this._line("supertrend", "#e5484d", 1.6);
      sd.setData(mk(st.down));
      legend.push({ label: "Supertrend", color: "#0c9b62", value: null });
    } else if (inst.id === "donchian") {
      const period = Math.max(5, Math.min(300, +p.periodo || 20));
      const up = Array(candles.length).fill(null), lo = Array(candles.length).fill(null), mid = Array(candles.length).fill(null);
      for (let i = period - 1; i < candles.length; i++) {
        let hh = -Infinity, ll = Infinity;
        for (let j = i - period + 1; j <= i; j++) { hh = Math.max(hh, highs[j]); ll = Math.min(ll, lows[j]); }
        up[i] = hh; lo[i] = ll; mid[i] = (hh + ll) / 2;
      }
      addLine(up, { color: "#94a3b8", width: 1, extra: { lineStyle: 2 } });
      addLine(mid, { color: "#64748b", width: 1 });
      addLine(lo, { color: "#94a3b8", width: 1, extra: { lineStyle: 2 } });
      legend.push({ label: `Donchian ${period}`, color: "#64748b", value: mid[mid.length - 1] });
    } else if (inst.id === "keltner") {
      const period = Math.max(5, Math.min(200, +p.periodo || 20));
      const mult = Math.max(0.5, Math.min(6, +p.mult || 2));
      const mid = emaArr(closes, period);
      const atr = atrArr(candles, period);
      const up = mid.map((m, i) => m == null || atr[i] == null ? null : m + atr[i] * mult);
      const lo = mid.map((m, i) => m == null || atr[i] == null ? null : m - atr[i] * mult);
      addLine(up, { color: "#fbbf24", width: 1, extra: { lineStyle: 2 } });
      addLine(mid, { color: "#d97706", width: 1.2 });
      addLine(lo, { color: "#fbbf24", width: 1, extra: { lineStyle: 2 } });
      legend.push({ label: `Keltner ${period}`, color: "#d97706", value: mid[mid.length - 1] });
    } else if (inst.id === "rsi") {
      const period = Math.max(2, Math.min(100, +p.periodo || 14));
      const arriba = Math.max(50, Math.min(100, +p.arriba || 70));
      const abajo = Math.max(0, Math.min(50, +p.abajo || 30));
      const vals = rsiArr(closes, period);
      const s = addLine(vals, { color, width: 1.5 });
      if (s) {
        s.createPriceLine({ price: arriba, color: "#e5a0a3", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: "" });
        s.createPriceLine({ price: abajo, color: "#a7d8c4", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: "" });
        s.createPriceLine({ price: 50, color: "#e9e4f0", lineWidth: 1, lineStyle: 3, axisLabelVisible: false, title: "" });
      }
      last = vals[vals.length - 1];
      legend.push({ label: `RSI ${period}`, color, value: last });
    } else if (inst.id === "stoch") {
      const kp = Math.max(2, Math.min(100, +p.k || 14));
      const smooth = Math.max(1, Math.min(20, +p.suave || 3));
      const dp = Math.max(1, Math.min(20, +p.d || 3));
      const arriba = Math.max(50, Math.min(100, +p.arriba || 80));
      const abajo = Math.max(0, Math.min(50, +p.abajo || 20));
      const st = stochArr(candles, kp, smooth, dp);
      const sk = addLine(st.k, { color: "#8b5cf6", width: 1.5 });
      addLine(st.d, { color: "#f59e0b", width: 1.3 });
      if (sk) {
        sk.createPriceLine({ price: arriba, color: "#e5a0a3", lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
        sk.createPriceLine({ price: abajo, color: "#a7d8c4", lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
      }
      last = st.k[st.k.length - 1];
      legend.push({ label: `Stoch ${kp}`, color: "#8b5cf6", value: last });
    } else if (inst.id === "macd") {
      const fast = Math.max(2, Math.min(100, +p.rapida || 12));
      const slow = Math.max(fast + 1, Math.min(200, +p.lenta || 26));
      const sig = Math.max(2, Math.min(50, +p.senal || 9));
      const e1 = emaArr(closes, fast), e2 = emaArr(closes, slow);
      const macd = e1.map((v, i) => v == null || e2[i] == null ? null : v - e2[i]);
      const signal = emaArr(macd.map((v) => v ?? 0), sig).map((v, i) => macd[i] == null ? null : v);
      const hist = macd.map((v, i) => v == null || signal[i] == null ? null : v - signal[i]);
      const hs = this.chart.addSeries(this.LC.HistogramSeries, {
        priceLineVisible: false, lastValueVisible: false, priceFormat: { type: "price", precision: 3, minMove: 0.001 }
      }, paneIndex);
      this.series.push(hs);
      const hdata = [];
      for (let i = 0; i < hist.length; i++) if (hist[i] != null) hdata.push({ time: times[i], value: +hist[i].toFixed(3), color: hist[i] >= 0 ? "rgba(12,155,98,.55)" : "rgba(229,72,77,.5)" });
      hs.setData(hdata);
      addLine(macd, { color: "#0ea5e9", width: 1.5 });
      addLine(signal, { color: "#f59e0b", width: 1.2 });
      last = macd[macd.length - 1];
      legend.push({ label: "MACD", color: "#0ea5e9", value: last });
    } else if (inst.id === "atr") {
      const period = Math.max(2, Math.min(100, +p.periodo || 14));
      const vals = atrArr(candles, period);
      addLine(vals, { color, width: 1.6 });
      last = vals[vals.length - 1];
      legend.push({ label: `ATR ${period}`, color, value: last });
    }

    if (paneIndex > 0) {
      try {
        const pane = this.chart.panes()[paneIndex];
        pane?.priceScale("right")?.applyOptions({ borderVisible: false, scaleMargins: { top: 0.18, bottom: 0.16 } });
      } catch {}
    }
  }
}
