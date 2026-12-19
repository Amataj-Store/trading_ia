# Known Issues - OroDesk

## Deudas técnicas documentadas

### 1. R medio real (R:R) — Resuelto en P1.2.0

**Estado**: Resuelto (2026-12-19) en P1.2.0  
**Descripción**: El `R_medio` reportado por `mide_analista.py` era `2·WR − 1` porque `resolver()` devolvía `±1.0` para ganada/perdida, sin tener en cuenta el R:R real del plan.

**Fix aplicado** (`scripts/mide_analista.py::resolver`):
- `"ganada"` devuelve `abs(target - entry) / (abs(entry - invalid) or 1e-9)` (R:R real; misma fórmula para long y short).
- `"perdida"` sigue `-1.0`; `"cancelada"`/`"expirada"` `0.0`; `"tiempo"` ya devolvía R real a cierre `(close - entry) / riesgo * signo`.
- El signo lo da el resultado (`ganada`/`perdida`), no el valor de R.

**Re-medición sobre el snapshot congelado (785 trades, HTF convención A)**:
- Global (todos los planes): 785 trades, 67.6% ganadas, **R medio real 0.982** (antes 0.353 con `2·WR−1`).
- `tradeable` (592 con `MIN_FACTORES = 3` de 7): 69.1% ganadas, **R medio real 1.044**, R total real 618.07.
- 1ª mitad: 393 trades, 68.7%, R medio +1.000; 2ª mitad: 392 trades, 66.6%, R medio +0.963.
- Por setup (todos los planes; n / WR / R medio real): `Retroceso a FVG` 92 / 70.7% / 1.148; `Barrido + reversión` 231 / 70.6% / 1.050; `Retroceso a FVG (barrido en contra)` 374 / 65.0% / 0.916; `Retroceso a order block (barrido en contra)` 60 / 68.3% / 0.885; `Retroceso a order block` 22 / 68.2% / 0.905; `Retroceso a FVG + desplazamiento` 5 / 60.0% / 0.814; `Retroceso a order block + desplazamiento` 1 / 100% / 2.94.
- `HISTORIAL` regenerado con R real (`engine/update_historial.py` → `engine/estrategias.py`; `data/last_measurement.json` actualizada).
- Tests: `tests/test_p1_rr_real.py` (long 2R, short 2R, 0.5R, pérdida −1.0, tiempo 0.5R long/short, ambos-en-vela pérdida, pendiente que llena y gana 2R, HISTORIAL con R real ponderado ≈ 0.982).

**Nota histórica**: todos los `R_medio` anteriores a P1.2.0 (P0, P1.1 y las tablas A/B de HTF) eran la métrica `2·WR − 1` y **no son comparables** con los R reales actuales. El punto 2 (gaps de apertura) sigue abierto. **Caveat in-sample**: estos R se miden sobre los mismos 785 trades con los que se calcula `validado`; ver punto 8 (circularidad y primer corte OOS).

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

**Límite de la métrica**: la tabla se midió con la métrica antigua `±1.0` (`2·WR−1`). Re-hecho con R:R real en P1.2.3 (punto 5): los 111 eliminados tienen R medio real +0.815 (positivo), los 26 añadidos +0.639 y los 599 intactos +1.036.

---

### 5. Decisión HTF — Mantener activado (re-evaluado con R:R real en P1.2.3)

**Estado**: Decidido (2026-12-19): HTF se mantiene activado (no se revierte); revisar tras OOS P2  
**Decisión**: A/B pareado sobre el snapshot congelado (785 trades, mismos planes/resultados con y sin HTF) con el `resolver()` de R:R real de P1.2.0. La hipótesis "HTF filtra las mejores operaciones" queda refutada en términos económicos: los trades eliminados por HTF tienen R medio real **positivo** (no son perdedores), aunque peor que los intactos. Con el umbral de confluencia N=3/7 el coste total es casi nulo y la calidad media sube ligeramente, por lo que HTF se queda.

Base sin umbral de confluencia (`min_factores=0`):

| Subconjunto `tradeable` | Trades | WR | R medio real | R total real |
|---|---:|---:|---:|---:|
| Sin HTF | 710 | 67.32% | 1.0015 | 711.04 |
| Con HTF (convención A) | 625 | 68.48% | 1.0195 | 637.22 |
| Eliminados por HTF | 111 | 61.26% | 0.8147 | 90.43 |
| Añadidos por HTF | 26 | 69.23% | 0.6387 | 16.61 |
| Intactos en ambos | 599 | 68.45% | 1.0361 | 620.61 |

Con el umbral P1.2.0 N=3/7 (7 factores; sin HTF quedan 6 factores activos posibles):

| Subconjunto `tradeable` | Trades | WR | R medio real | R total real |
|---|---:|---:|---:|---:|
| Sin HTF (N=3/6 ef.) | 604 | 68.38% | 1.0274 | 620.57 |
| Con HTF (N=3/7) | 592 | 69.09% | 1.0440 | 618.07 |
| Eliminados por HTF | 90 | 62.22% | 0.8041 | 72.37 |
| Añadidos por HTF | 78 | 66.67% | 0.8958 | 69.87 |
| Intactos en ambos | 514 | 69.46% | 1.0665 | 548.20 |

- Signo económico: HTF elimina trades con expectativa real **positiva** (+0.815R/trade base; +0.804R con N=3), por debajo de los intactos (1.036 / 1.067). No evita pérdidas: recorta trades rentables pero de calidad inferior a la media.
- Sin umbral el coste es alto: −73.82R totales (−10.4%) a cambio de +0.018R/trade de media (+1.8%) y +1.16 pp de WR. Con N=3/7 el coste casi desaparece: −2.50R totales (−0.4%) con +0.0166R/trade (+1.6%) y +0.71 pp de WR.
- **Decisión**: mantener HTF activado con el filtro de confluencia N=3/7 (efecto total ≈ neutro, calidad media levemente mejor, lista de 7 factores estable para P1.2.2). Revisar tras el split OOS de P2 (punto 8), porque estos R son in-sample.
- Evidencia: recolección pareada (`recolectar_p123.py`, temporal) sobre el snapshot congelado (785 trades, mismo `ts`/`res`/`r` en ambos modos, 20 canceladas); tablas calculadas offline.

---

### 6. Baseline canónico de medición — Snapshot congelado (785 trades)

**Estado**: Fijado (2026-12-19); R real desde P1.2.0  
**Decisión**: El baseline canónico para P1, P2 y P3 es el snapshot congelado `data/m5_recent_snapshot.pkl.gz` (sha256 `54e4cbfc2e27…`), ventana `2025-12-23 → 2026-12-18`, paso 8, **785 trades** (67.64% WR, **R medio real 0.982**):
- Global (P1.2.0, HTF convención A, 7 factores, N=3): 785 trades, `tradeable` 592 (69.1% WR, R medio real 1.044, R total real 618.07).
- A/B HTF con R real (P1.2.3, punto 5): sin HTF `tradeable` base 710 (67.32% WR, R medio 1.0015, R total 711.04); con HTF 625 (68.48% WR, R medio 1.0195, R total 637.22). Con N=3/7: sin HTF 604 (68.38%, 1.0274, 620.57); con HTF 592 (69.09%, 1.0440, 618.07). Los 785 planes/resultados son idénticos con y sin HTF.
- P1.1 con métrica antigua `2·WR−1` (histórico, no comparable con R real): sin HTF `tradeable` 710 (R 0.3470); con HTF `tradeable` 625 (R 0.3702).

**Nota sobre P0**: el baseline de P0 (838 trades) corresponde a un snapshot vivo anterior y distinto; queda como referencia histórica. **No comparar contra 838** en P1/P2/P3: toda comparación debe ser pareada sobre el mismo snapshot congelado (mismo `df`). El `HISTORIAL` y `data/last_measurement.json` vigentes ya están en 785.

---

### 7. P1.2 — Scoring de confluencia con umbral mínimo de factores

**Estado**: Implementado y calibrado con R:R real (P1.2.2, 2026-12-19): 7 factores (P1.2.0 retiró `sesion_activa`), `MIN_FACTORES = 3` confirmado  
**Decisión**: `tradeable` exige ahora al menos `MIN_FACTORES = 3` de los 7 factores binarios de la lista cerrada en `engine/analyst.py` (`FACTORES_CONFLUENCIA`), además de las condiciones base (setup validado, spread OK, R:R ≥ 1, extensión ≤ 2.2 ATR, confianza ≥ 58). No cambia entradas, stops, objetivos ni confianza; solo `tradeable`/`state`/avisos.

**P1.2.0 — retiro de `sesion_activa` (regresión blanda de P0)**: `sesion_activa` era `active.key in ("londres", "ny")` con ventanas restrictivas Londres 02–05 NY y NY 08–12 NY (`engine/sessions.py`), de modo que fuera de esas ventanas se perdía un factor de 8 y `tradeable` exigía 4 de los otros 7 (más difícil). Eso reintroducía por la puerta de atrás la restricción horaria que P0 eliminó. Se retiró de `FACTORES_CONFLUENCIA` (quedan 7 factores) y `MIN_FACTORES` bajó a 3, equivalente exacto al 4/8 anterior en la ventana medida (el backtest solo muestrea Londres/NY, donde la sesión siempre estaba activa). El analista sigue respondiendo fuera de ventana sin penalización.

**Límite de la equivalencia N=3/7 ≡ N=4/8**: solo vale dentro de Londres/NY, donde `sesion_activa=True` siempre y por tanto `n_8 = n_7 + 1` (así `n_8 >= 4 ⟺ n_7 >= 3`). Fuera de Londres/NY (Asia, NY extendido) `sesion_activa=False`, luego `n_8 = n_7` y `n_8 >= 4 ⟺ n_7 >= 4`: en Asia **N=3/7 es más permisivo** que el 4/8 anterior. Como el analista opera 24 h (P0), el filtro de confluencia es más fácil de alcanzar en Asia. **Pendiente (P2/P3)**: medir Asia por separado o restringir `tradeable` fuera de Londres/NY; la medición actual solo cubre Londres/NY (`sesion_fake`).

**Outlier de data hygiene**: `Retroceso a order block + desplazamiento` tiene n=1 y R medio 2.94. No es `validado` (n < 60), así que no entra en `tradeable`; pero está en `HISTORIAL`. En P1.2.2 los agregados se ponderaron por n y no se usaron medias simples de setups; el setup sigue en `HISTORIAL` sin afectar a `tradeable` (cualquier agregado futuro debe ponderar por n o excluir n < 5 de medias no ponderadas).

Factores (definiciones):
- `estructura_alineada`: bias fuerte ("alcista"/"bajista") y `structure` `HH/HL` (long) o `LH/LL` (short).
- `ob_fresco`: OB en dirección con `status == "fresca"` a ≤ 2 ATR del precio.
- `fvg_abierto`: FVG en dirección no mitigado a ≤ 2 ATR del precio.
- `liquidez_barrida`: barrido fresco (≤ 4 h) en dirección de la señal.
- `momentum_rsi`: `smc.rsi` (RSI14 de Wilder, causal, nuevo en `engine/smc.py`) ≥ 55 long / ≤ 45 short.
- `atr_favorable`: `spread / atr ≤ 0.06` (volatilidad suficiente frente al spread).
- `htf_a_favor`: alineación HTF "a favor".

Calibración P1.2.2 (A/B pareado sobre los mismos 785 trades, HTF convención A, `tradeable` base = 625, 7 factores; **R:R real**):

| Umbral N | Trades | WR | R medio | R total | 1ª mitad (n / WR / Rmed) | 2ª mitad (n / WR / Rmed) |
|---:|---:|---:|---:|---:|---:|---:|
| 0 (base) | 625 | 68.48% | 1.0195 | 637.22 | 328 / 68.90% / 1.009 | 297 / 68.01% / 1.031 |
| 2 | 624 | 68.59% | 1.0228 | 638.22 | 328 / 68.90% / 1.009 | 296 / 68.24% / 1.038 |
| **3 (elegido)** | **592** | **69.09%** | **1.0440** | **618.07** | 310 / 68.71% / 1.011 | 282 / 69.50% / 1.081 |
| 4 | 466 | 68.88% | 1.0375 | 483.48 | 248 / 67.74% / 0.971 | 218 / 70.18% / 1.113 |
| 5 | 197 | 69.04% | 1.0335 | 203.61 | 105 / 67.62% / 0.981 | 92 / 70.65% / 1.094 |
| 6 | 25 | 80.00% | 1.1794 | 29.49 | 12 / 66.67% / 0.867 | 13 / 92.31% / 1.468 |

Eliminados incrementalmente al subir N (`base_tradeable` por nº exacto de factores, HTF on):

| k factores | Trades | WR | R medio | R total | Lectura |
|---:|---:|---:|---:|---:|---|
| 1 | 1 | 0.00% | −1.0000 | −1.00 | peor (único negativo) |
| 2 | 32 | 59.38% | +0.6296 | +20.15 | peor (R bajo) |
| 3 | 126 | 69.84% | +1.0682 | +134.59 | mejor que k=4/k=5 → N=4 los tira |
| 4 | 269 | 68.77% | +1.0404 | +279.87 | bueno |
| 5 | 172 | 67.44% | +1.0123 | +174.12 | bueno |
| 6 | 25 | 80.00% | +1.1794 | +29.49 | muestra pequeña (sobreajuste) |

- Criterio (conservar ≥ 90% de la muestra base y maximizar WR / R medio): **N=3** conserva 592/625 (94.7%), elimina los 33 trades con k≤2 (R medio combinado +0.58R, los peores del grupo) y sube WR +0.61 pp y R medio +0.0245R (1.0195→1.0440) a cambio de −19.15R totales (~3%). N=4 y N=5 **empeoran** con R real: eliminan 126 trades con R medio 1.068 y hunden el R total (618→483→204), al contrario de lo que sugería la métrica falsa `2·WR−1` (que elegía N=4). N=6 (n=25) es sobreajuste.
- La métrica antigua `2·WR−1` marcaba como peores trades que en realidad tienen R medio > 1R; con R real el conteo alto de factores no es monótonamente mejor (k=3 rinde 1.068 vs k=4 1.040 y k=5 1.012).
- Estabilidad por mitades con N=3: 1ª mitad 310 / 68.71% WR / R medio 1.011; 2ª mitad 282 / 69.50% WR / R medio 1.081. Ambas positivas; la mejora de WR vs base se concentra en la 2ª mitad (69.50 vs 68.01), la 1ª queda levemente peor (68.71 vs 68.90).
- Asociación individual con R real (solo `tradeable` base, n=625, HTF on): `ob_fresco` ON 36 / 80.56% WR / R 1.282 vs OFF 589 / 67.74% / 1.004; `liquidez_barrida` ON 206 / 71.84% / 1.101 vs OFF 419 / 66.83% / 0.979; `momentum_rsi` ON 404 / 70.05% / 1.081 vs OFF 221 / 65.61% / 0.908; `atr_favorable` ON 606 / 68.98% / 1.037 vs OFF 19 / 52.63% / 0.455; `fvg_abierto` ON 581 / 68.67% / 1.037 vs OFF 44 / 65.91% / 0.784; `htf_a_favor` ON 463 / 68.25% / 0.990 vs OFF 162 / 69.14% / 1.103 (neutro/levemente negativo dentro de tradeable); `estructura_alineada` ON 233 / 63.95% / 0.904 vs OFF 392 / 71.17% / 1.088 (asociación negativa; revisar en P3).
- Evidencia: `python scripts/mide_analista.py 12 8` → `Global tradeable: 592 trades | ganadas 69.1% | R medio 1.044 | R total 618.07 | confluencia >= 3/7 factores`; `python -m pytest tests -q` → 52 passed (`tests/test_p1_confluencia.py` cubre 7 factores, conteo, umbral, sesión fuera de lista, RSI causal; `tests/test_p1_rr_real.py` cubre R:R real y HISTORIAL con R real).
- `HISTORIAL` mantiene 785 (se calcula sobre todos los planes; P1.2 solo afecta `tradeable`), con `r` en R real (punto 1).
- Caveat: todo lo anterior es in-sample (punto 8); el primer corte OOS 6+6 se documenta en el punto 8.

### 8. In-sample circularity en `validado` + R real — Deuda P2

**Estado**: Abierto (detectado 2026-12-19)  
**Descripción**: `validado` (n ≥ 60 y R medio > 0 en `HISTORIAL`) se calcula por setup y el `HISTORIAL` se mide sobre los mismos 785 trades que luego se usan para reportar el rendimiento global. Con el R real (0.982 global / 1.044 tradeable) el sesgo se amplifica: los setups validados son por construcción los de R medio positivo en esta muestra, y medirlos en la misma muestra infla el edge aparente.  
**Narrativa correcta**: "el edge medido in-sample es 0.982R/trade (1.044R en tradeable); el edge out-of-sample está por determinar", no "el sistema gana 0.98R por trade".  
**Fix pendiente (P2)**: split temporal 6+6 (o 8+4): calibrar `validado`/`HISTORIAL` con la primera mitad y medir en la segunda. Criterio: si el R medio OOS se mantiene > 0.5R el edge es real; si cae a ~0, el edge era in-sample y hay que rediseñar el filtro antes de P3.

**Primer corte OOS 6+6 (2026-12-19, offline sobre los trades recolectados, HTF on, 785 trades)**:
- Mitades por `ts <= mediana`: 1ª 393 trades (2025-12-29 → 2026-06-22), 2ª 392 trades (2026-06-23 → 2026-12-18).
- Calibrar `validado` con la 1ª mitad (n ≥ 60 y R medio real > 0 por setup): solo validan `Barrido + reversión` (n=118, R 0.953) y `Retroceso a FVG (barrido en contra)` (n=184, R 1.048). Quedan fuera `Retroceso a FVG` (n=41 < 60, R 1.327), `Retroceso a order block (barrido en contra)` (n=39, R 0.778) y muestras menores.
- Medir en la 2ª mitad (condiciones base sin `validado` + validación de la 1ª mitad + N=3): **227 trades, WR 68.72%, R medio real 1.057, R total 240.0** vs in-sample global en la misma 2ª mitad: 282 trades, WR 69.50%, R medio 1.081, R total 304.8.
- El edge por trade **no colapsa** en este corte (~1.06R OOS vs ~1.08R in-sample), pero se pierden ~55 trades porque la validación con media muestra es más estricta (2 setups validados vs 4 globales). Por N en la 2ª mitad OOS: N=0 239 trades / 1.009R; N=2 238 / 1.018R; N=3 227 / 1.057R; N=4 173 / 1.100R; N=5 72 / 1.152R (el R medio sube con N igual que in-sample; N=3 sigue siendo el equilibrio).
- **Caveat**: es un solo split retrospectivo 6+6 reconstruido offline (los planes no dependen de `validado`), no walk-forward ni con datos nuevos; no cubre Asia. La deuda P2 sigue abierta hasta repetirlo con más ventanas/ejecución real, pero la cifra in-sample 1.044R no debe presentarse como expectativa OOS.

---

## Notas de proceso

**Regla**: Un ítem solo es ✅ si el agente puede mostrar:
- **Evidencia** (comando + output, test passing, diff concreto), y
- **Causa raíz** (si es un bug) o **decisión explícita** (si es una limitación aceptada).

Si el agente dice "✅ diagnosticado" pero no puede señalar la línea, es ⚠️. Si dice "✅ cerrado" pero el número no coincide con el informe anterior sin explicar por qué, es ⚠️.