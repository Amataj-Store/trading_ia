# Known Issues - OroDesk

## Deudas técnicas documentadas

### 1. R medio real (R:R) — Bloquea P3

**Estado**: Pendiente  
**Prioridad**: Alta (bloquea calibración de pesos en P3)  
**Descripción**: El `R_medio` reportado por `mide_analista.py` es `win_rate - loss_rate`, no el R:R real de los trades. El `resolver()` devuelve `±1.0` para ganada/perdida, sin tener en cuenta que un trade con TP a 2R y SL a 1R gana +2R, no +1R.

**Impacto**: No podemos concluir si el edge real sobrevive al spread variable. El R medio de 0.376 solo refleja el win rate, no la ganancia/pérdida real en términos de riesgo.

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

### 3. Discrepancia 838 vs 792 trades — Trazabilidad

**Estado**: Documentado  
**Prioridad**: Baja (no bloquea funcionalidad)  
**Descripción**: Entre el informe anterior (792 trades) y el actual (838 trades) hay 46 trades de diferencia. El script es determinista (confirmado con `diff`), por lo que la diferencia se debe a:
- **(a)** El `.pkl` de datos cambió (nuevas velas agregadas)
- **(b)** Algún archivo del código cambió entre runs
- **(c)** Error de transcripción en el informe anterior

**Acción tomada**: Se documenta esta deuda para trazabilidad. El estado actual es consistente: medición 838, HISTORIAL 838, tests pasando.

**Fix pendiente**: Ninguno. Es deuda de trazabilidad, no de funcionalidad.

---

## Notas de proceso

**Regla**: Un ítem solo es ✅ si el agente puede mostrar:
- **Evidencia** (comando + output, test passing, diff concreto), y
- **Causa raíz** (si es un bug) o **decisión explícita** (si es una limitación aceptada).

Si el agente dice "✅ diagnosticado" pero no puede señalar la línea, es ⚠️. Si dice "✅ cerrado" pero el número no coincide con el informe anterior sin explicar por qué, es ⚠️.