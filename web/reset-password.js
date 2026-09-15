document.addEventListener("DOMContentLoaded", () => {
    
    const resetForm = document.getElementById("reset-form");
    const errorMsg = document.getElementById("error-message");
    const button = resetForm.querySelector("button[type=submit]");
    const passwordInput = document.getElementById("password");
    const reqLength = document.getElementById("req-length");
    const reqUpper = document.getElementById("req-upper");
    const reqNumber = document.getElementById("req-number");
    
    const token = localStorage.getItem("hiSens_token");
    if (!token) {
        window.location.href = 'login.html';
        return;
    }
    passwordInput.addEventListener("input", () => {
        validatePasswordRealtime(passwordInput.value);
    });

    resetForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (button.disabled) return;
        errorMsg.classList.add("hidden");

        const pass1 = passwordInput.value;
        const pass2 = document.getElementById("password_confirm").value;
        if (pass1 !== pass2) {
            errorMsg.textContent = "Error: Las contraseñas no coinciden.";
            errorMsg.classList.remove("hidden");
            return;
        }
        if (!validatePasswordRealtime(pass1)) {
            errorMsg.textContent = "Error: La contraseña no cumple todos los requisitos.";
            errorMsg.classList.remove("hidden");
            return;
        }

        const originalText = button.textContent;
        button.disabled = true;
        button.textContent = "Guardando...";
        let response;
        try {
            response = await fetch('/api/usuarios/cambiar-password-propio', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
                body: JSON.stringify({ new_password: pass1 })
            });
            if (response.status === 401) {
                localStorage.removeItem("hiSens_token");
                localStorage.removeItem("hiSens_rol");
                window.location.href = 'login.html';
                return;
            }
            const data = (response.headers.get('Content-Type') || '').includes('application/json')
                ? await response.json().catch(() => null) : await response.text();
            if (!response.ok) {
                errorMsg.textContent = response.status === 400
                    ? (typeof data?.detail === 'string' && data.detail || "La contraseña no es válida.")
                    : response.status >= 500 ? "Error del servidor. Intente nuevamente."
                    : "No se pudo actualizar la contraseña.";
                errorMsg.classList.remove("hidden");
                return;
            }
            window.location.href = 'index.html';
        } catch (error) {
            errorMsg.textContent = response ? "Error del servidor. Intente nuevamente."
                : "No se pudo conectar con el servidor.";
            errorMsg.classList.remove("hidden");
        } finally {
            button.disabled = false;
            button.textContent = originalText;
        }
    });
    
    function validatePasswordRealtime(password) {
        let allValid = true;
        if (password.length >= 8) {
            reqLength.classList.add("valid");
        } else {
            reqLength.classList.remove("valid");
            allValid = false;
        }
        if (/[A-Z]/.test(password)) {
            reqUpper.classList.add("valid");
        } else {
            reqUpper.classList.remove("valid");
            allValid = false;
        }
        if (/[0-9]/.test(password)) {
            reqNumber.classList.add("valid");
        } else {
            reqNumber.classList.remove("valid");
            allValid = false;
        }
        
        return allValid;
    }
});