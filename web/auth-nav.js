let validatedRole = null;
let authBootstrapPromise = null;
let timeoutTimer = null;
let timeoutMilliseconds = 0;
let activityListenersReady = false;

window.getGlobalToken = function() {
  return localStorage.getItem("hiSens_token");
};

window.getGlobalRole = function() {
  return localStorage.getItem("hiSens_rol");
};

window.globalLogout = function() {
  clearTimeout(timeoutTimer);
  timeoutTimer = null;
  timeoutMilliseconds = 0;
  validatedRole = null;
  localStorage.removeItem("hiSens_token");
  localStorage.removeItem("hiSens_rol");
  window.location.href = '/';
};

window.fetchWithToken = async function(url, options = {}) {
  const target = new URL(url, window.location.href);
  if (target.origin !== window.location.origin) throw new Error("La API debe ser del mismo origen");
  if (!validatedRole && !await bootstrapAuth()) throw new Error("No autorizado");
  const token = window.getGlobalToken();
  if (!token) {
    window.globalLogout();
    throw new Error("No autorizado");
  }
  const headers = new Headers(options.headers || {});
  headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(url, { ...options, headers, mode: "same-origin", credentials: "same-origin" });
  if (response.status === 401) window.globalLogout();
  return response;
};

// Los permisos de navegación solo controlan la UI; el backend autoriza cada operación.
function checkPagePermission() {
  const rol = validatedRole;
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  if (!rol) return false;

  // Nodos: Solo Admin
  if (path === '/nodos' && rol !== 'Admin') {
    return false;
  }

  // Config, Registros, Usuarios: Solo Admin
  if (['/config', '/registros', '/usuarios'].includes(path) && rol !== 'Admin') {
    return false;
  }

  // Alarmas: Tecnico, Supervisor, Admin
  if (path === '/alarmas' && !['Admin', 'Supervisor', 'Tecnico'].includes(rol)) {
    return false;
  }
  
  return true;
}

function applyRolePermissions() {
  const rol = validatedRole;
  if (!rol) return; 
  
  document.querySelectorAll('.user-role-display').forEach(el => el.textContent = rol);

  const navLinks = document.querySelectorAll('.nav-main a');
  navLinks.forEach(link => {
    link.hidden = false;
    const rolRequerido = link.getAttribute('data-role');
    
    link.style.display = '';
    if (rolRequerido) { 
      if (rolRequerido === 'Admin' && rol !== 'Admin') {
         link.style.display = 'none';
      }
      else if (rolRequerido === 'Supervisor' && !['Admin', 'Supervisor'].includes(rol)) {
         link.style.display = 'none';
      }
      else if (rolRequerido === 'Tecnico' && !['Admin', 'Supervisor', 'Tecnico'].includes(rol)) {
         link.style.display = 'none';
      }
    }
  });
}

function setupGlobalLogout() {
  const logoutLinks = document.querySelectorAll('.header-user a');
  logoutLinks.forEach(link => {
    if (link.dataset.action === 'logout' || link.textContent.includes("Cerrar Sesión")) {
      link.onclick = (e) => {
        e.preventDefault();
        window.globalLogout();
      };
    }
  });
}

function globalCheckAuth() {
  return bootstrapAuth();
}

function setupProfileLink() {
  const profileLinks = document.querySelectorAll('.header-user a');
  profileLinks.forEach(link => {
    if (link.dataset.action === 'profile' || link.textContent.trim() === "Configurar Usuario") {
       link.href = "/perfil";
    }
  });
}

function resetSessionTimer() {
  clearTimeout(timeoutTimer);
  timeoutTimer = null;
  if (timeoutMilliseconds > 0 && window.getGlobalToken()) {
    timeoutTimer = setTimeout(window.globalLogout, timeoutMilliseconds);
  }
}

async function initSessionTimeout() {
  clearTimeout(timeoutTimer);
  timeoutTimer = null;
  timeoutMilliseconds = 0;
  const rol = validatedRole;
  if (!rol || ['Visitante', 'Supervisor'].includes(rol)) return;
  let timeoutMinutes = 30;
  if (rol === 'Admin') {
    try {
      const response = await window.fetchWithToken('/api/configuracion');
      if (response.status === 401) return;
      if (response.ok) {
        const config = await response.json();
        const configured = Number(config.sesion_inactividad);
        if (Number.isFinite(configured) && configured > 0) timeoutMinutes = configured;
      } else {
        console.warn(`No se pudo cargar el tiempo de inactividad: HTTP ${response.status}`);
      }
    } catch (error) {
      console.warn("No se pudo cargar el tiempo de inactividad; se usarán 30 minutos.", error);
    }
  }
  if (!validatedRole || !window.getGlobalToken()) return;
  timeoutMilliseconds = timeoutMinutes * 60 * 1000;
  if (!activityListenersReady) {
    ['mousemove', 'keydown', 'click', 'scroll', 'touchstart'].forEach(event => {
      document.addEventListener(event, resetSessionTimer, { passive: true });
    });
    activityListenersReady = true;
  }
  resetSessionTimer();
}

async function bootstrapAuth() {
  if (authBootstrapPromise) return authBootstrapPromise;
  const token = window.getGlobalToken();
  if (!token) {
    window.globalLogout();
    return false;
  }
  authBootstrapPromise = (async () => {
    try {
      const response = await fetch('/api/usuarios/me', {
        headers: new Headers({ Authorization: `Bearer ${token}` }),
        mode: "same-origin", credentials: "same-origin"
      });
      if (response.status === 401) {
        window.globalLogout();
        return false;
      }
      if (!response.ok) throw new Error(`Validación de sesión: HTTP ${response.status}`);
      const user = await response.json();
      if (typeof user.rol !== 'string' || !user.rol) throw new Error("Rol de usuario inválido");
      if (window.getGlobalToken() !== token) return false;
      validatedRole = user.rol;
      localStorage.setItem("hiSens_rol", validatedRole);
      if (!checkPagePermission()) {
        window.location.href = '/panel';
        return false;
      }
      setupGlobalLogout();
      setupProfileLink();
      applyRolePermissions();
      document.querySelectorAll('.topbar-username').forEach(el => {
        el.textContent = user.nombre_completo || user.username || 'Mi cuenta';
      });
      await initSessionTimeout();
      return window.getGlobalToken() === token && validatedRole !== null;
    } catch (error) {
      validatedRole = null;
      console.error("No se pudo validar la sesión:", error);
      return false;
    }
  })();
  try {
    return await authBootstrapPromise;
  } finally {
    authBootstrapPromise = null;
  }
}

function setupTopbar() {
  const toggle = document.getElementById('nav-toggle');
  const nav = document.getElementById('primary-navigation');
  const userMenu = document.querySelector('.header-user');
  if (!toggle || !nav || !userMenu) return;
  const closeNavigation = () => {
    nav.classList.remove('is-open');
    toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-label', 'Abrir navegación');
  };
  toggle.addEventListener('click', () => {
    const open = toggle.getAttribute('aria-expanded') !== 'true';
    nav.classList.toggle('is-open', open);
    toggle.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-label', open ? 'Cerrar navegación' : 'Abrir navegación');
    userMenu.open = false;
  });
  userMenu.addEventListener('toggle', () => { if (userMenu.open) closeNavigation(); });
  document.addEventListener('click', event => {
    if (!userMenu.contains(event.target)) userMenu.open = false;
    if (!nav.contains(event.target) && !toggle.contains(event.target)) closeNavigation();
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    if (userMenu.open) {
      userMenu.open = false;
      userMenu.querySelector('summary').focus();
    }
    if (toggle.getAttribute('aria-expanded') === 'true') {
      closeNavigation();
      toggle.focus();
    }
  });
  window.matchMedia('(min-width: 768px)').addEventListener('change', closeNavigation);
}

// Estado real del servidor; no confundir conexión HTTP con sensores conectados.
async function refreshTopbarStatus() {
  if (!validatedRole || !window.getGlobalToken()) return;
  const dot = document.getElementById('nav-connection');
  const badge = document.getElementById('nav-alarm-count');
  if (!dot || !badge) return;
  try {
    const response = await window.fetchWithToken('/api/sensores/estado-actual', {
      signal: AbortSignal.timeout(10000),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const states = await response.json();
    if (!Array.isArray(states)) throw new Error('Estado inválido');
    dot.dataset.state = 'online';
    dot.title = 'Conectado al servidor · actualización cada 15 s';
    const count = states.filter(sensor => ['ALTA', 'BAJA'].includes(sensor.alarm_state)).length;
    badge.textContent = String(count);
    badge.hidden = count === 0;
    badge.setAttribute('aria-label', `${count} alarmas activas`);
  } catch {
    dot.dataset.state = 'offline';
    dot.title = 'Sin conexión al servidor · estado de alarmas no disponible';
    badge.hidden = true;
  }
  dot.setAttribute('aria-label', dot.title);
}

document.addEventListener('DOMContentLoaded', async () => {
  setupTopbar();
  if (!await bootstrapAuth()) return;
  const poll = async () => {
    if (!document.hidden) await refreshTopbarStatus();
    if (validatedRole && window.getGlobalToken()) setTimeout(poll, 15000);
  };
  poll();
});
