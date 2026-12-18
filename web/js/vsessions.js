/* Sesiones visuales del gráfico (hora Nueva York, configurables).
 *
 * Todo se calcula en hora de pared de Nueva York con America/New_York, así que
 * cuando NY pase de UTC-5 (invierno) a UTC-4 (verano) las franjas se mueven
 * solas: el usuario sigue escribiendo "02:00" y son las 02:00 de NY.
 */
import { nyParts, nyLocalToEpoch } from "./api.js?v=20261218-40";

export const VSESSIONS_LS = "orodesk.vsessions";
export const VSESSIONS_VERSION = 1;

export const DEFAULT_VSESSIONS = Object.freeze({
  version: VSESSIONS_VERSION,
  overlaps: true,
  items: Object.freeze([
    Object.freeze({ key: "asia", name: "Asia", start: "20:00", end: "03:00", color: "#0b7a6b" }),
    Object.freeze({ key: "londres", name: "Londres", start: "02:00", end: "08:00", color: "#2447b8" }),
    Object.freeze({ key: "ny_pre", name: "NY pre", start: "07:00", end: "09:30", color: "#7b1fa2" }),
    Object.freeze({ key: "ny_am", name: "NY apertura", start: "09:30", end: "16:00", color: "#d96c00" })
  ])
});

const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;
const HEX_RE = /^#[0-9a-f]{6}$/;
const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

const pad = (n) => String(n).padStart(2, "0");

/* ---------------------------------------------------------------- color */
export function hexToRgb(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || ""));
  if (!m) return [122, 31, 224];
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function rgbToHex(rgb) {
  const [r, g, b] = (rgb || [0, 0, 0]).map((v) => Math.max(0, Math.min(255, Math.round(+v || 0))));
  return "#" + [r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("");
}

export function mixRgb(list) {
  const arr = (list || []).filter(Boolean);
  if (!arr.length) return [122, 31, 224];
  const sum = [0, 0, 0];
  for (const c of arr) {
    const rgb = Array.isArray(c) ? c : hexToRgb(c);
    sum[0] += rgb[0]; sum[1] += rgb[1]; sum[2] += rgb[2];
  }
  return sum.map((v) => Math.round(v / arr.length));
}

export function darkenRgb(rgb, factor = 0.2) {
  const f = Math.max(0, Math.min(0.9, +factor || 0));
  return (rgb || [0, 0, 0]).map((v) => Math.round(v * (1 - f)));
}

export function rgbCss(rgb) {
  const [r, g, b] = (rgb || [0, 0, 0]).map((v) => Math.max(0, Math.min(255, Math.round(+v || 0))));
  return `rgb(${r},${g},${b})`;
}

export function rgbaCss(rgb, alpha = 1) {
  const [r, g, b] = (rgb || [0, 0, 0]).map((v) => Math.max(0, Math.min(255, Math.round(+v || 0))));
  return `rgba(${r},${g},${b},${alpha})`;
}

/* ---------------------------------------------------------------- tiempo */
export function parseHHMM(s) {
  if (!TIME_RE.test(String(s || ""))) return null;
  const [h, m] = String(s).split(":").map(Number);
  return h * 60 + m;
}

export function fmtHHMM(min) {
  const v = ((Math.round(+min || 0) % 1440) + 1440) % 1440;
  return `${pad(Math.floor(v / 60))}:${pad(v % 60)}`;
}

export function shortHHMM(s) {
  const m = parseHHMM(s);
  if (m == null) return String(s || "");
  const hh = pad(Math.floor(m / 60));
  const mm = m % 60;
  return mm ? `${hh}:${pad(mm)}` : hh;
}

/* ---------------------------------------------------------------- config */
function cloneDefaults() {
  return {
    version: VSESSIONS_VERSION,
    overlaps: true,
    items: DEFAULT_VSESSIONS.items.map((it) => ({ ...it }))
  };
}

export function normalizeVSessions(raw) {
  const out = cloneDefaults();
  if (!raw || typeof raw !== "object") return out;
  out.overlaps = raw.overlaps !== false;
  const src = Array.isArray(raw.items) ? raw.items : [];
  out.items = DEFAULT_VSESSIONS.items.map((def) => {
    const s = src.find((x) => x && x.key === def.key) || {};
    const name = String(s.name ?? def.name).replace(/\s+/g, " ").trim().slice(0, 22) || def.name;
    let start = TIME_RE.test(String(s.start || "")) ? s.start : def.start;
    let end = TIME_RE.test(String(s.end || "")) ? s.end : def.end;
    const color = HEX_RE.test(String(s.color || "").toLowerCase()) ? String(s.color).toLowerCase() : def.color;
    if (start === end) { start = def.start; end = def.end; }
    return { key: def.key, name, start, end, color };
  });
  return out;
}

export function loadVSessions() {
  try {
    const raw = JSON.parse(localStorage.getItem(VSESSIONS_LS) || "null");
    return normalizeVSessions(raw);
  } catch {
    return normalizeVSessions(null);
  }
}

export function saveVSessions(cfg) {
  const clean = normalizeVSessions(cfg);
  try { localStorage.setItem(VSESSIONS_LS, JSON.stringify(clean)); } catch {}
  return clean;
}

function addDays(date, n) {
  const t = new Date(Date.UTC(date.y, date.m - 1, date.d + n));
  return { y: t.getUTCFullYear(), m: t.getUTCMonth() + 1, d: t.getUTCDate() };
}

/* ---------------------------------------------------------------- fecha NY */
function nthSunday(y, month, n) {
  const firstDow = new Date(Date.UTC(y, month - 1, 1)).getUTCDay();
  const day = 1 + ((7 - firstDow) % 7) + (n - 1) * 7;
  return new Date(Date.UTC(y, month - 1, day));
}

const _dstCache = new Map();
// Transición de EE. UU. desde 2007: 2.º domingo de marzo 02:00 y 1.er domingo de noviembre 02:00.
function nyDstInfo(y) {
  let info = _dstCache.get(y);
  if (!info) {
    const start = nthSunday(y, 3, 2);
    const end = nthSunday(y, 11, 1);
    info = {
      startDay: start.getUTCDate(),
      endDay: end.getUTCDate(),
      startWallSec: Date.UTC(y, 2, start.getUTCDate(), 2, 0, 0) / 1000,
      endWallSec: Date.UTC(y, 10, end.getUTCDate(), 2, 0, 0) / 1000
    };
    _dstCache.set(y, info);
  }
  return info;
}

/* Hora de pared de NY -> epoch UTC. Cálculo aritmético para 2007+ (rápido para
 * rangos largos); en los saltos de DST y años antiguos cae al helper exacto. */
function nyEpochMinutes(date, minutes) {
  const m = ((Math.round(minutes) % 1440) + 1440) % 1440;
  const hh = Math.floor(m / 60), mm = m % 60;
  const stamp = `${date.y}-${pad(date.m)}-${pad(date.d)}T${pad(hh)}:${pad(mm)}`;
  if (date.y >= 2007) {
    const wallSec = Date.UTC(date.y, date.m - 1, date.d, hh, mm, 0) / 1000;
    const info = nyDstInfo(date.y);
    const inDst = wallSec >= info.startWallSec && wallSec < info.endWallSec;
    const gap = date.m === 3 && date.d === info.startDay && hh === 2; // 02:00-02:59 no existe
    const ambiguous = date.m === 11 && date.d === info.endDay && hh === 1; // 01:00-01:59 se repite
    if (!gap && !ambiguous) return wallSec + (inDst ? 4 : 5) * 3600;
  }
  return nyLocalToEpoch(stamp);
}

function nyMinutesAt(epochSec) {
  const p = nyParts(epochSec * 1000);
  return p.h * 60 + p.min;
}

/* ---------------------------------------------------------------- solapes */
function dayPieces(start, end) {
  const s = parseHHMM(start), e = parseHHMM(end);
  if (s == null || e == null || s === e) return [];
  if (e > s) return [[s, e]];
  return [[s, 1440], [0, e]];
}

/* Solapes teóricos de un día (independiente de la fecha) para la vista previa. */
export function overlapWindows(rawCfg) {
  const cfg = normalizeVSessions(rawCfg);
  const items = cfg.items.map((it) => ({ ...it, rgb: hexToRgb(it.color), pieces: dayPieces(it.start, it.end) }));
  const out = [];
  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) {
      for (const p of items[i].pieces) {
        for (const q of items[j].pieces) {
          const from = Math.max(p[0], q[0]), to = Math.min(p[1], q[1]);
          if (to > from) {
            const rgb = mixRgb([items[i].rgb, items[j].rgb]).map((v) => Math.round(v * 0.84));
            out.push({
              keys: [items[i].key, items[j].key],
              name: `${items[i].name} + ${items[j].name}`,
              from, to,
              hours: `${fmtHHMM(from)}\u2013${fmtHHMM(to)}`,
              rgb, color: rgbToHex(rgb)
            });
          }
        }
      }
    }
  }
  out.sort((a, b) => a.from - b.from || a.to - b.to);
  return out;
}

/* ---------------------------------------------------------------- bandas */
const _segCache = new Map();

function buildSegments(cfg, today, daysBack, daysAhead) {
  const ck = `${JSON.stringify(cfg)}|${today.y}-${today.m}-${today.d}|${daysBack}|${daysAhead}`;
  const hit = _segCache.get(ck);
  if (hit) return hit;
  const intervals = [];

  cfg.items.forEach((it, order) => {
    const sMin = parseHHMM(it.start), eMin = parseHHMM(it.end);
    if (sMin == null || eMin == null || sMin === eMin) return;
    const rgb = hexToRgb(it.color);
    for (let d = -daysBack - 1; d <= daysAhead + 1; d++) {
      const date = addDays(today, d);
      const start = nyEpochMinutes(date, sMin);
      const end = eMin > sMin ? nyEpochMinutes(date, eMin) : nyEpochMinutes(addDays(date, 1), eMin);
      if (end <= start) continue;
      intervals.push({ key: it.key, name: it.name, order, start, end, rgb });
    }
  });

  const times = new Map();
  const touch = (t) => {
    let ev = times.get(t);
    if (!ev) { ev = { starts: [], ends: [] }; times.set(t, ev); }
    return ev;
  };
  for (const iv of intervals) {
    touch(iv.start).starts.push(iv);
    touch(iv.end).ends.push(iv);
  }
  const sorted = [...times.keys()].sort((a, b) => a - b);
  const active = new Set();
  const rawSegs = [];
  let prev = null;
  for (const t of sorted) {
    if (prev != null && t > prev && active.size) {
      rawSegs.push({ start: prev, end: t, parts: [...active].sort((a, b) => a.order - b.order) });
    }
    const ev = times.get(t);
    for (const iv of ev.ends) active.delete(iv);
    for (const iv of ev.starts) active.add(iv);
    prev = t;
  }

  const merged = [];
  for (const seg of rawSegs) {
    const parts = cfg.overlaps === false ? [seg.parts[0]] : seg.parts;
    const key = parts.length === 1 ? parts[0].key : parts.map((p) => p.key).join("+");
    const name = parts.length === 1 ? parts[0].name : parts.map((p) => p.name).join(" + ");
    const mixed = mixRgb(parts.map((p) => p.rgb));
    const rgb = parts.length > 1 ? darkenRgb(mixed, 0.16) : mixed;
    const overlap = parts.length > 1;
    const last = merged[merged.length - 1];
    if (last && last.key === key && last.overlap === overlap && last.end === seg.start) {
      last.end = seg.end;
      continue;
    }
    merged.push({
      key, name, start: seg.start, end: seg.end,
      parts: parts.map((p) => p.key), rgb, overlap
    });
  }

  const segs = merged.map((b) => ({
    ...b,
    color: rgbToHex(b.rgb),
    textColor: rgbToHex(darkenRgb(b.rgb, b.overlap ? 0.24 : 0.3)),
    hours: `${fmtHHMM(nyMinutesAt(b.start))}\u2013${fmtHHMM(nyMinutesAt(b.end))}`
  }));
  if (_segCache.size > 24) _segCache.clear();
  _segCache.set(ck, segs);
  return segs;
}

/* Devuelve las franjas visuales alrededor de ahora (con solapes combinados y
 * etiquetas tipo "Asia + Londres"). Si overlaps=false, cada tramo usa solo la
 * primera sesión activa (sin mezclar). El barrido se cachea por día/rango. */
export function buildVisualBands(rawCfg, nowMs = Date.now(), { daysBack = 31, daysAhead = 1 } = {}) {
  const cfg = normalizeVSessions(rawCfg);
  const back = Math.max(0, Math.floor(+daysBack || 0));
  const ahead = Math.max(0, Math.floor(+daysAhead || 0));
  const nowSec = Math.floor(nowMs / 1000);
  const p0 = nyParts(nowMs);
  const today = { y: p0.y, m: p0.m, d: p0.d };
  const segs = buildSegments(cfg, today, back, ahead);
  const minStart = nowSec - back * 86400 - 86400;
  const maxEnd = nowSec + ahead * 86400 + 86400;
  const out = [];
  for (const b of segs) {
    if (b.end <= minStart || b.start >= maxEnd) continue;
    out.push({ ...b, active: b.start <= nowSec && nowSec < b.end });
  }
  return out;
}

/* Duración máxima (segundos) de una sesión configurada; sirve para no generar
 * franjas cuando la vista está tan comprimida que ninguna sería visible. */
export function maxSessionSeconds(rawCfg) {
  const cfg = normalizeVSessions(rawCfg);
  let maxMin = 0;
  for (const it of cfg.items) {
    const s = parseHHMM(it.start), e = parseHHMM(it.end);
    if (s == null || e == null || s === e) continue;
    const mins = e > s ? e - s : 1440 - s + e;
    if (mins > maxMin) maxMin = mins;
  }
  return maxMin * 60;
}

export function currentVisualPhase(rawCfg, nowMs = Date.now()) {
  const nowSec = Math.floor(nowMs / 1000);
  const bands = buildVisualBands(rawCfg, nowMs, { daysBack: 0, daysAhead: 0 });
  const seg = bands.find((b) => b.start <= nowSec && nowSec < b.end);
  if (!seg) return null;
  return { ...seg, remaining_min: Math.max(0, Math.floor((seg.end - nowSec) / 60)) };
}

export function nextVisualPhase(rawCfg, nowMs = Date.now()) {
  const nowSec = Math.floor(nowMs / 1000);
  const bands = buildVisualBands(rawCfg, nowMs, { daysBack: 0, daysAhead: 2 });
  const seg = bands.find((b) => b.start > nowSec);
  if (!seg) return null;
  return { ...seg, minutes: Math.max(0, Math.floor((seg.start - nowSec) / 60)) };
}

export function scheduleSummary(rawCfg) {
  const cfg = normalizeVSessions(rawCfg);
  return cfg.items.map((it) => `${it.name} ${shortHHMM(it.start)}\u2013${shortHHMM(it.end)}`).join(" \u00b7 ");
}

/* ---------------------------------------------------------------- reloj NY / DST */
export function nyUtcOffsetHours(nowMs = Date.now()) {
  const base = Math.floor(nowMs / 1000) * 1000;
  const p = nyParts(base);
  const asUTC = Date.UTC(p.y, p.m - 1, p.d, p.h, p.min, p.s);
  return Math.round((asUTC - base) / 3600000);
}

export function nyOffsetLabel(offset = nyUtcOffsetHours()) {
  return `UTC${offset < 0 ? "-" : "+"}${Math.abs(offset)}`;
}

export function nextNyDstChange(nowMs = Date.now()) {
  const cur = nyUtcOffsetHours(nowMs);
  for (let i = 1; i <= 370; i++) {
    const ms = nowMs + i * 86400000;
    const off = nyUtcOffsetHours(ms);
    if (off !== cur) {
      const p = nyParts(ms);
      return {
        at: Math.floor(ms / 1000),
        dateLabel: `${p.d} ${MONTHS[p.m - 1]} ${p.y}`,
        fromOffset: cur,
        toOffset: off
      };
    }
  }
  return null;
}

export function describeNyClock(nowMs = Date.now()) {
  const off = nyUtcOffsetHours(nowMs);
  const kind = off === -5 ? "invierno" : off === -4 ? "verano" : "local";
  const ch = nextNyDstChange(nowMs);
  const tail = ch ? ` \u00b7 pr\u00f3ximo cambio a ${nyOffsetLabel(ch.toOffset)}: ${ch.dateLabel}` : "";
  return `Hora NY ${nyOffsetLabel(off)} (${kind})${tail}`;
}
