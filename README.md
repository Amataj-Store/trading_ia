# OroDesk

Replica funcional propia inspirada en la composición visual de YupaChart, con motor de análisis local, multi-activo (Oro, Plata, forex e índices) y replay. No usa código, assets ni marca de YupaChart; es una implementación original.

- Chart: Lightweight Charts 5.3.0 (local, sin CDN).
- Backend: FastAPI + WebSocket.
- Datos: MetaTrader 5 (cuenta demo Alpari) para todos los activos + histórico M5 HistData 2009–2025 (solo Oro).
- Sin Node/npm. Todo se sirve desde Python.

## Arranque

```powershell
cd "E:\Proyectos IA\orodesk"
python -m uvicorn server:app --host 127.0.0.1 --port 8800
```

Abrir `http://127.0.0.1:8800`.

Crea `orodesk/.env` (no se sirve por HTTP) con las claves del backend:

```
NVIDIA_API_KEY=nvapi-...
ADMIN_TOKEN=...        # obligatorio para /admin/users/{email}/refill
JWT_SECRET=...         # opcional: si falta se genera uno local en data/.jwt_secret
# Recuperación de contraseña por correo (opcional; ver más abajo)
SMTP_HOST=smtp.tuproveedor.com
SMTP_PORT=587          # 587 STARTTLS, 465 SSL o 25 sin cifrar
SMTP_USER=no-reply@tudominio.com
SMTP_PASS=...          # contraseña o app-password del correo
SMTP_FROM=OroDesk <no-reply@tudominio.com>
SMTP_TLS=starttls      # ssl | starttls | none (si falta se deduce del puerto)
ORODESK_PUBLIC_URL=https://tu-dominio  # base del enlace del correo (si falta, la del request)
```

Sin `NVIDIA_API_KEY` la app funciona igual: el analista usa las plantillas del motor y no cobra créditos.

**Recuperación de contraseña:** sin SMTP configurado, en local (`127.0.0.1`) el endpoint `POST /api/auth/forgot` devuelve además `reset_url` para probar el flujo y el enlace se registra en el log; en un servidor público sin SMTP no se expone el enlace (mismo mensaje genérico). Con `SMTP_HOST` el enlace solo se envía al correo registrado. El token es de un solo uso, vale 60 minutos y en la base solo se guarda su hash SHA-256. `ORODESK_DEV_RESET=0` desactiva el enlace local de desarrollo.

Requisitos: Python 3.12 con `fastapi`, `uvicorn`, `pandas`, `numpy`, `MetaTrader5`, `requests`, `websockets`.

## Qué incluye

### Chart
- Velas, barras o línea, VWAP, EMA 9 (por defecto), watermark y eje de precios. Sin volumen.
- Capas ON/OFF: sesiones, SMC (OB, BOS/CHoCH, swings HH/LH/HL/LL, liquidez EQH/EQL y barridos), FVG, niveles, caja NY, fractal y dibujos. Por defecto el gráfico va limpio: solo EMA 9 + VWAP, con las sesiones visuales activas.
- Capas independientes entre sí: activar FVG pinta los huecos aunque SMC esté apagado (rectángulo con borde punteado y etiqueta `FVG+`/`FVG-`), y SMC pinta sus propios elementos. Fractales, SMC, caja y niveles se dibujan en el overlay con `xForTimeAny` (sin depender de que el instante coincida con una vela cargada), así se ven también en 15m, 1h, etc. La caja NY prolonga sus máximos/mínimos hasta el borde derecho con línea discreta y etiqueta `CAJA NY` para seguir viéndose en rangos largos.
- Sesiones visuales configurables en hora NY: Asia 20:00–03:00, Londres 02:00–08:00, NY pre 07:00–09:30 y NY apertura 09:30–16:00. Los solapes (Asia + Londres, Londres + NY pre) se calculan solos; franjas con degradado suave sin bordes y etiquetas abajo en filas, abreviadas para que quepan todas (ASIA, LDN, NY, LDN+NY…); en franjas estrechas la píldora muestra solo el nombre. Las sesiones inactivas se pintan en grises (con un toque de su color) y solo la franja activa va en color, con su etiqueta resaltada y una bombillita verde.
- Botón «Colores y horarios de sesiones» en Capas: permite cambiar nombre, color, inicio y fin de cada sesión, activar/desactivar solapes, ver la vista previa y restablecer. Se guarda en `localStorage` y los horarios NY se ajustan solos al horario de verano.
- Caja NY 09:15–09:29 y niveles de sesión/día.
- FVG y OBs se dibujan desde la vela que los genera hasta el borde derecho del chart (no se ocultan a los 56 px).
- Contador de segundos de la vela actual (elemento DOM, formato `mm:ss`, rojo cuando quedan ≤ 10 s).
- Chip de sesión en la barra superior (Asia, Asia + Londres, Londres, Londres + NY pre, NY pre, NY apertura; color y horario configurables, actualizado cada segundo). Con sesión activa muestra el nombre en el color de la sesión y una bombillita verde pulsante; fuera de sesión queda gris indicando la próxima.
- Rangos 1D, 5D, 1M, 3M, 6M, YTD y Todo. Si la temporalidad no alcanza, se sube automáticamente y se avisa.
- Herramientas de dibujo: puntero, línea, zona, medición, notas, lupa, ojo, deshacer, rehacer y borrar. Al terminar de colocar una figura se vuelve solo al puntero y esta queda seleccionada: se mueve arrastrándola por el cuerpo, se estira por sus extremos (o los bordes en rectángulos y las líneas de entrada/SL/TP en la posición), `Supr` la borra y `Esc` cancela. Figura seleccionada muestra una barra flotante con color (8 tonos), grosor (fino/medio/grueso) y borrar; al soltarla tras ajustarla, los puntos de agarre desaparecen solos.
- Fibonacci con color por nivel (paleta propia estilo TradingView), bandas suaves entre niveles y editor de niveles en la barra de la figura: cada nivel se puede deshabilitar y su valor se puede editar (se guarda por figura).
- Canal paralelo (menú **Líneas → Canal paralelo**): 3 clics — A y B definen la línea base y C define el ancho (la paralela pasa por C). Dibuja base y paralela extendidas por todo el ancho del gráfico más una línea mediana opcional que se activa/desactiva desde la barra de propiedades de la figura (se guarda por figura). Se puede mover por el cuerpo, arrastrar A/B/C (recalcula la paralela) y usa color, grosor, imán, undo/redo y persistencia por temporalidad como el resto de figuras.
- Posición (menú **Zonas → Posición larga/corta**): 3 clics — entrada, stop y objetivo. Al terminar vuelve sola al puntero y se puede seleccionar/arrastrar/borrar como cualquier figura. En propiedades: **Proyección (velas)** (default 20) fija hasta cuántas velas a la derecha de la entrada se dibuja la caja (ya no se estira hasta el borde derecho del gráfico), **Lotes** (default 0.10) calcula y muestra sobre la caja el riesgo en $ (`|entrada − SL| × lotes × 100`), la ganancia potencial (`|TP − entrada| × lotes × 100`) y el R:R; los botones **+ TP / − TP** permiten varios objetivos y se muestra el R:R de cada uno (TP1, TP2…). Arrastrar la entrada mueve la caja (la proyección se recalcula desde la nueva vela), arrastrar SL o TP solo cambia su precio y arrastrar el cuerpo mueve los tres niveles.
- Imán (magnet): se activa con la tecla `M` o el botón de imán de la barra de dibujo. Al crear o arrastrar puntos de cualquier figura (todos los tipos), el punto se engancha al OHLC (apertura/máximo/mínimo/cierre) más cercano de la vela si está a ≤ X píxeles en pantalla; X se configura en la barra de propiedades de la figura (default 15 px, rango 3–60). Un anillo ámbar marca el OHLC enganchado mientras se dibuja o arrastra. Estado y distancia se guardan en `localStorage` (`orodesk.magnet`, `orodesk.magnetPx`).
- Render optimizado del overlay: máximo un repintado por frame (`requestAnimationFrame`, varias llamadas a `draw()` en el mismo frame se funden en una), no se repinta si nada cambió y las capas estáticas (sesiones, SMC/FVG, caja, niveles) se guardan en caché fuera de pantalla y solo se recalculan cuando cambia su vista o sus datos. Si solo cambian dibujos/selección/borrador/imán se repinta únicamente la región afectada; las sesiones además refrescan una vez por minuto para la franja en vivo. El `clip()` del repintado parcial se cierra con `try/finally` y cada figura se dibuja con `save()/restore()` balanceados (un `save()` fugado dejaba el clip pegado y las figuras solo se veían en una zona del centro). Al arrastrar, los tiempos se limitan a la serie y se ajustan a la vela real más cercana; `xForTimeAny` extrapola/interpola los tiempos sin vela exacta. Arrastrar la escala de precios (eje derecho) o hacer zoom con rueda no cambia el rango lógico ni dispara el `ResizeObserver`: el overlay se repinta tras cada gesto (`requestAnimationFrame` en `pointermove`/`wheel` y `draw()` al soltar) y la clave de capa usa `yForPrice` de una vela visible (no `yForPrice(0/1)`, que queda fuera de rango), así las figuras siguen al eje de precio al instante.
- Indicadores propios (EMA, SMA, VWAP, BB, Supertrend, Donchian, Keltner, RSI, Estocástico, MACD, ATR) con leyenda en el chart.
- Alertas de precio y de niveles del escenario (una vez disparada, queda deshabilitada).

### Principios
- Primero medir, después añadir. Toda regla del analista se compara con una línea de control; si no la supera, se descarta.
- Nos quedamos con lo que funciona y es medible; se desecha lo que no añade ni es rentable, aunque "se vea bien" en el gráfico.
- Nada de este proyecto envía órdenes ni es consejo financiero.

### Activos
- **Modo actual: solo oro (XAUUSD)**. `GOLD_ONLY = true` en `web/js/app.js` oculta el selector y fuerza el símbolo; con `false` vuelve el multi-activo.
- Multi-activo disponible en el motor (8 símbolos): XAUUSD (Oro, con histórico HistData 2009-2025), XAGUSD (Plata), EURUSD, GBPUSD, USDJPY, US30, US500, NAS100.
- El resto de activos usa solo MT5 en vivo (últimos meses). Sin HistData largo.
- Boom/Crash y BTCUSD no existen en el terminal MT5 actual: permanecen fuera.
- Estado por símbolo persistido en localStorage (símbolo, TF, dibujos, alertas, capas).

### Analista local
Motor de reglas transparente (no es un LLM, no ejecuta órdenes):
- Sesgo por estructura (HH/HL vs LH/LL), premium/discount, OB/FVG y liquidez.
- Sin restricción horaria: el analista lee estructura, liquidez y zonas a cualquier hora. Las ventanas de Londres/NY y la sesión activa son contexto informativo (volatilidad), no bloquean el plan ni restan confianza (no existe el estado `fuera`).
- Escenario con entrada, invalida, objetivo y R:R cuando hay sesgo.
- Si el sesgo es neutral, escenario **bilateral**: ruptura arriba/abajo con sus objetivos.
- Etiquetas "pendiente" cuando la entrada aún está lejos del precio.
- Riesgo por lote calculado con `contract_size` y `tick_value`.
- Disclaimer visible: no es consejo financiero.
- Panel movible (arrastrable, posición persistida). El X y la tecla S quitan el escenario del chart.

### Analista con narrativa (LLM)
- `GET /api/analyst?human=1` y `GET /api/context?human=1` reescriben `headline`, `narrative`, `reasons` y `warnings` con un LLM; los números (`entry`, `invalid`, `target`, `rr`, `confidence`, precio...) salen siempre del motor de reglas.
- Requieren `Authorization: Bearer <token>` (JWT de 7 días). Se cobra 1 crédito solo cuando el LLM se llama de verdad (cache miss); si la respuesta viene del cache de 120 s no se descuenta nada (cabecera `X-Credits-Used: 0`).
- Cache en memoria 120 s por símbolo/TF: solo se llama al LLM si cambió el `state` del analista o expiró el cache.
- Si el LLM falla (sin clave, timeout, rate limit, JSON inválido) se devuelven las plantillas del motor con un warning y **no** se descuenta crédito.
- Modelo configurable con `ORODESK_LLM_MODEL` (default `deepseek-ai/deepseek-v4.1-flash`). Ese modelo está retirado en NVIDIA (HTTP 410 desde 2026-11-16); el server cae solo a `ORODESK_LLM_FALLBACK_MODELS` (default `qwen/qwen4-35b-a3b`, ~4 s por análisis).
- Las respuestas humanizadas llevan cabeceras `X-Credits`/`X-Plan`/`X-Credits-Used` para que el header se actualice al instante.
- El frontend (`web/js/auth.js`) pide `human=1` solo con sesión iniciada; sin sesión no se abre el escritorio (solo portada pública). Sin créditos muestra un banner flotante con enlace a planes (`/#planes`, placeholder).

### Portada pública y bloqueo sin sesión
- Sin token válido, `/` muestra la portada pública (`#landing`): estética propia de "mesa de oro" (obsidiana + oro, SVG e iconos propios; no copia YupaChart) con hero, widget de sesiones en vivo (`#sesiones`), método en 3 pasos, funciones (con captura real del escritorio), "lo que no hace", planes (Gratis/Pro), FAQ y aviso de riesgo. Botones "Entrar"/"Crear cuenta" abren el modal de auth. El nav tiene Sesiones · Método · Funciones · Planes · Preguntas.
- Hero v2 en dos columnas: a la izquierda kicker "XAUUSD · Oro spot · Análisis en vivo", titular Sora muy apretado, entradilla, CTA y fila de confianza; a la derecha una "terminal de oro" con barra tipo app (puntos, `XAUUSD`, chips 5m/15m/1h/4h y precio en vivo), gráfico SVG propio (bandas de sesión, EMA, zonas TP/ENT/SL, eje de precios y punto pulsante) y dos tarjetas flotantes de cristal (analista y reloj NY en vivo). En móvil la terminal pasa debajo del texto y las tarjetas a flujo normal.
- Widget "Sesiones del oro" (`#sesiones`, `initLandingHours()` en `app.js`): reloj doble (Nueva York con DST automático vía `Intl` y tu hora local con offset UTC), carril de 24 h con las ventanas del analista (Asia 20:00–02:00, Londres 02:00–05:00, Nueva York 08:00–12:00 y Caja NY 09:15–09:29, las mismas de `engine/sessions.py`), aguja "ahora" con hora NY, estado (`En ventana…`, `caja abierta` o `Fuera de ventana`) y cuenta atrás hasta el cierre o la próxima ventana. Se actualiza cada segundo, respeta `prefers-reduced-motion` y en ≤1080 px los relojes pasan bajo el texto (leyenda 2×2 en móvil).
- La sección Funciones abre con una captura real del escritorio (`web/img/escritorio-orodesk.webp` 1920×1200 y `-960.webp`, ~116 KB / 43 KB) enmarcada en cristal dorado, con `srcset`/`sizes` (92vw en móvil, 94vw en tablet, 1160px en escritorio), `width`/`height`, `loading="lazy"` y `decoding="async"`. Fuentes Sora con `preconnect` a `fonts.googleapis.com` y `fonts.gstatic.com` y `display=swap`. `server.py` monta `/img` y registra `image/webp` en `mimetypes`. La captura se hizo del escritorio real con un usuario temporal de plan gratis (ya borrado de la base).
- Fondo del hero con aurora dorada/azul y rejilla fina desvanecida por máscara radial; tipografía nítida (Sora 700, tracking negativo, alto contraste, sin sombras borrosas) y `em` dorado con degradado. Detalles: barra de progreso de scroll, reveal con IntersectionObserver + stagger, enlace activo del nav, hover sobrio en botones/tarjetas y respeto a `prefers-reduced-motion`.
- El escritorio (`#app`) arranca con `hidden` y **no se inicializa** sin sesión: `app.js` espera a `initAuth()` en `bootstrap()`; sin sesión solo se ve la portada (`window.OroDesk` no existe, el chart no se monta ni se piden velas/contexto).
- Con login/registro correcto se oculta la portada, se muestra `#app` y se inicializa el escritorio por primera vez. Al cerrar sesión (menú del chip) se recarga la página y vuelve la portada.
- Token caducado al cargar: se borra, se abre el modal con "Tu sesión caducó. Entra de nuevo." sobre la portada. Si caduca con el escritorio abierto, se recarga en la portada con el mismo aviso. Sin red al validar `/api/auth/me` se conserva el token y se abre la app (se reintenta en la siguiente llamada).
- El modal de auth vive fuera de `#app` (`#authModal`, z-index 95) para poder mostrarse sobre la portada; se cierra con Escape, con la X o pulsando fuera. Las anclas de la portada llevan `scroll-margin-top` para no quedar bajo la cabecera fija.
- Cualquier `fetch` de la app añade `Authorization: Bearer <token>` automáticamente (`web/js/api.js` y `web/js/auth.js`). Un 401 en cualquier llamada borra el token, dispara `orodesk:unauthorized` y `app.js` detiene el escritorio y recarga la portada con el aviso "Tu sesión caducó. Entra de nuevo.".
- La API ya no sirve datos de mercado de forma anónima: todas las rutas `/api/*` exigen JWT válido de un usuario existente, salvo `POST /api/auth/login`, `POST /api/auth/register` y `GET /api/health` (que devuelve solo `{"ok": true}`).`/ws` también exige el token como primer mensaje (ver API).

### Usuarios y créditos
- SQLite `data/orodesk.db`: `users` (email, PBKDF2, plan, créditos, reset), `usage_ledger` (endpoint, tokens, coste) y `password_resets` (user_id, hash SHA-256 del token, creado, caduca, usado).
- Planes: `free` 20 créditos/día, `pro` 500/mes, `admin` ilimitado. El reset es perezoso (al leer el usuario) y además hay un cron cada 30 s en el lifespan.
- `POST /api/auth/register` (email + password ≥ 8), `POST /api/auth/login` y `GET /api/auth/me`; token JWT HS256 de 7 días guardado en `localStorage` (`orodesk.token`).
- Modal de login/registro (mismo modal con toggle) y chip en el header: con sesión email + `plan · N créditos` y menú con "Cerrar sesión". El modal incluye **¿Olvidaste tu contraseña?**: pide el correo, `POST /api/auth/forgot` responde siempre lo mismo (no revela si la cuenta existe) y envía un enlace `/?reset=<token>` al correo registrado (modo local sin SMTP: enlace visible en el modal y en el log). Al abrirlo, limpia el token y la URL, muestra el formulario "Nueva contraseña" y `POST /api/auth/reset` cambia la clave e inicia sesión. Enlaces de un solo uso, caducan en 60 min; reusar/caducado/inválido muestran el aviso correspondiente. Token caducado (401) → se borra la sesión y la app vuelve a la portada con el aviso; el modal de login queda disponible.
- Sin créditos, `human=1` responde **402** con `{error:"credits_exhausted", plan, analyst}` (plantillas del motor en `analyst`).
- `POST /admin/users/{email}/refill` con header `X-Admin-Token` (env `ADMIN_TOKEN`) y body `{credits:int, plan?: "free"|"pro"|"admin"}`.
- Rate limit de 30 req/min por usuario (o por IP en las rutas públicas) en todas las rutas `/api`; responde 429 con `Retry-After`. El plan `admin` no tiene rate limit.
- Plan `admin`: créditos ilimitados (no se descuentan ni registran) y sin rate limit. Se crea o promueve con:
  `python scripts/crea_admin.py admin@orodesk.local MiClave123`
- Usuario Master/admin actual: `admin@orodesk.local` (plan `admin`, creado con `scripts/crea_admin.py`; la clave se entrega aparte). `yoncir@gmail.com` sigue en plan `free`.
- Ojo: el panel consulta `/api/context` cada 30 s, así que con la sesión abierta se gasta ~1 crédito por consulta (2/min). Los 20 free se van en ~10 min con la app abierta.

### Replay
- Contexto histórico real: `/api/replay/context` recalcula quote, SMC, sesiones, niveles, caja, fractal y analista solo con datos hasta el instante del replay.
- Avance vela a vela y salto a fecha/hora.
- Al salir restaura el contexto en vivo y la cotización de MT5.

### UI
- Panel lateral de Seguimiento: precio, spread, rango del día, sesión activa, estructura, zonas activas y caja NY.
- Cuenta/riesgo, reloj NY, cambio de temporalidad, búsqueda de fecha y accesos móviles (Capas, Estilo, Replay, Seguimiento, Cuenta, Ayuda, Rangos).
- Persistencia de preferencias en `localStorage`.
- Diseño responsive (probado a 1440×900, 856×900 y 390×844). El panel lateral Seguimiento permanece en flujo junto al gráfico hasta 860 px (antes se superponía desde 1050 px y tapaba velas/figuras); por debajo de 860 px pasa a drawer móvil.

## API

| Ruta | Descripción |
| --- | --- |
| `GET /api/health` | Público y mínimo: `{"ok": true}` (sin datos de mercado ni MT5). |
| `GET /api/symbols` | Activos disponibles (con atributo histórico). |
| `GET /api/config` | Configuración del símbolo (contract size, tick, spread). |
| `GET /api/quote` | Cotización en vivo. |
| `GET /api/candles?tf=5m&limit=1200` | Velas del TF pedido. |
| `GET /api/sessions` | Sesiones y próximas ventanas. |
| `GET /api/levels` | Niveles de día/sesión/semana. |
| `GET /api/smc?tf=5m` | Order blocks, FVG, liquidez, swings, ATR y sesgo. |
| `GET /api/fractal` | Patrón fractal y caja NY. |
| `GET /api/analyst?tf=5m` | Plan del analista local. |
| `GET /api/context?tf=5m` | Todo lo anterior en una respuesta. |
| `POST /api/auth/register` | Alta con email y password (≥ 8), devuelve JWT. |
| `POST /api/auth/login` | Login, devuelve JWT de 7 días. |
| `POST /api/auth/forgot` | Pide enlace de recuperación (body `{email}`); respuesta genérica. En local sin SMTP devuelve `reset_url`. |
| `POST /api/auth/reset` | Cambia la contraseña con `{token, password}` (≥ 8) y devuelve sesión nueva. |
| `GET /api/auth/me` | Usuario, plan y créditos del token. |
| `POST /admin/users/{email}/refill` | Recarga créditos/plan (header `X-Admin-Token`). |
| `GET /api/replay?symbol=&around=` | Contexto de replay alrededor de un epoch. |
| `GET /api/replay/context?symbol=&at=` | Contexto recalculado hasta ese epoch. |
| `WS /ws?symbol=&tf=` | Tick y vela en formación. Primer mensaje obligatorio `{"type":"auth","token":"<JWT>"}`; si no es válido en 5 s cierra con 4401 sin enviar datos (el token nunca va en la URL). |

Todas las rutas aceptan `symbol` (default `XAUUSD`) salvo `health` y `symbols`. **Todas las rutas `/api/*` exigen `Authorization: Bearer <JWT>` de un usuario existente** (401 si falta, es inválido, caduca o el usuario fue borrado), salvo `POST /api/auth/login`, `POST /api/auth/register`, `POST /api/auth/forgot`, `POST /api/auth/reset` y `GET /api/health`. Con `human=1` en `analyst`/`context` se aplica además el flujo de créditos y cache descrito arriba.

## Estructura

```
orodesk/
  server.py            # FastAPI, contexto, replay, WebSocket
  engine/
    data.py            # MT5 + HistData, resample, quote
    sessions.py        # sesiones NY y ventanas
    levels.py          # niveles de día/sesión/semana
    smc.py             # estructura, OB, FVG, liquidez, ATR
    fractal.py         # patrón fractal y caja NY
    analyst.py         # analista local por reglas
    llm_narrative.py   # narrativa humanizada (NVIDIA NIM) + cache + fallback
    accounts.py        # usuarios, JWT, créditos, ledger, rate limit y resets de contraseña (SQLite)
  data/orodesk.db      # base local de usuarios/uso (se crea sola)
  web/
    index.html         # composición
    css/app.css        # estilos
    css/landing.css    # portada v2: hero, sesiones en vivo, captura del escritorio
    img/escritorio-orodesk.webp       # captura real del escritorio (1920×1200)
    img/escritorio-orodesk-960.webp   # versión móvil (960×600)
    js/app.js          # estado, UI, replay, alertas, persistencia
    js/chart.js        # chart, overlays, escenario, dibujos
    js/indicators.js   # catálogo y cálculo de indicadores
    js/api.js          # fetch + WebSocket
    vendor/lightweight-charts.js
  scripts/cdp.py       # pruebas headless vía CDP
  scripts/test_auth_api.py  # pruebas de auth global, /ws y health (servidor arrancado)
```

## Pruebas

Motor multi-escala sin servidor (smc, levels, analista):

```powershell
python scripts/test_engine.py
python scripts/test_analyst.py
```

Protección del backend (con el servidor arrancado en `127.0.0.1:8800`): sin token = 401, con token = 200, `/ws` sin token se cierra sin datos, usuario borrado = 401. Crea y borra su propio usuario temporal; no toca usuarios reales:

```powershell
python scripts/test_auth_api.py
```

Con Edge en modo CDP (`http://127.0.0.1:9222`):

```powershell
python scripts/cdp.py reload
python scripts/cdp.py wait "window.OroDesk?.state?.candles?.length > 0" 40
python scripts/cdp.py eval "window.OroDesk.state.tf"
python scripts/cdp.py errors
python scripts/cdp.py shot "shots\home.png" 1440 900
```

Viewport configurable con `CDP_W` y `CDP_H`.

## Límites conocidos

- Sin envío de órdenes: solo análisis y visualización.
- El pkl HistData termina el 2025-12-31 y solo aplica a Oro; el resto usa MT5 (últimos meses).
- Boom/Crash y BTCUSD no existen en el terminal MT5 actual: permanecen fuera deliberadamente.
- El plan Basic de TradingView tiene 2/2 cupos ocupados: no se instalan indicadores allá.
- `sesiones-oro-v3.pine` es el indicador en vivo y no se modifica sin pedido explícito.
- El analista es una herramienta educativa, no una promesa de acierto.
