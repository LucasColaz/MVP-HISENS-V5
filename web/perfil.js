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

  const inputNombre = document.getElementById("profile-nombre");
  const inputUser = document.getElementById("profile-username");
  const inputEmail = document.getElementById("profile-email");
  const inputRolPuesto = document.getElementById("profile-rol-puesto");
  const divSubs = document.getElementById("profile-subs");
  
  const formPass = document.getElementById("change-pass-form");
  const inputPass = document.getElementById("new-pass");
  const inputConfirm = document.getElementById("confirm-pass");
  const errorMsg = document.getElementById("pass-error");
  
  const reqLength = document.getElementById("req-length");
  const reqUpper = document.getElementById("req-upper");
  const reqNumber = document.getElementById("req-number");

  cargarPerfil();

  async function cargarPerfil() {
    try {
      const response = await fetchWithToken(`/api/usuarios/me`);
      checkResponse(response);
      const user = await response.json();
      
      inputNombre.value = user.nombre_completo;
      inputUser.value = user.username;
      inputEmail.value = user.email;
      inputRolPuesto.value = `${user.rol} - ${user.puesto || 'Sin puesto'}`;
      
      if (user.suscripciones && user.suscripciones.length > 0) {
          divSubs.textContent = user.suscripciones.join(", ");
      } else {
          divSubs.textContent = "Sin suscripciones activas.";
      }

    } catch (e) {
      showError(e.userMessage || "No se pudo cargar la información del usuario.");
    }
  }

  function validatePasswordRealtime(password) {
    const checks = [password.length >= 8, /[A-Z]/.test(password), /[0-9]/.test(password)];
    [reqLength, reqUpper, reqNumber].forEach((el, i) => el.classList.toggle("valid", checks[i]));
    return checks.every(Boolean);
  }
  inputPass.addEventListener("input", () => validatePasswordRealtime(inputPass.value));

  formPass.addEventListener("submit", async (e) => {
      e.preventDefault();
      const button = formPass.querySelector("button[type=submit]");
      if (button.disabled) return;
      errorMsg.classList.add("hidden");
      
      const p1 = inputPass.value;
      const p2 = inputConfirm.value;
      
      if (p1 !== p2) {
          showError("Las contraseñas no coinciden.");
          return;
      }

      if (!validatePasswordRealtime(p1)) {
          showError("La contraseña no cumple los requisitos.");
          return;
      }
      
      const originalText = button.textContent;
      button.disabled = true;
      button.textContent = "Guardando...";
      try {
          const response = await fetchWithToken(`/api/usuarios/cambiar-password-propio`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ new_password: p1 })
          });
          
          checkResponse(response, await readResponse(response));
          
          showError("Contraseña actualizada correctamente.");
          formPass.reset();

          validatePasswordRealtime("");
          
      } catch (e) {
          showError(e.userMessage || "No se pudo cambiar la contraseña. Intente nuevamente.");
      } finally {
          button.disabled = false;
          button.textContent = originalText;
      }
  });

  function showError(msg) {
      errorMsg.textContent = msg;
      errorMsg.classList.remove("hidden");
  }
});