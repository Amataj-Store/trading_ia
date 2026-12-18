const NY_TZ = "America/New_York";

function authToken() {
  try { return localStorage.getItem("orodesk.token") || null; } catch { return null; }
}

function withAuthHeaders(headers) {
  const t = authToken();
  const out = { ...(headers || {}) };
  if (t) out.Authorization = `Bearer ${t}`;
  return out;
}

// Cualquier 401 en /api significa que la sesión ya no vale: se borra el token,
// se avisa a app.js y este vuelve a la portada. El backend exige JWT en /api/*.
function unauthorized() {
  try { localStorage.removeItem("orodesk.token"); } catch {}
  try { window.dispatchEvent(new Event("orodesk:unauthorized")); } catch {}
}

export async function getJSON(url, opts = {}) {
  const { headers, ...rest } = opts;
  const r = await fetch(url, { cache: "no-store", ...rest, headers: withAuthHeaders(headers) });
  if (r.status === 401) {
    unauthorized();
    throw new Error("401 unauthorized");
  }
  if (!r.ok) {
    let detail = "";
    try { detail = (await r.text()).slice(0, 200); } catch {}
    throw new Error(`${r.status} ${detail}`);
  }
  return r.json();
}

const nf2 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nf0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
let _priceDigits = 2;
export function setPriceDigits(d) {
  const n = Number(d);
  _priceDigits = Number.isFinite(n) && n >= 0 && n <= 8 ? n : 2;
}

export function fmtPrice(v, d = null) {
  if (v === null || v === undefined || Number.isNaN(+v)) return "—";
  const nd = d === null || d === undefined ? _priceDigits : d;
  return nd === 0 ? nf0.format(+v) : (+v).toLocaleString("en-US", { minimumFractionDigits: nd, maximumFractionDigits: nd });
}
export function fmtSigned(v, d = null) {
  if (v === null || v === undefined || Number.isNaN(+v)) return "—";
  const nd = d === null || d === undefined ? _priceDigits : d;
  const s = (+v).toLocaleString("en-US", { minimumFractionDigits: nd, maximumFractionDigits: nd });
  return (+v >= 0 ? "+" : "") + s;
}
export function fmtPct(v, d = 2) {
  if (v === null || v === undefined || Number.isNaN(+v)) return "—";
  return `${(+v >= 0 ? "+" : "")}${(+v).toFixed(d)} %`;
}
export function fmtCompact(v) {
  if (v === null || v === undefined) return "—";
  const n = +v;
  if (Math.abs(n) >= 1e9) return (n / 1e9).toFixed(1) + "B";
  if (Math.abs(n) >= 1e6) return (n / 1e6).toFixed(1) + "M";
  if (Math.abs(n) >= 1e3) return (n / 1e3).toFixed(1) + "k";
  return String(Math.round(n));
}

const dateFmtCache = {};
function dtf(opts) {
  const key = JSON.stringify(opts);
  return dateFmtCache[key] || (dateFmtCache[key] = new Intl.DateTimeFormat("en-US", { timeZone: NY_TZ, ...opts }));
}

export function nyParts(ms) {
  const p = dtf({ year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }).formatToParts(new Date(ms));
  const o = {};
  for (const x of p) if (x.type !== "literal") o[x.type] = x.value;
  return { y: +o.year, m: +o.month, d: +o.day, h: +o.hour, min: +o.minute, s: +o.second };
}

export function nyTime(ts, withSeconds = false) {
  if (!ts) return "—";
  return dtf({ hour: "2-digit", minute: "2-digit", ...(withSeconds ? { second: "2-digit" } : {}), hourCycle: "h23" }).format(new Date(ts * 1000));
}
export function nyDateTime(ts) {
  if (!ts) return "—";
  return dtf({ day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(ts * 1000));
}
export function nyDate(ts) {
  if (!ts) return "—";
  return dtf({ day: "2-digit", month: "short" }).format(new Date(ts * 1000));
}
export function chartTick(ts, tf) {
  if (!ts) return "";
  if (tf === "1d") return dtf({ day: "2-digit", month: "short" }).format(new Date(ts * 1000));
  return dtf({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(ts * 1000));
}
export function chartCrosshair(ts) {
  return dtf({ day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(ts * 1000));
}

export function nyInputNow(offsetMs = 0) {
  const p = nyParts(Date.now() + offsetMs);
  return `${p.y}-${String(p.m).padStart(2, "0")}-${String(p.d).padStart(2, "0")}T${String(p.h).padStart(2, "0")}:${String(p.min).padStart(2, "0")}`;
}

export function nyLocalToEpoch(value) {
  if (!value) return Math.floor(Date.now() / 1000);
  const [date, time] = value.split("T");
  const [y, m, d] = date.split("-").map(Number);
  const [hh, mm] = (time || "00:00").split(":").map(Number);
  const targetAsUTC = Date.UTC(y, m - 1, d, hh, mm, 0);
  let guess = targetAsUTC;
  for (let i = 0; i < 3; i++) {
    const p = nyParts(guess);
    const wall = Date.UTC(p.y, p.m - 1, p.d, p.h, p.min, p.s);
    const off = wall - guess;
    const next = targetAsUTC - off;
    if (Math.abs(next - guess) < 1000) { guess = next; break; }
    guess = next;
  }
  return Math.floor(guess / 1000);
}

export function nowEpoch() { return Math.floor(Date.now() / 1000); }

export function timeAgo(ts) {
  if (!ts) return "";
  const s = Math.max(0, nowEpoch() - ts);
  if (s < 60) return `hace ${s}s`;
  if (s < 3600) return `hace ${Math.floor(s / 60)} min`;
  if (s < 86400) return `hace ${Math.floor(s / 3600)} h`;
  return `hace ${Math.floor(s / 86400)} d`;
}

export function loadLS(key, fallback) {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : JSON.parse(v);
  } catch { return fallback; }
}
export function saveLS(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch {}
}
function currentSymbol() {
  return loadLS("orodesk.symbol", "XAUUSD");
}

export function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

export class LiveFeed {
  constructor(onTick, onStatus, getQuery = null) {
    this.onTick = onTick;
    this.onStatus = onStatus;
    // getQuery permite pasar símbolo y TF actuales en cada conexión.
    this.getQuery = getQuery || (() => `symbol=${currentSymbol()}`);
    this.ws = null;
    this.timer = null;
    this.poll = null;
    this.stopped = false;
    this.retry = 0;
    this.authenticated = false;
  }
  connect() {
    if (this.stopped) return;
    if (this.ws && (this.ws.readyState === 0 || this.ws.readyState === 1)) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    try {
      this.ws = new WebSocket(`${proto}://${location.host}/ws?${this.getQuery()}`);
    } catch { this.schedule(); return; }
    this.ws.onopen = () => {
      this.retry = 0;
      this.clearPoll();
      // El token viaja como primer mensaje del socket, nunca en la URL.
      try {
        this.ws.send(JSON.stringify({ type: "auth", token: authToken() }));
      } catch {}
    };
    this.ws.onmessage = (ev) => {
      try { this.onTick?.(JSON.parse(ev.data)); } catch {}
      // El primer tick confirma que el servidor aceptó el token.
      if (!this.authenticated) {
        this.authenticated = true;
        this.onStatus?.("on");
      }
    };
    this.ws.onclose = () => {
      this.authenticated = false;
      this.onStatus?.("off");
      this.schedule();
    };
    this.ws.onerror = () => {
      try { this.ws.close(); } catch {}
    };
  }
  schedule() {
    if (this.stopped) return;
    clearTimeout(this.timer);
    const wait = Math.min(8000, 800 + this.retry * 700);
    this.retry++;
    this.startPoll();
    this.timer = setTimeout(() => this.connect(), wait);
  }
  startPoll() {
    if (this.poll) return;
    this.poll = setInterval(async () => {
      try {
        const q = await getJSON(`/api/quote?${this.getQuery()}`);
        this.onTick?.({ type: "tick", quote: q, bar: null, polled: true });
      } catch {}
    }, 4000);
  }
  clearPoll() {
    if (this.poll) { clearInterval(this.poll); this.poll = null; }
  }
  stop() {
    this.stopped = true;
    this.authenticated = false;
    clearTimeout(this.timer);
    this.clearPoll();
    try { this.ws?.close(); } catch {}
  }
  // Reconexión limpia al cambiar de símbolo o temporalidad.
  // (stop() a secas dejaba stopped=true y connect() era un no-op: el feed
  // moría hasta recargar la página.)
  reconnect() {
    this.stop();
    this.stopped = false;
    this.retry = 0;
    this.authenticated = false;
    this.connect();
  }
}
