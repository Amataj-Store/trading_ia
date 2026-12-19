# Known Issues - OroDesk

## Deudas técnicas documentadas

### 1. R medio real (R:R) — Bloquea P3

**Estado**: Pendiente  
**Prioridad**: Alta (bloquea calibración de pesos en P3)  
**Descripción**: El `R_medio` reportado por `mide_analista.py` es `win_rate - loss_rate`, no el R:R real de los trades. El `resolver()` devuelve `±1.0` para ganada/perdida, sin tener en cuenta que un trade con TP a 2R y SL a 1R gana +2R, no +1R.

**Impacto**: No podemos concluir si el edge real sobrevive al spread variable. El R medio positivo solo refleja el win rate, no la ganancia/pérdida real en términos de riesgo.

**Fix pendiente**: Modificar `resolver()` para que devuelva el R:R real:
```python
if resultado == "ganada":
    r_real = (target - entry) / (entry - invalid) if is_long else (entry - target) / (invalid - entry)
elif resultado == "perdida":
    r_real = -1.0
else:
    r_real = 0.0
```

**Tickets**: P3 (calibración de pesos)

---

### 2. Gaps de apertura — Bloquea P1/P2

**Estado**: Pendiente  
**Prioridad**: Media (afecta precisión de pérdidas en gaps)  
**Descripción**: El `resolver()` no trata gaps de apertura. Si el precio abre con gap por encima del SL (para long), el código asume fill al SL, no al open con gap. Esto subestima las pérdidas en gaps significativos (domingo noche, noticias CPI/FOMC/NFP).

**Impacto**: El R medio podría estar subestimando las pérdidas reales en casos de gaps.

**Fix pendiente**: Modificar `resolver()` para usar `min(invalid, open[j])` para long cuando hay gap:
```python
if toca_stop:
    # Si hay gap, el fill es al open, no al SL
    fill_price = min(invalid, open[j]) if is_long else max(invalid, open[j])
    r_real = (fill_price - entry) / (entry - invalid) if is_long else (entry - fill_price) / (invalid - entry)
    return ("perdida", r_real, j - j0)
```

**Tickets**: P1.3 o P2

---

### 3. Deriva del dataset en `cargar()` — Resuelto con snapshot congelado

**Estado**: Resuelto (2026-12-19): snapshot congelado + hash verificado  
**Descripción**: Las mediciones no eran reproducibles entre ejecuciones. El mismo código y la misma ventana (`2025-12-23 → 2026-12-18`, 69,568 velas M5, paso 8) dieron:
- `medicion.txt`: 839 trades
- `run1.txt` / `run2.txt`: 792 trades, 68.8% ganadas, R medio 0.376 (deterministas entre sí)
- `medicion_actual.txt`: 838 trades, 69.3% ganadas, R medio 0.387
- verificación 2026-12-19: 785 trades, 67.6% ganadas, R medio 0.353

**Causa raíz**: `cargar()` en `scripts/mide_analista.py` hacía `pd.concat` del `.pkl` histórico con `MarketData(symbol="XAUUSD").recent` (velas M5 reales de MT5; ~99,999 velas que terminan en la última vela viva). El `.pkl` termina el 2025-12-31 y la ventana de 12 meses se llena casi por completo con ese `recent` dinámico. Al cambiar el snapshot cambian los trades y las cascadas de `busy_until`.

**Fix aplicado**:
- `python scripts/mide_analista.py --congelar` guarda `MarketData.recent` en `data/m5_recent_snapshot.pkl.gz` (99,999 velas, `2025-07-21 11:25 → 2026-12-18 21:50 UTC`, sha256 `54e4cbfc2e27…`) y `data/m5_recent_snapshot.json` (sha256 del snapshot y del PKL).
- `cargar()` carga el snapshot y valida ambos sha256; si no existe, avisa por stderr y cae a MT5 en vivo (medición no reproducible).
- `HISTORIAL` y `data/last_measurement.json` regenerados a 785 trades con el snapshot (incluyen `htf` y `dataset` con hashes).
- Tests: `tests/test_p1_htf.py::test_snapshot_congelado_coincide_metadata_y_carga_es_reproducible` y `tests/test_p1_historial_update.py`.
- Evidencia: con el snapshot, dos ejecuciones consecutivas dan 785 trades / 67.6% / R 0.353 (sin HTF) y 785 / 67.6% / 0.353 (HTF convención A; solo cambia `tradeable`: 710→625).

**Nota**: `data/` está en `.gitignore`; el snapshot y `last_measurement.json` son locales. En otro clon hay que copiarlos o ejecutar `--congelar` con acceso a MT5 para reproducir.

---

### 4. HTF: verificación de "filtra las mejores operaciones" — Refutado en snapshot congelado

**Estado**: Verificado (2026-12-19), sin bug de signo/penalización/pesos/look-ahead  
**Contexto**: La comparación 838 (sin HTF) → 792 (con HTF) que sugería que HTF filtraba trades con ~81% de win rate provenía de dos ejecuciones con snapshots vivos distintos (ver punto 3), no de un A/B pareado. Sobre el snapshot congelado, el A/B pareado da:

| Subconjunto `tradeable` | Trades | Wins | Win % | R medio | R total |
|---|---:|---:|---:|---:|---:|
| Sin HTF | 710 | 478 | 67.32 | 0.3470 | 246.39 |
| Con HTF (convención A) | 625 | 428 | 68.48 | 0.3702 | 231.39 |
| Eliminados por HTF | 111 | 68 | 61.26 | 0.2252 | 25.00 |
| Añadidos por HTF | 26 | 18 | 69.23 | 0.3846 | 10.00 |
| Intactos en ambos | 599 | 410 | 68.45 | 0.3696 | 221.39 |

- Todos los planes (`785` trades, 67.64%, R 0.3534) son idénticos con y sin HTF (`decision_diffs=0`): HTF solo afecta confianza/`tradeable`.
- HTF elimina trades con **peor** win rate (61.26% vs 68.45% de los intactos) y peor R medio (0.225 vs 0.370). No filtra las mejores operaciones; la hipótesis nace del drift de datos. El coste es −15 R total en `tradeable` (pierde 25 R en 111 eliminados y gana 10 R en 26 añadidos): es una decisión de umbral/calibración para P1.2/P3, no un bug.
- **Causalidad de `compute_smc`**: escanea hasta el final del frame recibido (`_zone_status`, `_find_pivots`, `swings`, FVG). El backtest trunca en la vela actual (`w = df.iloc[i - WARMUP:i + 1]`) y el HTF en `bars.iloc[inicio:n_cerradas]` con velas cerradas `close_time <= decision_time`. Test: multiplicar por 10 todo el futuro no cambia ni la ventana truncada ni el HTF; sobre el frame completo sin truncar sí cambia (documentado en `tests/test_p1_htf_sintetico.py`).
- **Hipótesis 1-3 verificadas con tests sintéticos** (`tests/test_p1_htf_sintetico.py`): serie alcista → `compute_smc.bias` "alcista"→`_side_of` "long" (bajista → "short"); `build_analyst` sube confianza con HTF "a favor" y la baja con "en contra" (`confianza a favor > mixto > en contra`, mismos entry/invalid/target); votos 15m:1, 1h:2, 4h:2 con umbral ±2.
- Evidencia: `python -m pytest tests -q` → 37 passed.

**Límite de la métrica**: el "R total" de la tabla es en unidades de `2·WR − 1`, no R real (ver punto 1). El signo económico real de HTF depende de los R:R reales de los 111 eliminados, que hoy no se miden. Decisión HTF diferida a P3 (ver punto 5).

---

### 5. Decisión HTF — Diferida a P3 (pendiente de R:R real)

**Estado**: Abierto; HTF se mantiene activado tal cual (no se revierte)  
**Decisión**: La decisión "HTF se queda / se va" no se puede tomar con la métrica actual. Posponer a P3, cuando `resolver()` devuelva R:R real.

Observación para P3:
- Con la métrica actual (`2·WR − 1`), HTF mejora la calidad media de `tradeable` (+1.16 pp de WR, +0.023 R medio) pero reduce el total (−15 unidades: −25 en 111 eliminados, +10 en 26 añadidos).
- El signo económico real depende de los R:R de los 111 eliminados (WR 61.26%) y de los 26 añadidos (WR 69.23%), no medidos todavía:
  - Si los eliminados tienen R:R alto (p. ej. 2:1), con 61% WR su expectativa real es positiva (~0.83R/trade) y HTF estaría descartando trades rentables.
  - Si tienen R:R bajo (p. ej. 0.5:1), su expectativa real es negativa (~−0.08R/trade) y HTF estaría evitando pérdidas.
- Re-evaluar cuando P3 tenga `resolver()` con R:R real y el mismo A/B pareado sobre el snapshot congelado.

---

### 6. Baseline canónico de medición — Snapshot congelado (785 trades)

**Estado**: Fijado (2026-12-19)  
**Decisión**: El baseline canónico para P1, P2 y P3 es el snapshot congelado `data/m5_recent_snapshot.pkl.gz` (sha256 `54e4cbfc2e27…`), ventana `2025-12-23 → 2026-12-18`, paso 8, **785 trades** (67.64% WR, R medio 0.3534 en unidades `2·WR−1`):
- Sin HTF: 785 trades, `tradeable` 710 (67.32% WR, R medio 0.3470, R total 246.39).
- Con HTF convención A: 785 trades, `tradeable` 625 (68.48% WR, R medio 0.3702, R total 231.39).

**Nota sobre P0**: el baseline de P0 (838 trades) corresponde a un snapshot vivo anterior y distinto; queda como referencia histórica. **No comparar contra 838** en P1/P2/P3: toda comparación debe ser pareada sobre el mismo snapshot congelado (mismo `df`). El `HISTORIAL` y `data/last_measurement.json` vigentes ya están en 785.

---

### 7. P1.2 — Scoring de confluencia con umbral mínimo de factores

**Estado**: Implementado y calibrado sobre el snapshot congelado (2026-12-19)  
**Decisión**: `tradeable` exige ahora al menos `MIN_FACTORES = 4` de los 8 factores binarios de la lista cerrada en `engine/analyst.py` (`FACTORES_CONFLUENCIA`), además de las condiciones base (setup validado, spread OK, R:R ≥ 1, extensión ≤ 2.2 ATR, confianza ≥ 58). No cambia entradas, stops, objetivos ni confianza; solo `tradeable`/`state`/avisos.

Factores (definiciones):
- `estructura_alineada`: bias fuerte ("alcista"/"bajista") y `structure` `HH/HL` (long) o `LH/LL` (short).
- `ob_fresco`: OB en dirección con `status == "fresca"` a ≤ 2 ATR del precio.
- `fvg_abierto`: FVG en dirección no mitigado a ≤ 2 ATR del precio.
- `liquidez_barrida`: barrido fresco (≤ 4 h) en dirección de la señal.
- `momentum_rsi`: `smc.rsi` (RSI14 de Wilder, causal, nuevo en `engine/smc.py`) ≥ 55 long / ≤ 45 short.
- `atr_favorable`: `spread / atr ≤ 0.06` (volatilidad suficiente frente al spread).
- `htf_a_favor`: alineación HTF "a favor".
- `sesion_activa`: sesión Londres o NY activa (contexto; no restringe que el analista responda fuera de ventana).

Calibración (A/B pareado sobre los mismos 785 trades, HTF convención A, `tradeable` base = 625; métrica actual `2·WR−1`):

| Umbral N | Trades | WR | R medio | R total | 1ª mitad WR | 2ª mitad WR |
|---:|---:|---:|---:|---:|---:|---:|
| 0 (base) | 625 | 68.48% | 0.3702 | 231.39 | 68.90% | 68.01% |
| 3 | 624 | 68.59% | 0.3724 | 232.39 | 68.90% | 68.24% |
| **4 (elegido)** | **592** | **69.09%** | **0.3824** | **226.39** | 68.71% | 69.50% |
| 5 | 466 | 68.88% | 0.3785 | 176.39 | 67.74% | 70.18% |
| 6 | 197 | 69.04% | 0.3827 | 75.39 | 67.62% | 70.65% |
| 7 | 25 | 80.00% | 0.6000 | 15.00 | 66.67% | 92.31% |

- Criterio: conservar ≥ 90% de la muestra tradeable base y maximizar WR. N=4 conserva 592/625 (94.7%), elimina 33 trades con ~57.6% WR y sube WR +0.61 pp / R medio +0.0122; pierde 5.00 unidades de R total (métrica falsa, ver punto 1). N=5+ reduce mucho la muestra sin mejorar WR; N=7 es sobreajuste (n=25).
- Caveat de estabilidad: la mejora de WR con N=4 es solo en la 2ª mitad (69.50% vs 68.01%); la 1ª mitad queda levemente peor (68.71% vs 68.90%). No es una mejora contundente; es un umbral conservador.
- Asociación individual (solo `tradeable` base, n=625): `ob_fresco` 36 trades 80.56% WR; `liquidez_barrida` 206 / 71.84% vs 419 / 66.83% OFF; `momentum_rsi` 404 / 70.05% vs 221 / 65.61% OFF; `atr_favorable` 606 / 68.98% vs 19 / 52.63% OFF; `fvg_abierto` 581 / 68.67% vs 44 / 65.91% OFF; `htf_a_favor` 463 / 68.25% vs 162 / 69.14% OFF (neutro en tradeable); `estructura_alineada` 233 / 63.95% vs 392 / 71.17% OFF (asociación negativa, sorprendente); `sesion_activa` 100% en la ventana medida (el backtest solo muestrea Londres/NY).
- Evidencia: `python scripts/mide_analista.py 12 8` → `Global tradeable: 592 trades | ganadas 69.1% | R medio 0.382 | R total 226.39 | confluencia >= 4/8 factores`; `python -m pytest tests -q` → 43 passed (`tests/test_p1_confluencia.py` cubre lista cerrada, conteo, umbral, sesión como contexto y RSI causal).
- `HISTORIAL` no cambia (785): se calcula sobre todos los planes, y P1.2 solo afecta `tradeable`. Pendiente de re-evaluar con R:R real en P3 (punto 1).

---

## Notas de proceso

**Regla**: Un ítem solo es ✅ si el agente puede mostrar:
- **Evidencia** (comando + output, test passing, diff concreto), y
- **Causa raíz** (si es un bug) o **decisión explícita** (si es una limitación aceptada).

Si el agente dice "✅ diagnosticado" pero no puede señalar la línea, es ⚠️. Si dice "✅ cerrado" pero el número no coincide con el informe anterior sin explicar por qué, es ⚠️.