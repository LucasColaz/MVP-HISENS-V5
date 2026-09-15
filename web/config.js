const fetchWithToken = window.fetchWithToken;

async function readResponse(response) {
  return (response.headers.get("Content-Type") || "").includes("application/json")
    ? response.json().catch(() => null) : response.text();
}

function checkResponse(response, data) {
  if (response.ok) return;
  let message = "No se pudo completar la solicitud.";
  if (response.status === 401) message = "Sesión expirada. Inicie sesión nuevamente.";
  else if (response.status === 403) message = "No tiene permisos para realizar esta operación.";
  else if (response.status >= 500) message = "Error del servidor. Intente nuevamente.";
  else if ([400, 409, 422].includes(response.status)) message = typeof data?.detail === "string" ? data.detail : "Revise los datos ingresados.";
  else if (response.status === 404) message = "No se encontró el recurso solicitado.";
  throw Object.assign(new Error(message), { userMessage: message });
}

document.addEventListener("DOMContentLoaded", () => {

  const confTimeout = document.getElementById("conf-timeout");
  const confSilencio = document.getElementById("conf-silencio");
  const confSonido = document.getElementById("conf-sonido");
  
  const confSesion = document.getElementById("conf-sesion");
  const confRetConexiones = document.getElementById("conf-ret-conexiones");
  const confRetAuditoria = document.getElementById("conf-ret-auditoria");
  const confRetAccesos = document.getElementById("conf-ret-accesos");
  
  const smtpHost = document.getElementById("smtp-host");
  const smtpPort = document.getElementById("smtp-port");
  const smtpUser = document.getElementById("smtp-user");
  const smtpPass = document.getElementById("smtp-pass");
  const smtpFrom = document.getElementById("smtp-from");
  const smtpTls = document.getElementById("smtp-tls");
  
  const mainForm = document.getElementById("config-form-smtp"); // Usamos el form del final como trigger

  cargarConfiguracion();
  let smtpPasswordMasked = false;

  async function cargarConfiguracion() {
    try {
      const response = await fetchWithToken(`/api/configuracion`);
      checkResponse(response);
      
      const config = await response.json();

      if (confTimeout) confTimeout.value = config.timeout_desconexion;
      if (confSilencio) confSilencio.value = config.silencio_alarmas;
      if (confSonido) confSonido.checked = (config.sonido_alarma === true || config.sonido_alarma === "true");
      
      if (confSesion) confSesion.value = config.sesion_inactividad;
      if (confRetConexiones) confRetConexiones.value = config.retencion_conexiones;
      if (confRetAuditoria) confRetAuditoria.value = config.retencion_auditoria;
      if (confRetAccesos) confRetAccesos.value = config.retencion_accesos;
      
      if (smtpHost) smtpHost.value = config.smtp_host || "";
      if (smtpPort) smtpPort.value = config.smtp_port ?? 587;
      if (smtpUser) smtpUser.value = config.smtp_user || "";
      smtpPasswordMasked = typeof config.smtp_pass === "string" && /^[*•]+$/.test(config.smtp_pass);
      // El PUT actual reemplaza smtp_pass; todavía no preserva el secreto si se omite o envía vacío.
      if (smtpPass) smtpPass.value = smtpPasswordMasked ? "" : config.smtp_pass || "";
      if (smtpFrom) smtpFrom.value = config.smtp_from || "";
      if (smtpTls) smtpTls.checked = (config.smtp_tls === true || config.smtp_tls === "true");

    } catch (error) {
      showConfigMessage(error.userMessage || "No se pudo cargar la configuración.");

    }
  }

  if (mainForm) {
    mainForm.addEventListener("submit", async (e) => {
      e.preventDefault();

      const btn = document.getElementById("btn-guardar-todo");
      if (btn.disabled) return;
      const originalText = btn.textContent;
      let response;
      try {
        const newConfig = {
          timeout_desconexion: numericValue(confTimeout, "Timeout", 1),
          silencio_alarmas: numericValue(confSilencio, "Silencio", 0),
          sonido_alarma: confSonido.checked,
          sesion_inactividad: numericValue(confSesion, "Sesión", 0),
          retencion_conexiones: numericValue(confRetConexiones, "Retención de conexiones", 1),
          retencion_auditoria: numericValue(confRetAuditoria, "Retención de auditoría", 1),
          retencion_accesos: numericValue(confRetAccesos, "Retención de accesos", 1),
          smtp_host: smtpHost.value.trim(), smtp_port: numericValue(smtpPort, "Puerto SMTP", 1, 65535),
          smtp_user: smtpUser.value.trim(), smtp_pass: smtpPass.value,
          smtp_from: smtpFrom.value.trim(), smtp_tls: smtpTls.checked
        };
        if (smtpPasswordMasked && !smtpPass.value) {
          showConfigMessage("Ingrese la contraseña SMTP: el servidor no conserva el secreto al enviar el campo vacío.");
          return;
        }
        btn.disabled = true;
        btn.textContent = "Guardando...";
        response = await fetchWithToken('/api/configuracion', {
          method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(newConfig)
        });
        checkResponse(response, await readResponse(response));
        showConfigMessage("Configuración guardada correctamente.");
        await cargarConfiguracion();
      } catch (error) {
        showConfigMessage(error.userMessage || (response ? "Respuesta del servidor inválida." : "No se pudo guardar la configuración."));
      } finally {
        btn.textContent = originalText;
        btn.disabled = false;
      }
    });
  }
});
function numericValue(input, label, minimum, maximum = Number.MAX_SAFE_INTEGER) {
  const value = Number(input.value);
  if (input.value.trim() === "" || !Number.isFinite(value) || !Number.isInteger(value) || value < minimum || value > maximum) {
    const message = `${label}: ingrese un entero entre ${minimum} y ${maximum}.`;
    throw Object.assign(new Error(message), { userMessage: message });
  }
  return value;
}

function showConfigMessage(message) {
  const el = document.getElementById("config-message");
  el.textContent = message;
  el.classList.remove("hidden");
}
