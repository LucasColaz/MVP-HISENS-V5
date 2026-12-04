document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("login-form");
    const errorMsg = document.getElementById("error-message");
    const button = document.getElementById("login-button");
    if (!form || !button || !errorMsg) return;
    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (button.disabled) return;
        errorMsg.classList.add("hidden");
        const userVal = document.getElementById("usuario").value;
        const formData = new URLSearchParams({
            username: userVal.trim(),
            password: document.getElementById("password").value
        });
        const originalText = button.textContent;
        button.disabled = true;
        button.textContent = "Ingresando...";
        let response;
        try {
            response = await fetch('/api/token', {
                method: 'POST', body: formData,
                headers: { 'Content-Type': 'application/x-www-form-urlencoded' }
            });
            const data = (response.headers.get('Content-Type') || '').includes('application/json')
                ? await response.json().catch(() => null) : await response.text();
            if (!response.ok) {
                errorMsg.textContent = [400, 401].includes(response.status)
                    ? (typeof data?.detail === 'string' && data.detail || "Credenciales inválidas")
                    : response.status >= 500 ? "Error del servidor. Intente nuevamente."
                    : "No se pudo iniciar sesión. Intente nuevamente.";
                errorMsg.classList.remove("hidden");
                return;
            }
            if (typeof data?.access_token !== 'string' || !data.access_token || typeof data.rol !== 'string' || !data.rol) {
                throw new Error("Respuesta de autenticación inválida");
            }
            localStorage.setItem("hiSens_token", data.access_token);
            localStorage.setItem("hiSens_rol", data.rol);
            window.location.href = data.must_reset === true ? '/web/reset-password.html' : '/panel';
        } catch (error) {
            errorMsg.textContent = response ? "Error del servidor. Intente nuevamente."
                : "No se pudo conectar con el servidor.";
            errorMsg.classList.remove("hidden");
        } finally {
            button.disabled = false;
            button.textContent = originalText;
        }
    });
});
