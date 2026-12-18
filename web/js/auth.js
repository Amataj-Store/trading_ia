// Cuenta OroDesk: login/registro, JWT en localStorage, créditos y cabecera.
// La lectura automática (contexto con el motor) es gratis; solo se cobra
// 1 crédito por respuesta de chat con el analista. X-Credits llega en cada
// respuesta, así el contador se actualiza al instante (sin esperar /me).

const TOKEN_KEY = "orodesk.token";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let tokenValue = readToken();
let user = null;
let mode = "login";
let resetTokenValue = "";
let initialized = false;
let busy = false;
let changeCb = () => {};

function readToken() {
  try { return localStorage.getItem(TOKEN_KEY) || null; } catch { return null; }
}

function writeToken(t) {
  try {
    if (t) localStorage.setItem(TOKEN_KEY, t);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {}
}

function setSession(t, u) {
  tokenValue = t || null;
  writeToken(tokenValue);
  user = u || null;
}

function clearSession() {
  tokenValue = null;
  user = null;
  writeToken(null);
}

export function token() { return tokenValue; }
export function currentUser() { return user; }
export function onAuthChange(cb) { changeCb = typeof cb === "function" ? cb : () => {}; }
function notify(ev) { try { changeCb(ev || {}); } catch (e) { console.warn("auth", e); } }

function fmtCredits(n, plan) {
  const v = Number(n);
  if (!Number.isFinite(v)) return "— créditos";
  if (plan === "admin") return "∞ créditos";
  return v === 1 ? "1 crédito" : `${v} créditos`;
}

function request(url, { method = "GET", withAuth = true, body = null } = {}) {
  const headers = {};
  if (withAuth && tokenValue) headers.Authorization = `Bearer ${tokenValue}`;
  if (body != null) headers["Content-Type"] = "application/json";
  return fetch(url, { method, cache: "no-store", headers, body }).then(async (r) => {
    let data = null;
    try { data = await r.json(); } catch {}
    return { ok: r.ok, status: r.status, data, headers: r.headers };
  });
}

/* ------------------------------------------------------------------ modal */

function setMode(next) {
  mode = ["login", "register", "forgot", "reset"].includes(next) ? next : "login";
  const isLogin = mode === "login";
  const isRegister = mode === "register";
  const isForgot = mode === "forgot";
  const isReset = mode === "reset";
  const $t = $("authTitle");
  if (!$t) return;
  const titles = {
    login: ["Entrar a OroDesk", "Análisis humanizado y créditos"],
    register: ["Crear cuenta", "20 créditos gratis al día"],
    forgot: ["Recuperar contraseña", "Te enviamos un enlace a tu correo"],
    reset: ["Nueva contraseña", "Elige una contraseña nueva para tu cuenta"]
  };
  $t.textContent = titles[mode][0];
  $("authSub").textContent = titles[mode][1];
  $("authSubmit").textContent = isLogin ? "Entrar" : isRegister ? "Crear cuenta" : isForgot ? "Enviar enlace" : "Guardar contraseña";
  $("authSwitchText").textContent = isLogin ? "¿Todavía no tienes cuenta?" : isForgot ? "¿Recordaste tu contraseña?" : isReset ? "¿Prefieres entrar con otra cuenta?" : "¿Ya tienes cuenta?";
  $("authSwitch").textContent = isLogin ? "Crear cuenta" : "Entrar";
  $("authSwitch").hidden = false;
  $("authEmailField").hidden = isReset;
  $("authPasswordField").hidden = isForgot;
  $("authPasswordLabel").textContent = isReset ? "Nueva contraseña" : "Contraseña";
  const forgotBtn = $("authForgot");
  if (forgotBtn) {
    forgotBtn.hidden = !(isLogin || isReset);
    forgotBtn.textContent = isReset ? "Pedir un enlace nuevo" : "¿Olvidaste tu contraseña?";
  }
  const pw = $("authPassword");
  pw.autocomplete = isRegister || isReset ? "new-password" : "current-password";
  pw.placeholder = isForgot ? "" : (isReset ? "Nueva contraseña (mín. 8)" : isLogin ? "Tu contraseña" : "Mínimo 8 caracteres");
  // En recuperación/reset el email solo se necesita si hay que pedir el enlace.
  if (isReset) pw.placeholder = "Nueva contraseña (mín. 8 caracteres)";
  hideAuthError();
  hideAuthNote();
}

function showAuthError(msg, warn = false) {
  const el = $("authError");
  if (!el) return;
  el.textContent = msg || "";
  el.hidden = !msg;
  el.classList.toggle("warn", !!warn);
}

function hideAuthError() { showAuthError(""); }

function showAuthNote(html) {
  const el = $("authNote");
  if (!el) return;
  el.innerHTML = html || "";
  el.hidden = !html;
}

function hideAuthNote() {
  const el = $("authNote");
  if (!el) return;
  el.innerHTML = "";
  el.hidden = true;
}

export function openAuthModal(nextMode = "login", notice = "") {
  setMode(nextMode);
  const m = $("authModal");
  if (!m) return;
  m.hidden = false;
  if (notice) showAuthError(notice, true);
  setTimeout(() => {
    try {
      const target = mode === "reset" ? $("authPassword") : $("authEmail");
      target?.focus();
    } catch {}
  }, 30);
}

function closeAuthModal() {
  const m = $("authModal");
  if (m) m.hidden = true;
}

/* ------------------------------------------------------------------ cabecera */

function renderAuthUI() {
  const btn = $("authBtn");
  if (!btn) return;
  const logged = !!tokenValue;
  btn.classList.toggle("anon", !logged);
  if (!logged) {
    btn.innerHTML = '<svg class="ico"><use href="#i-user"/></svg><span>Iniciar sesión</span>';
    btn.title = "Entrar o crear cuenta";
  } else {
    const mail = user?.email || "Cuenta";
    const plan = user ? `${user.plan} · ${fmtCreditsHeader(user.credits, user.plan)}` : "cargando…";
    btn.innerHTML = `<svg class="ico"><use href="#i-user"/></svg>
      <span class="auth-lines"><span class="auth-mail">${esc(mail)}</span><span class="auth-plan">${esc(plan)}</span></span>`;
    btn.title = user ? `${mail} · plan ${user.plan}` : "Cuenta";
  }
  const menu = $("authMenu");
  if (menu && menu.hidden === false) {
    $("authMenuEmail").textContent = user?.email || "—";
    $("authMenuPlan").textContent = user ? `${user.plan} · ${fmtCreditsHeader(user.credits, user.plan)}` : "—";
  }
}

function setCredits(credits, plan) {
  if (!tokenValue) return;
  if (!user) user = { email: "", plan: plan || "free", credits: Number(credits) || 0 };
  user.credits = Number(credits) || 0;
  if (plan) user.plan = plan;
  renderAuthUI();
}
function fmtCreditsHeader(n, plan) {
  const v = Number(n);
  if (!Number.isFinite(v)) return "— créditos";
  if (plan === "admin") return "∞ créditos";
  return v === 1 ? "1 crédito" : `${v} créditos`;
}

function applyCreditHeaders(res) {
  const raw = res?.headers?.get?.("x-credits");
  if (raw == null) return;
  const n = Number(raw);
  if (!Number.isFinite(n)) return;
  setCredits(n, res.headers.get("x-plan"));
}

/* ------------------------------------------------------------------ banner 402 */

export function showCreditsBanner() {
  const b = $("creditsBanner");
  if (b) b.hidden = false;
}

export function hideCreditsBanner() {
  const b = $("creditsBanner");
  if (b) b.hidden = true;
}

/* ------------------------------------------------------------------ sesión */

function expireSession() {
  const had = !!tokenValue;
  clearSession();
  renderAuthUI();
  hideCreditsBanner();
  if (had) {
    notify({ type: "expired" });
    openAuthModal("login", "Tu sesión caducó. Entra de nuevo.");
  }
}

async function loadProfile() {
  try {
    const res = await request("/api/auth/me");
    if (res.ok && res.data?.user) {
      setSession(tokenValue, res.data.user);
      renderAuthUI();
      return "ok";
    }
    if (res.status === 401) { expireSession(); return "invalid"; }
    return "network";
  } catch {
    // Sin red: se conserva el token y se reintenta en la próxima llamada.
    return "network";
  }
}

function authErrorMessage(status, data) {
  const code = data?.error || "";
  if (status === 429) return "Demasiados intentos. Espera un minuto.";
  if (status === 401) return "Email o contraseña incorrectos.";
  if (code === "email_taken") return "Ese email ya tiene cuenta. Prueba a entrar.";
  if (code === "password_too_short") return "La contraseña necesita al menos 8 caracteres.";
  if (code === "password_too_long") return "La contraseña es demasiado larga.";
  if (code === "invalid_email") return "Ese email no parece válido.";
  if (code === "invalid_token") return "El enlace de recuperación no es válido. Pide uno nuevo.";
  if (code === "token_expired") return "El enlace caducó (60 minutos). Pide uno nuevo.";
  if (code === "token_used") return "Ese enlace ya se usó. Pide uno nuevo.";
  if (typeof data?.detail === "string" && data.detail) return data.detail;
  return status ? `Error ${status}. Inténtalo otra vez.` : "No se pudo conectar con el servidor.";
}

async function submitAuth(e) {
  e.preventDefault();
  if (busy) return;
  const email = ($("authEmail")?.value || "").trim();
  const password = $("authPassword")?.value || "";
  const isForgot = mode === "forgot";
  const isReset = mode === "reset";
  if (!isReset && !email) { showAuthError("Escribe tu email."); $("authEmail").focus(); return; }
  if (isReset && !resetTokenValue) {
    showAuthError("El enlace de recuperación no es válido. Pide uno nuevo.");
    return;
  }
  if (!isForgot) {
    if (!password) {
      showAuthError(isReset ? "Escribe tu nueva contraseña." : "Escribe tu contraseña.");
      $("authPassword").focus();
      return;
    }
    if ((mode === "register" || isReset) && password.length < 8) {
      showAuthError("La contraseña necesita al menos 8 caracteres.");
      $("authPassword").focus();
      return;
    }
  }
  busy = true;
  const btn = $("authSubmit");
  if (btn) btn.disabled = true;
  hideAuthError();
  hideAuthNote();
  try {
    if (isForgot) {
      const res = await request("/api/auth/forgot", {
        method: "POST",
        withAuth: false,
        body: JSON.stringify({ email }),
      });
      if (!res.ok) { showAuthError(authErrorMessage(res.status, res.data)); return; }
      const msg = res.data?.message || "Si ese correo tiene cuenta en OroDesk, te enviamos un enlace para restablecer la contraseña.";
      const link = res.data?.reset_url
        ? `<br><a href="${esc(res.data.reset_url)}">Abrir enlace de recuperación</a> <span style="opacity:.75">(modo local sin SMTP)</span>`
        : "";
      showAuthNote(`${esc(msg)}${link}`);
      return;
    }
    if (isReset) {
      const res = await request("/api/auth/reset", {
        method: "POST",
        withAuth: false,
        body: JSON.stringify({ token: resetTokenValue, password }),
      });
      if (!res.ok) { showAuthError(authErrorMessage(res.status, res.data)); return; }
      resetTokenValue = "";
      $("authPassword").value = "";
      if (res.data?.access_token) {
        setSession(res.data.access_token, res.data.user || null);
        closeAuthModal();
        hideCreditsBanner();
        renderAuthUI();
        notify({ type: "reset" });
      } else {
        setMode("login");
        showAuthNote("Contraseña actualizada. Entra con tu nueva contraseña.");
      }
      return;
    }
    const res = await request(mode === "login" ? "/api/auth/login" : "/api/auth/register", {
      method: "POST",
      withAuth: false,
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) { showAuthError(authErrorMessage(res.status, res.data)); return; }
    if (!res.data?.access_token) { showAuthError("Respuesta inesperada del servidor."); return; }
    setSession(res.data.access_token, res.data.user || null);
    $("authPassword").value = "";
    closeAuthModal();
    hideCreditsBanner();
    renderAuthUI();
    notify({ type: mode });
  } catch {
    showAuthError("No se pudo conectar con el servidor.");
  } finally {
    busy = false;
    if (btn) btn.disabled = false;
  }
}

function logout() {
  clearSession();
  const menu = $("authMenu");
  if (menu) menu.hidden = true;
  closeAuthModal();
  hideCreditsBanner();
  renderAuthUI();
  notify({ type: "logout" });
}

/* ------------------------------------------------------------------ contexto */

// Pide /api/context (o /api/analyst). El backend exige JWT en todas las rutas
// /api; si caduca, se cierra la sesión y se vuelve a la portada. La lectura
// automática es gratis (sin human=1): solo el chat cobra.
export async function fetchContext(path) {
  const had = !!tokenValue;
  let res;
  try {
    res = await request(path, { withAuth: had }) /* sin human=1: la lectura automática es gratis; la IA solo se cobra al preguntar */;
  } catch (e) {
    return { ok: false, status: 0, data: null, error: e, headers: null };
  }
  if (res.status === 401 && had) {
    expireSession();
  }
  applyCreditHeaders(res);
  if (res.status === 402) {
    setCredits(0);
    showCreditsBanner();
  } else if (res.ok) {
    hideCreditsBanner();
  }
  return res;
}

export function creditsLeft() {
  if (!user) return 0;
  return user.plan === "admin" ? Infinity : Number(user.credits) || 0;
}

// Chat 1 a 1 con el analista: cuesta 1 crédito por respuesta. Con 402 se avisa;
// el gráfico y las herramientas siguen funcionando.
export async function askAnalystRemote(payload) {
  let res;
  try {
    res = await request("/api/analyst/chat", { method: "POST", body: JSON.stringify(payload) });
  } catch {
    return { ok: false, status: 0, data: null };
  }
  if (res.status === 401) expireSession();
  applyCreditHeaders(res);
  if (res.status === 402) { setCredits(0); showCreditsBanner(); }
  return res;
}

/* ------------------------------------------------------------------ arranque */

function bindEvents() {
  const btn = $("authBtn");
  if (btn) {
    btn.addEventListener("click", () => {
      if (!tokenValue) { openAuthModal("login"); return; }
      const menu = $("authMenu");
      if (!menu) return;
      menu.hidden = !menu.hidden;
      if (!menu.hidden) {
        $("authMenuEmail").textContent = user?.email || "—";
        $("authMenuPlan").textContent = user ? `Plan ${user.plan} · ${fmtCreditsHeader(user.credits, user.plan)}` : "—";
      }
    });
  }
  $("authLogout")?.addEventListener("click", logout);
  $("authForm")?.addEventListener("submit", submitAuth);
  $("authSwitch")?.addEventListener("click", () => {
    resetTokenValue = "";
    setMode(mode === "login" ? "register" : "login");
    const p = $("authPassword");
    if (p) p.value = "";
  });
  $("authForgot")?.addEventListener("click", () => {
    if (mode === "reset") resetTokenValue = "";
    setMode("forgot");
    try { $("authEmail").focus(); } catch {}
  });
  $("authClose")?.addEventListener("click", closeAuthModal);
  $("authModal")?.addEventListener("pointerdown", (e) => {
    if (e.target === $("authModal")) closeAuthModal();
  });
  $("creditsBannerClose")?.addEventListener("click", hideCreditsBanner);
  // Botones de la portada (Entrar / Crear cuenta) y cualquier CTA con data-auth.
  document.querySelectorAll("[data-auth]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.preventDefault();
      openAuthModal(el.getAttribute("data-auth") === "register" ? "register" : "login");
    });
  });
  document.addEventListener("pointerdown", (e) => {
    const menu = $("authMenu");
    if (!menu || menu.hidden) return;
    const tgt = e.target;
    if (!(tgt instanceof Element) || !tgt.closest("#authWrap")) menu.hidden = true;
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || busy) return;
    const menu = $("authMenu");
    if (menu && !menu.hidden) { menu.hidden = true; return; }
    const m = $("authModal");
    if (m && !m.hidden) closeAuthModal();
  });
}

function takeResetTokenFromUrl() {
  try {
    const u = new URL(location.href);
    const t = u.searchParams.get("reset") || "";
    if (!t) return "";
    u.searchParams.delete("reset");
    const qs = u.searchParams.toString();
    history.replaceState(null, "", u.pathname + (qs ? `?${qs}` : "") + u.hash);
    return t;
  } catch {
    return "";
  }
}

// Devuelve true si hay sesión válida (token + perfil confirmado por /api/auth/me).
// La app usa este valor para decidir si abre el escritorio o deja la portada.
export async function initAuth() {
  if (initialized) return !!(tokenValue && user);
  initialized = true;
  setMode("login");
  renderAuthUI();
  bindEvents();
  // Enlace de recuperación (?reset=token): se abre el modal para fijar la nueva
  // contraseña; se limpia el token de la URL y cualquier sesión vieja.
  const urlReset = takeResetTokenFromUrl();
  if (urlReset) {
    clearSession();
    resetTokenValue = urlReset;
    renderAuthUI();
    openAuthModal("reset");
    return false;
  }
  let state = "anon";
  if (tokenValue) state = await loadProfile();
  // "network": el servidor no respondió; conservamos el token y abrimos la app,
  // que reintentará las llamadas (un 401 posterior cerrará la sesión).
  const ok = state === "ok" || (state === "network" && !!tokenValue);
  if (!ok && tokenValue) clearSession();
  if (!ok) {
    let notice = "";
    try {
      notice = sessionStorage.getItem("orodesk.authNotice") || "";
      sessionStorage.removeItem("orodesk.authNotice");
    } catch {}
    if (notice) openAuthModal("login", notice);
  }
  return ok;
}
