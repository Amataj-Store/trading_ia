# OroDesk — Especificación final

## 1. Propósito

OroDesk es una app local de análisis y replay multi-activo (oro, plata, forex e índices), inspirada en la composición visual de YupaChart pero con implementación original. No ejecuta órdenes ni promete aciertos: es una herramienta de lectura del mercado.

## 2. Alcance

- Activo activo: XAUUSD (oro) con `GOLD_ONLY = true`; el multiactivo (8 símbolos) queda en pausa.
- Temporalidades: 1m, 5m, 15m, 30m, 1h, 2h, 4h, 12h, 1d.
- Datos: MetaTrader 5 en vivo. HistData M5 2009-03-15 → 2025-12-31 solo para Oro, empalmado por timestamp.
- Cada símbolo tiene su propio store (velas, quote, dibujos, alertas, capas, TF) y se puede cambiar en caliente.
- Sin backend remoto, sin Node, sin autenticación.

## 3. Reglas del motor

### Sesiones (hora Nueva York)
- Motor (contexto y replays): Londres 02:00–05:00, NY 08:00–12:00; Asia se muestra como contexto previo. Caja NY 09:15–09:29. Son referencia informativa de volatilidad: el analista trabaja y responde a cualquier hora (sin restricción por sesión).
- Chart (configurables en `orodesk.vsessions`, por defecto): Asia 20:00–03:00, Londres 02:00–08:00, NY pre 07:00–09:30 y NY apertura 09:30–16:00.
- Solapes automáticos por intersección de horarios: Asia + Londres (02:00–03:00) y Londres + NY pre (07:00–08:00), con color mezclado y etiqueta combinada; se pueden desactivar.
- Horarios anclados a `America/New_York` con ajuste automático de DST (UTC-5 en invierno, UTC-4 en verano).
- Cada sesión permite editar nombre, color, inicio y fin; el modal muestra vista previa de solapes, nota del próximo cambio de hora y restablecer a valores por defecto.

### Analista
- Sesgo: estructura de swings (HH/HL alcista, LH/LL bajista), premium/discount y confluencia de OB/FVG/liquidez.
- Con sesgo: entrada en zona de valor, invalida estructural y objetivo en liquidez/nivel; R:R preferido 1:1.
- Sin sesgo: escenario bilateral con gatillo y objetivo por cada lado; se dibuja solo cuando ambos lados son válidos.
- Etiqueta "pendiente" si la entrada no está activa.
- Riesgo por lote: `riesgo / (distancia_stop / tick_size * tick_value)` con `contract_size` del símbolo.
- Stop fijo: 10 puntos en oro, 1 ATR en el resto.
- Estados: `listo`, `esperar`, `neutral`. No existe `fuera`: la sesión activa es un dato informativo (`session.name`, `in_window`) y no condiciona `tradeable`, la confianza ni los avisos (sin "Fuera de Londres/NY").
- Sin LLM en el plan: solo reglas. Sin envío de órdenes. (La narrativa opcional `human=1` la redacta un LLM sin tocar las cifras, ver §8.)

### Fractal (herramienta visual)
- Alcista: vela roja en mínimo, siguiente verde cierra con cuerpo sobre el máximo de la roja.
- Bajista: espejo.
- Ventanas: NY 08:00–12:00 y Londres 02:00–05:00.
- Backtest M5 oro 2009–2025 con spread: 50,2% acierto, −0,134 R/trade. Se conserva como referencia visual, no como sistema de entrada.

### Caja NY
- Rango 09:15–09:29; SL seleccionable entre 10 puntos fijos y final de vela.

## 4. UI

- Composición: barra superior (símbolo, quote, chip de sesión, TF, herramientas), chart central con overlays, panel lateral de seguimiento y barra inferior de rangos.
- Chip de sesión en el header: fase visual activa (Asia, Asia + Londres, Londres, Londres + NY pre, NY pre o NY apertura), color y fondo según la sesión/mezcla configurada, actualizado cada segundo; oculto en ≤860 px. Con sesión activa añade una bombillita verde pulsante y el nombre en el color de la sesión; fuera de sesión queda gris con la próxima sesión.
- Contador de segundos de la vela actual: elemento DOM `#candleCounter`, formato `mm:ss`, rojo ≤10 s, oculto en replay y mercado cerrado.
- Capas con switch: sesiones, SMC (OB, BOS/CHoCH, swings, liquidez EQH/EQL y barridos), FVG, niveles, caja NY, fractal y dibujos. Sin volumen. Por defecto: sesiones y dibujos ON; SMC, FVG, niveles, caja y fractal OFF; indicadores EMA 9 + VWAP. Cada fila lleva un punto con el color de su capa (el de Sesiones hereda el color de la sesión activa) y las capas apagadas se muestran atenuadas.
- Capas independientes: FVG se pinta aunque SMC esté apagado (`FVG+`/`FVG-` con borde punteado) y SMC aunque FVG esté apagado. Fractales (todas las señales del rango visible ancladas a la vela más cercana, `F` cian/rosa), SMC (swings con HH/LH/HL/LL/SH/SL, liquidez `EQH/EQL ×n`, BOS/CHoCH), caja NY (máximos/mínimos proyectados al borde derecho + etiqueta) y niveles se pintan en el overlay con `xForTimeAny` e interpolación, funcionando en cualquier temporalidad (1m…1d).
- Franjas de sesión sin bordes ni líneas: relleno en degradado vertical suave y etiquetas tipo píldora abajo, en filas para evitar solapes, con nombres abreviados (ASIA, LDN, NY, LDN+NY…) y horario solo cuando la franja es ancha. Las sesiones inactivas van en grises con un toque de su color; solo la franja activa se pinta en color, con etiqueta resaltada y bombillita verde.
- Modal «Colores y horarios de sesiones» dentro de Capas: 4 filas (color, nombre, inicio, fin), switch de solapes, vista previa, restablecer y guardar.
- FVG y OB se dibujan desde la vela que los genera hasta el borde derecho del chart; desaparecen al ser mitigados/tomados. Niveles: se ocultan los que quedan a menos de 12 px de otro para no amontonar etiquetas (máximo 5 visibles).
- Panel del analista arrastrable con posición persistida (`orodesk.analystPos`); activo solo en viewport >720 px.
- Escenario automático eliminado: entrada, stop y objetivos solo se dibujan si el usuario los pide con la herramienta manual y quedan fijos; sin líneas de precio automáticas. Toasts de confirmación.
- Herramientas: puntero, línea, zona, medición, nota, lupa, ocultar dibujos, deshacer, rehacer, borrar. Al terminar de colocar una figura se vuelve solo al puntero y la figura queda seleccionada: se mueve por el cuerpo, se estira por extremos/bordes (rectángulos) o por las líneas de entrada/SL/TP (posición); `Supr` borra y `Esc` cancela el borrador o el arrastre en curso. La figura seleccionada muestra una barra flotante (color, grosor, borrar) anclada al primer punto; al soltar tras ajustar se deselecciona sola y desaparecen los puntos de agarre.
- Fibonacci: color por nivel con paleta propia y bandas suaves entre niveles; cada nivel se puede deshabilitar y editar su valor desde la barra de la figura (persistido por figura en `levels`).
- Canal paralelo (`type: "channel"`): 3 puntos A/B en la línea base y C que define el ancho; la paralela es la recta de igual pendiente que pasa por C. Base, paralela y mediana (opcional, `median`, default `true`) se extienden por todo el ancho del plot (`channelGeom`). En la barra de propiedades incluye checkbox `#dpMedian`; soporta color/grosor, borrador, imán al crear/arrastrar, arrastre de puntos y de cuerpo (recalcula la geometría), undo/redo y persistencia por temporalidad. `emit()` notifica siempre el cambio aun al soltar una selección borrada (persistencia de borrados).
- Posición (`type: "position"`): puntos `[entrada, SL, TP1…TPn]` (SL = índice 1, TPs desde el índice 2). Geometría en `posGeom(view, it, plotW)`: la caja va de la vela de entrada a `projection` velas a la derecha (default 20, clamp 1–1000; `ChartView.xForTimeAfter` usa el índice lógico de la serie y extrapola con la separación entre velas si se pasa de la última) y se recorta al ancho del plot; SL/TP son niveles horizontales anclados a la entrada. `posCalc(it)` calcula con `lots` (default 0.10, clamp 0.01–1000) y contrato XAUUSD de 100 oz: `riesgo$ = |entrada − SL| × lotes × 100`, `ganancia$ = |TP − entrada| × lotes × 100`, `R:R = |TP − entrada| / |entrada − SL|` por cada TP. Render: fondos rojo/verde hasta el nivel más lejano, borde derecho punteado en la proyección, etiquetas `Entrada … · lotes`, `SL … · Riesgo $…` y `TPn … · +$… · R:R …` (con `TP1/TP2…` si hay varios TP). Propiedades (`renderDrawProps`): `#dpPosProj` (Proyección (velas)), `#dpPosLots` (Lotes), botones `#dpAddTp` / `#dpDelTp` para añadir/quitar TP. Hit-test limitado a la caja proyectada (bordes verticales y líneas de niveles; antes usaba `plotW` inexistente y lanzaba `ReferenceError` al seleccionar). Arrastrar la entrada cambia tiempo/precio; SL/TP solo precio (su tiempo queda anclado a la entrada). `_dynBounds` acota caja, etiquetas y handles para el repintado parcial.

- Imán (snap a OHLC): toggle con tecla `M` y botón en la barra de dibujo (`#toolMagnet`). Al crear o arrastrar (extremo o cuerpo) puntos de cualquier figura, `DrawingLayer._snap()` busca el OHLC más cercano de la vela bajo el cursor y de sus vecinas; si la distancia vertical en pantalla es ≤ `magnetPx` (default 15 px, configurable en la barra de propiedades `#dpMagPx`, rango 3–60, persistido en `orodesk.magnet` / `orodesk.magnetPx`), el punto toma el tiempo de la vela y el precio exacto del OHLC. Mientras hay enganche se dibuja un anillo ámbar en el punto.
- Render del overlay (`ChartView.draw`/`renderNow`): un solo repintado por frame vía `requestAnimationFrame`; clave global por frame para saltar repintados sin cambios; capas estáticas (sesiones, SMC/FVG, caja, niveles) en canvas fuera de pantalla con clave propia (vista, datos, DPR, tf/minuto) que se reutilizan si no cambian; región sucia (unión de la caja anterior y la nueva) para cambios solo de dibujos/selección/borrador/imán, con recorte al canvas; si la región supera ~85 % del área se hace repintado completo. El borrador con imán sujeto al mismo OHLC y el arrastre sin cambio real no llaman a `draw()`/`emit()`. Cada figura se pinta dentro de `save()/try/finally restore()` y cada frame parte de transform/alpha/guiones limpios, así que el `clip()` parcial nunca queda pegado en el contexto. Las figuras se posicionan con `ChartView.xForTimeAny` (extrapola si el tiempo está fuera de la serie e interpola si cae en un hueco de mercado); al arrastrar, los tiempos se recortan al rango de velas y se ajustan a la vela real más cercana (`DrawingLayer._barTime`), evitando figuras con fechas futuras. Arrastrar la escala de precios o hacer zoom no altera el rango lógico: por eso `yview` de `_layerKeys` se calcula con `yForPrice` de una vela visible y el overlay se repinta tras cada gesto (`pointermove` con botón pulsado, `wheel` y `pointerup`, agrupado con `requestAnimationFrame`), de modo que figuras y etiquetas acompañan al eje al instante. Al redimensionar el ancho, `barSpacing` se conserva, el borde derecho queda anclado y las figuras mantienen su ancho y proporción sobre las velas.
- Indicadores propios con leyenda; sin dependencia de TradingView.
- Alertas locales de precio y niveles del escenario.
- Persistencia en `localStorage` (símbolo, TF, dibujos, alertas, capas, posiciones).
- Responsive: escritorio 1440×900, tablet 856×900 y móvil 390×844; el panel lateral queda en flujo hasta 860 px y no se superpone al gráfico.

## 5. Rangos

| Rango | Comportamiento |
| --- | --- |
| 1D / 5D / 1M / 3M / 6M | Ajuste por días sobre el TF actual. |
| YTD | Desde el 1 de enero; si 5m no alcanza, sube a 15m y avisa. |
| Todo | Todos los datos; si no alcanza, sube a 4H y avisa. |

## 6. Replay

- `GET /api/replay?around=...` entrega velas pasadas y futuras para navegar.
- `GET /api/replay/context?at=...` recalcula quote, SMC, sesiones, niveles, fractal, caja y analista usando solo datos ≤ `at`.
- El chart recorta las velas al instante y el encabezado muestra fecha/hora del replay.
- Al salir se restaura el contexto en vivo y la cotización de MT5.
- Histórico largo solo en Oro; en el resto el replay cubre los últimos meses de MT5.

## 7. API

Todas las rutas aceptan `symbol` (default `XAUUSD`) salvo health y symbols.

| Ruta | Descripción |
| --- | --- |
| `GET /api/health` | Público y mínimo: `{"ok": true}`. |
| `GET /api/symbols` | Activos disponibles con atributo `hist`. |
| `GET /api/config?symbol=` | Contract size, tick, digits, spread. |
| `GET /api/quote?symbol=` | Cotización en vivo. |
| `GET /api/candles?symbol=&tf=&limit=` | Velas del TF pedido. |
| `GET /api/sessions?symbol=` | Sesiones y próximas ventanas. |
| `GET /api/levels?symbol=` | Niveles de día/sesión/semana. |
| `GET /api/smc?symbol=&tf=` | OB, FVG, liquidez, swings, ATR y sesgo. |
| `GET /api/fractal?symbol=` | Patrón fractal y caja NY. |
| `GET /api/analyst?symbol=&tf=` | Plan del analista local; `human=1` narrativa LLM (JWT + crédito). |
| `GET /api/context?symbol=&tf=` | Todo lo anterior en una respuesta; acepta `human=1`. |
| `POST /api/auth/register` | Alta (email, password ≥ 8) → JWT 7 días. |
| `POST /api/auth/login` | Login → JWT 7 días. |
| `POST /api/auth/forgot` | Pide enlace de recuperación `{email}` → 200 genérico; en local sin SMTP incluye `reset_url`. |
| `POST /api/auth/reset` | `{token, password}` (≥ 8) → cambia la clave y devuelve JWT; errores `invalid_token`/`token_expired`/`token_used`/`password_too_short`. |
| `GET /api/auth/me` | Usuario, plan y créditos. |
| `POST /admin/users/{email}/refill` | Recarga créditos/plan; header `X-Admin-Token`. |
| `GET /api/replay?symbol=&around=` | Contexto de replay alrededor de un epoch. |
| `GET /api/replay/context?symbol=&at=` | Contexto recalculado hasta ese epoch. |
| `WS /ws?symbol=&tf=` | Tick y vela en formación; primer mensaje `{"type":"auth","token":"<JWT>"}` obligatorio. |

## 7.1 Autenticación global del backend

- Todas las rutas `/api/*` exigen `Authorization: Bearer <JWT>` válido de un usuario existente; si falta, es inválido, caduca o el usuario fue borrado → 401 `{error:"unauthorized"}` con `WWW-Authenticate: Bearer`. Excepciones: `POST /api/auth/login`, `POST /api/auth/register`, `POST /api/auth/forgot`, `POST /api/auth/reset` y `GET /api/health`.
- Recuperación de contraseña: tabla `password_resets` (hash SHA-256, `expires_at` 60 min, `used_at`). Un solo enlace vigente por usuario; al usarlo se invalidan todos los suyos. `forgot` responde siempre el mismo mensaje exista o no la cuenta; con SMTP (`SMTP_HOST/PORT/USER/PASS/FROM/TLS`, `ORODESK_PUBLIC_URL`) envía el enlace `/?reset=<token>` al correo registrado; sin SMTP, en `127.0.0.1` y con `ORODESK_DEV_RESET` activo (default) devuelve `reset_url` como fallback de desarrollo. El frontend (`auth.js`) abre el modal en modo "Nueva contraseña" al cargar `?reset=…`, limpia la URL y el token viejo, y al guardar inicia sesión.
- `GET /api/health` no requiere token y devuelve solo `{"ok": true}` (sin MT5, sin quote, sin rango de datos).
- `/ws` no acepta el token en la URL: tras conectar, el cliente envía como primer mensaje `{"type":"auth","token":"<JWT>"}`. El servidor dispone de 5 s; si no llega un JWT válido de un usuario existente, cierra con código 4401 sin enviar ningún dato.
- Frontend: todos los `fetch` llevan `Authorization` (helpers `getJSON` en `web/js/api.js` y `request` en `web/js/auth.js`); `LiveFeed` envía el token en el primer mensaje del socket. Un 401 borra el token, detiene la app y recarga la portada con el aviso de sesión caducada.
- Pruebas: `python scripts/test_auth_api.py` (servidor arrancado) verifica health mínimo, 401 sin token, 200 con token, 401 con token inválido o de usuario borrado, y `/ws` cerrando sin datos sin token / con token inválido y recibiendo tick con token válido.

## 8. Narrativa LLM y créditos

- `human=1` (`/api/analyst`, `/api/context`) exige `Authorization: Bearer <JWT>` (además de la auth global de `/api/*`) y descuenta 1 crédito por request con LLM exitoso; el ledger guarda `prompt_tokens`/`completion_tokens`. Cache hit no llama al LLM y responde `X-Credits-Used: 0`.
- El LLM solo reescribe `headline`, `narrative`, `reasons` y `warnings`; los campos numéricos los pone siempre el motor de reglas.
- Cache 120 s por `símbolo:tf` ligado al `state` del analista: sin cambio de estado no se repite la llamada.
- Fallback: sin clave, timeout, rate limit o JSON inválido → plantillas del motor + warning, sin cobro.
- Modelo: `ORODESK_LLM_MODEL` (default `deepseek-ai/deepseek-v4.1-flash`, retirado → 410) y `ORODESK_LLM_FALLBACK_MODELS` (default `qwen/qwen4-35b-a3b`).
- Planes: `free` 20 créditos/día, `pro` 500/mes; reset perezoso + cron cada 30 s. Sin créditos: 402 `{error:"credits_exhausted", plan, analyst}`.
- Rate limit 30 req/min por usuario (IP en las rutas públicas) en todo `/api` → 429 con `Retry-After`. El plan `admin` no tiene rate limit.
- Frontend (`web/js/auth.js`, `web/js/api.js`): modal login/registro con toggle, token en `localStorage` (`orodesk.token`), chip del header con email + `plan · N créditos` + "Cerrar sesión". Con token, `/api/analyst` y `/api/context` llevan `human=1` y `Authorization: Bearer`. 401 → borra token, detiene la app y vuelve a la portada con aviso (modal disponible); 402 → banner "🔒 sin créditos" con enlace a `/#planes` usando la plantilla del motor. Las cabeceras `X-Credits`/`X-Plan` de cada respuesta actualizan el contador al instante.
- Portada pública y bloqueo sin sesión: sin token válido, `/` muestra `#landing` (hero v2 en dos columnas con "terminal de oro" — barra tipo app, gráfico SVG propio con sesiones/EMA/zonas, tarjetas flotantes de cristal, reloj NY en vivo —, widget de sesiones en vivo `#sesiones` con relojes NY/local, carril de 24 h con las ventanas de `engine/sessions.py`, aguja "ahora", estado y cuenta atrás; funciones con captura real del escritorio `web/img/escritorio-orodesk.webp` servida desde `/img`; método, planes, FAQ y aviso de riesgo; diseño propio) y `#app` permanece `hidden` sin inicializarse (`bootstrap()` solo llama a `init()` tras `initAuth()` válido). Login/registro ocultan la portada y arrancan el escritorio; logout recarga en la portada; sesión caducada abre el modal sobre la portada con aviso. `#authModal` está fuera de `#app` con z-index 95; se cierra con Esc, X o clic fuera. Si `/api/auth/me` falla por red se conserva el token y se abre la app.
- Plan `admin`: créditos ilimitados sin descuento ni rate limit; el chip muestra `admin · ∞ créditos`. Cuenta actual: `admin@orodesk.local` (creada con `scripts/crea_admin.py`).

## 9. Precisión numérica

- Redondeo por `digits` del símbolo: FX 5, JPY 3, XAG 3, índices 1, oro 2.
- Spread y distancias se muestran en puntos, no en `$` (el `$` se reserva al oro).
- Toda llamada a MT5 pasa por `_MT5_LOCK` (la API no es thread-safe).

## 10. No objetivos

- Envío de órdenes o conexión de trading real.
- Boom/Crash y BTCUSD: no existen en el terminal MT5 actual.
- Que un LLM decida el plan o las cifras: solo redacta la narrativa; el plan sale del motor.
- Copiar código, assets o marca de YupaChart.
- Instalar indicadores en TradingView (plan Basic 2/2 ocupado).
- Modificar `sesiones-oro-v3.pine` sin pedido explícito.

## 11. Criterios de aceptación

- La app arranca con un solo comando y sirve todo en `127.0.0.1:8800`.
- El selector cambia entre los 8 activos sin recargar y sin errores de consola.
- El chart muestra velas limpias (EMA 9 + VWAP), sesiones visuales configurables (con solapes) y capas opcionales acordes al símbolo.
- Los rangos largos cubren el periodo prometido con auto-TF y aviso.
- El replay avanza vela a vela con contexto coherente y vuelve a vivo sin residuos.
- El analista responde a sesgo y neutral con planes distintos y trazables.
- `human=1` devuelve la narrativa del LLM con las cifras del motor; sin JWT → 401, sin créditos → 402 con plantillas, LLM caído → plantillas + warning sin cobro.
- El ledger registra tokens por cada cobro y el reset de créditos (free diario, pro mensual) no requiere reiniciar el server.
- El contador de vela y el chip de sesión se actualizan cada segundo.
- La UI funciona en 1440×900 y 390×844.
- Sin sesión, `/` muestra solo la portada pública y el escritorio no se inicializa (no hay chart ni llamadas de datos); tras login/registro se abre la app y al cerrar sesión vuelve la portada, sin errores de consola.
- La portada muestra el widget de sesiones en vivo (hora NY con DST y hora local, aguja, estado y próxima ventana) y la captura real del escritorio (`/img/escritorio-orodesk.webp`), sin overflow horizontal ni errores de consola en 1440 y 390. Arrastrar el eje de precio mueve las figuras junto con las velas (sin desfase) y redimensionar el ancho no deforma ni recorta las figuras ni las deja bajo el panel lateral.
- La cuenta `admin` entra con `admin@orodesk.local`, muestra `admin · ∞ créditos` y no consume créditos ni recibe 429.
