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
  window.location.href = 'login.html';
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
  const path = window.location.pathname;
  if (!rol) return false;

  // Nodos: Solo Admin
  if (path.endsWith('nodos.html') && rol !== 'Admin') {
    return false;
  }

  // Config, Registros, Usuarios: Solo Admin
  if ( (path.endsWith('config.html') || 
         path.endsWith('registros.html') || 
         path.endsWith('usuarios.html')) 
       && rol !== 'Admin') {
    return false;
  }

  // Alarmas: Tecnico, Supervisor, Admin
  if (path.endsWith('alarmas.html') && !['Admin', 'Supervisor', 'Tecnico'].includes(rol)) {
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
    if (link.textContent.includes("Cerrar Sesión")) {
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
    if (link.textContent.trim() === "Configurar Usuario") {
       link.href = "perfil.html";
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
        window.location.href = 'index.html';
        return false;
      }
      setupGlobalLogout();
      setupProfileLink();
      applyRolePermissions();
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

document.addEventListener("DOMContentLoaded", bootstrapAuth);
