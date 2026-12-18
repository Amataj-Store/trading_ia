# OroDesk - Resumen de implementación

## Iteración 17/12/2026 (tarde): capas, analista sin horario y recuperación de contraseña

### 1. Capas del gráfico (`web/js/chart.js`)
- **FVG independiente de SMC**: `_drawSmc` usa `showFvg = layers.fvgs !== false` (antes exigía `showSmc`); `_layerKeys` calcula la clave `smc` si `smc` o `fvgs` están activos, con toggles dentro de la clave para forzar repintado. FVG con borde punteado y etiqueta `FVG+`/`FVG-`; OB con borde y etiqueta.
- **SMC visible en cualquier TF**: además de OB/FVG, la capa SMC dibuja eventos BOS/CHoCH (nivel prolongado punteado + etiqueta), liquidez EQH/EQL (`×n`), swings con etiquetas HH/LH/HL/LL/SH/SL y puntos de swing. Todo en overlay con `xForTime` (las velas visibles sí coinciden) y sin depender de `markersApi` filtrado por `valid`.
- **Fractales en overlay** (`_drawFractal`, nueva clave `fractal` en `_layerKeys`/`frameKey`/`staticChanged`/`_stats`): todas las señales del rango visible, ancladas a la vela más cercana por tiempo (funciona en 15m, 1h…), marca `F` cian (long) / rosa (short) con punto y raya junto al mínimo/máximo.
- **Caja NY**: `xForTimeAny` para inicio/fin; si la caja es estrecha se prolongan máximo/mínimo hasta el borde derecho con línea punteada y etiqueta `CAJA NY`.
- `_applyMarkers` deja los marcadores nativos vacíos (se pintan en el overlay).
- Validado con CDP en 5m, 15m y 1h: sesiones 631850 px, SMC 2475, FVG 308, niveles 7772, fractal 548, caja 2036 de píxeles no vacíos en el overlay; sin errores de consola; defaults intactos.

### 2. Analista sin restricción de sesión (`engine/analyst.py`, `web/js/app.js`)
- Eliminados: `in_window` como condición de `tradeable`, `conf -= 18` fuera de Londres/NY, ítem "Sesión activa" en confluencia, warnings "Fuera de Londres/NY" y "Confluencia baja" con `in_window`, rama `state = "fuera"` y su narrativa.
- `session.name` pasa a `"Sin sesión activa"` cuando no hay sesión (antes `"Fuera"`); `reasons` dice `Sesión: ninguna activa`. `in_window` se conserva solo como dato informativo en `/api/analyst`.
- `app.js`: eliminadas ramas `fuera` en `renderAnalyst`, `planCardHtml` y `renderAnalystMini`; la respuesta de chat sobre sesiones explica que Londres/NY son contexto de volatilidad, no restricción. `onAuthChange` arranca la app también tras `reset`.
- `scripts/test_analyst.py`: caso 6 comprueba que el resultado (state, tradeable, confidence) es idéntico con y sin sesión activa y que no aparece `state="fuera"` ni warning "Fuera de Londres/NY". PASS.

### 3. Recuperación de contraseña
- `engine/accounts.py`: tabla `password_resets` (id, user_id, token_hash SHA-256 único, created_at, expires_at, used_at) + índice; `RESET_TTL = 3600`; `create_password_reset(email, now, ttl)` invalida los enlaces vigentes del usuario e inserta el nuevo (solo devuelve el token en claro, en la base queda el hash); `reset_password(token, new_password, now)` valida token/uso/caducidad, cambia el PBKDF2 y marca todos los tokens del usuario como usados. `get_user_by_id`/`reset_password` no aplican reset de créditos al devolver el usuario.
- `server.py`: `POST /api/auth/forgot` y `POST /api/auth/reset` añadidos a `_PUBLIC_API_PATHS`. `forgot` responde mensaje genérico exista o no la cuenta; envía el correo con `smtplib` (`SMTP_HOST/PORT/USER/PASS/FROM/TLS`, `ORODESK_PUBLIC_URL`, `EmailMessage`); sin SMTP o si falla el envío, en local (`127.0.0.1`) y con `ORODESK_DEV_RESET` (default activo) devuelve `reset_url = /?reset=<token>` como fallback de desarrollo y lo registra en el log; nunca expone el enlace a clientes remotos. Bug corregido: `urllib.parse.quote` se importaba como `quote` y la ruta `/api/quote` lo sombreaba; ahora es `urlquote`. `reset` devuelve JWT + usuario (sesión nueva) y errores 400 con detalle en español.
- `web/index.html`, `web/js/auth.js`, `web/css/app.css`: botón "¿Olvidaste tu contraseña?" en el modal, modo `forgot` (solo email), modo `reset` (solo nueva contraseña, `autocomplete="new-password"`), nota con enlace en local, limpieza de `?reset=` en la URL, `openAuthModal`, y tras reset `closeAuthModal` + `onAuthChange({type:"reset"})` que arranca el escritorio. `takeResetTokenFromUrl()` en `initAuth()`.
- `scripts/test_auth_api.py`: +8 checks (forgot genérico, enlace local, correo inexistente sin enlace, token inválido, contraseña corta, reset válido, reuso, login viejo/nuevo, caducado); limpia `password_resets` al borrar el usuario temporal. Todos PASS.

### 4. Assets y docs
- Versión de assets `?v=20261217-29` en `index.html` e imports de `app.js`, `chart.js`, `indicators.js`, `vsessions.js` (incluido `auth.js` que ya colgaba de `app.js`).
- `README.md` y `ESPECIFICACION.md` actualizados (capas, analista sin horario, recuperación de contraseña, SMTP, API).
- Pruebas manuales CDP: modal login → forgot → enlace → nueva contraseña → app iniciada; reuso del enlace muestra "Ese enlace ya se usó"; login viejo 401, nuevo 200; cero errores de consola. Usuarios temporales borrados.

---

# OroDesk - Iteración de Portada "Mesa de Oro" v2

## Fecha
17 de diciembre de 2026

## Objetivo
Rediseño de la portada pública (intro antes de login) de OroDesk tomando como referencia TradingView, BabyPips (market hours) y la nitidez de YupaChart, avanzando de menos a más sin copiar diseños genéricos.

## Cambios Realizados

### 1. `web/css/landing.css` (v5)
- **Widget `#sesiones`**: reloj doble (NY + hora local con offset UTC), carril de 24h con aguja "ahora", estado dinámico (`En ventana / Fuera / caja abierta`) y cuenta atrás.
- **Diseño adaptativo**: ≤1080px los relojes pasan bajo el texto; móvil leyenda 2×2; `prefers-reduced-motion` respeta sin animaciones.
- **Mejoras visuales**: separadores `lnd-meta` ajustados, `lnd-float` con sombras refinadas, `lnd-card` y `lnd-band` con colores actualizados.
- **Fondo hero**: aurora dorada/azul con rejilla fina por máscara radial.
- **Bumpeo de versión**: `landing.css?v=4` → `landing.css?v=5`.

### 2. `web/index.html`
- Nav principal añadido con enlace **Sesiones** (`#sesiones`).
- Hero CTA actualizado con textos alineados a la referencia.
- Captura del escritorio integrada en sección **Funciones** con `srcset`, `sizes`, `loading="lazy"` y `decoding="async"`:
  - `web/img/escritorio-orodesk.webp` (1920×1200, ~116 KB)
  - `web/img/escritorio-orodesk-960.webp` (960×600, ~43 KB)
- Script `app.js?v=20261216-26`.

### 3. `web/js/app.js`
- **`initLandingHours()`**: nueva función que inicializa el widget de sesiones:
  - Relojes: `Intl.DateTimeFormat` con `timeZone: "America/New_York"` para NY y offset UTC para hora local.
  - Aguja "ahora" que se mueve cada segundo sobre el carril 24h.
  - Estado: `En ventana: X`, `caja abierta` o `Fuera de ventana`.
  - Cuenta atrás hasta cierre o próxima ventana.
  - Reseteo automático en `prefers-reduced-motion`.
- **`initLandingFx()`**: ahora llama a `initLandingHours()` al iniciar.
- Layout responsivo ajustado para móvil y tablets.

### 4. `server.py`
- Monta endpoint `/img` con `StaticFiles` para servir las capturas WebP.
- Registra `mimetypes.add_type("image/webp", ".webp")` para que el navegador identifique el tipo MIME correcto.

### 5. `web/img/escritorio-orodesk.webp` / `-960.webp`
- Captura real del escritorio OroDesk tomada con usuario temporal plan gratis (ya borrado de la base de datos).
- Peso: 116 KB (2×) y 43 KB (960).

### 6. `README.md` y `ESPECIFICACION.md`
- **README.md**: actualizada con descripción del widget de sesiones, captura del escritorio, y nueva estructura de assets en `web/img/`.
- **ESPECIFICACION.md**: añadidos criterios de aceptación detallados:
  - Widget sesiones: reloj NY con DST, hora local, aguja, estado, próxima ventana.
  - Sección Funciones con captura real servida desde `/img`.
  - Portada anónima sin token → solo `#landing`, `#app` hidden.
  - Precisión numérica y rangos largos.

### 7. Base de datos `data/orodesk.db`
- Solo 2 usuarios: `yoncir@gmail.com` (free) y `admin@orodesk.local` (admin).
- Sin usuarios test residual (`test_auth_*` eliminado).

### 8. Sin cambios en dependencias legacy
- No se tocó `sesiones-oro-v3.pine` ni `MEMORIA-ORO.md` (solo lectura).
- Backend ya endurecido: JWT global, `/ws` con token, health `{"ok": true}`.

## Verificación
- ✅ 27/27 pruebas `test_auth_api.py` pasaron (sin token 401, con token 200, token inválido/borrado 401, `/ws` sin token cierra en 5s, `/ws` con token recibe tick).
- ✅ Sin errores de consola en 1440×900 y 390×844 (verificado con scripts CDP Edge headless).
- ✅ Widget sesiones activo: reloj NY/DST, hora local, carril 24h, aguja, estado y cuenta atrás.
- ✅ Portada anónima: sin token → solo `#landing` visible, `#app` hidden, `init()` no se ejecuta.
- ✅ Login admin → `#app` + feed MT5; Logout → portada limpia.
- ✅ Sin subir `.env` ni `.db`.

## Próximos pasos (opcionales)
- Añadir atajos de teclado rápidos en la portada (V/L/R/M/Esc).
- Expandir widget sesiones con selector de superposición (Asia+Londres, Londres+NY pre) y modo "solo activa".
- Integrar narrativa del analista directamente en el hero.

## Actualización 17-dic-2026 (tarde) — figuras del gráfico, responsive y repaso de portada

### 1. `web/js/chart.js` — overlay siempre sincronizado
- **Bug del eje de precio**: `_layerKeys` calculaba `yview` con `yForPrice(0)`/`yForPrice(1)` (precios fuera de rango que devolvían `null`/valores gigantes), así que `renderNow` hacía *skip* y las figuras se quedaban con las coordenadas viejas al arrastrar la escala vertical. Ahora `yview` usa `yForPrice(low/high)` de una vela visible (según el rango lógico).
- **Repintado en vivo**: con el botón pulsado sobre el chart, cada `pointermove` agenda un `requestAnimationFrame` que llama a `draw()` después de que lightweight-charts actualice la escala; `wheel` hace lo mismo (zoom con rueda) y `pointerup`/`pointercancel` repintan al soltar. El tick de 1 s sigue como red de seguridad.
- Resultado: al arrastrar el eje de precio (y al soltar) las figuras siguen a las velas en el mismo frame; el zoom con rueda y el redimensionado de ancho siguen funcionando.

### 2. `web/css/app.css` — panel lateral sin tapar el gráfico
- Eliminada la regla `≤1050px` que sacaba `.side` del flujo (`position:absolute`) y lo superponía al chart: al estrechar la ventana tapaba velas y figuras de la derecha. Ahora el panel sigue en flujo hasta 860 px (ancho 286 px); por debajo de 860 px pasa a drawer móvil (`mobile-show`).

### 3. `web/index.html` / portada
- `sizes` de la captura del escritorio afinado: `(max-width: 680px) 92vw, (max-width: 1080px) 94vw, 1160px` (antes en tablet DPR 1 pedía la imagen de 1920 px).
- `preconnect` añadido a `fonts.googleapis.com` (ya estaba el de `fonts.gstatic.com`); Sora 600/700 con `display=swap`.
- Repaso visual en 1440, 856 y 390 (DPR 2): sin overflow horizontal, fuentes cargadas, SVG y captura WebP nítidos, sin errores de consola. Se mantiene el diseño existente (no se rehízo la portada).

### 4. Versión de assets
- `app.css`, `app.js`, `chart.js`, `indicators.js`, `vsessions.js` y sus imports → `?v=20261217-28`; `landing.css?v=5` sin cambios.

### 5. Verificación
- Arrastre vertical del eje de precio (CDP, Edge headless): bbox del overlay y `drect` coinciden en `base`, `mid`, `120 ms` y tras soltar (`y 210.45→245.79`, overlay `138–210 → 188–246`), sin esperar al tick de 1 s.
- Redimensionado real de ventana (`Browser.setWindowBounds` 1440→1300→1150→1060→1000→940→860→1000→1200→1440): `barSpacing` constante, figuras con el mismo ancho (74 px) y sin quedar bajo el panel; a 860 px pasa a layout móvil.
- 27/27 `scripts/test_auth_api.py`; usuarios de prueba limpios; sin cambios en `.env`, `sesiones-oro-v3.pine` ni `MEMORIA-ORO.md`.
