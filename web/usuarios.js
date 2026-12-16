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

function nodeState(node) {
  return node.estado ?? (node.area?.trim() === "Pendiente" ? "PENDING" : "ACTIVE");
}

function tableMessage(tbody, message, columns = 4) {
  const row = document.createElement("tr");
  const cell = document.createElement("td");
  cell.colSpan = columns;
  cell.textContent = message;
  row.appendChild(cell);
  tbody.replaceChildren(row);
}

document.addEventListener("DOMContentLoaded", () => {


  const modalBackdrop = document.getElementById("user-modal-backdrop");
  const modal = document.getElementById("user-modal");
  const modalTitle = document.getElementById("user-modal-title");
  const modalError = document.getElementById("user-modal-error");
  const passwordFields = modal.querySelector(".create-only-fields");

  const formNombre = document.getElementById("user-nombre");
  const formUsuario = document.getElementById("user-usuario");
  const formRol = document.getElementById("user-rol");
  const formPuesto = document.getElementById("user-puesto");
  const formEmail = document.getElementById("user-email");
  const formPassword = document.getElementById("user-password");
  const formPasswordConfirm = document.getElementById("user-password-confirm");

  const closeBtn = document.getElementById("user-modal-close-btn");
  const cancelBtn = document.getElementById("user-modal-cancel-btn");
  const saveBtn = document.getElementById("user-modal-save-btn");

  const createButton = document.getElementById("create-user-btn");

  const tableBody = document.getElementById("user-table-body"); 

  const tabLinks = modal.querySelectorAll(".tab-link");
  const tabPanes = modal.querySelectorAll(".tab-pane");
  const subscriptionContainer = document.querySelector(".subscription-list");

  const deleteModalBackdrop = document.getElementById("delete-modal-backdrop");
  const deleteModal = document.getElementById("delete-modal");
  const deleteModalError = document.getElementById("delete-modal-error");
  const deleteUserSpan = document.getElementById("delete-user-span");
  const deletePasswordInput = document.getElementById("admin-password");
  const deleteCloseBtn = document.getElementById("delete-modal-close-btn");
  const deleteCancelBtn = document.getElementById("delete-modal-cancel-btn");
  const deleteForm = document.getElementById("delete-form");

  const modalReqLength = document.getElementById("modal-req-length");
  const modalReqUpper = document.getElementById("modal-req-upper");
  const modalReqNumber = document.getElementById("modal-req-number");

  let currentUsername = null;
  const usersByUsername = new Map();
  let areasRequestId = 0;
  let areasReady = false;
  let userLoadId = 0;
  cargarUsuarios();

  tabLinks.forEach(link => {
    link.addEventListener("click", () => {
      const tabId = link.getAttribute("data-tab");
      tabLinks.forEach(item => item.classList.remove("active"));
      tabPanes.forEach(pane => pane.classList.remove("active"));
      link.classList.add("active");
      modal.querySelector(`#${tabId}`).classList.add("active");
    });
  });


  function showModal() {
    modalBackdrop.classList.remove("hidden");
    modal.classList.remove("hidden");
    modalError.classList.add("hidden"); 

    tabLinks[0].click();
    modal.querySelector(".modal-body").scrollTop = 0;
  }

  function hideModal() {
    formPassword.value = "";
    formPasswordConfirm.value = "";
    modalBackdrop.classList.add("hidden");
    modal.classList.add("hidden");
  }
  
  function showDeleteModal(username) {
    deleteUserSpan.textContent = username;
    deletePasswordInput.value = ""; 
    deleteModalError.classList.add("hidden");
    deleteModalBackdrop.classList.remove("hidden");
    deleteModal.classList.remove("hidden");
    deleteForm.setAttribute("data-delete-user", username);
  }

  function hideDeleteModal() {
    deletePasswordInput.value = "";
    deleteModalBackdrop.classList.add("hidden");
    deleteModal.classList.add("hidden");
  }

  closeBtn.addEventListener("click", hideModal);
  cancelBtn.addEventListener("click", hideModal);
  modalBackdrop.addEventListener("click", hideModal);
  
  deleteCloseBtn.addEventListener("click", hideDeleteModal);
  deleteCancelBtn.addEventListener("click", hideDeleteModal);
  deleteModalBackdrop.addEventListener("click", hideDeleteModal);


  if (createButton) {
      createButton.addEventListener("click", () => {
        modal.setAttribute("data-mode", "create");
        modalTitle.textContent = "Crear Nuevo Usuario";

        formNombre.value = "";
        formUsuario.value = "";
        formRol.value = "Tecnico"; 
        formPuesto.value = "";
        formEmail.value = "";
        formPassword.value = "";
        formPasswordConfirm.value = "";

        formUsuario.disabled = false;
        passwordFields.classList.remove("hidden");
        validatePasswordRealtime(""); // Resetear validadores visuales

        cargarAreasYRenderizarCheckboxes([]);
        
        showModal();
      });
  }


  if (tableBody) {
    tableBody.addEventListener("click", event => {
      const button = event.target.closest("button[data-username]");
      if (!button) return;
      if (button.classList.contains("edit-user-btn")) handleOpenEditModal(button.dataset.username);
      else if (button.classList.contains("action-delete") && button.dataset.username !== currentUsername) showDeleteModal(button.dataset.username);
    });
  }

  function handleOpenEditModal(username) {
    const user = usersByUsername.get(username);
    if (!user) return;
    modal.setAttribute("data-mode", "edit");
    modalTitle.textContent = `Editar Usuario: ${user.nombre_completo}`;
    formNombre.value = user.nombre_completo;
    formUsuario.value = user.username;
    formRol.value = user.rol;
    formPuesto.value = user.puesto || "";
    formEmail.value = user.email;
    formUsuario.disabled = true;
    passwordFields.classList.add("hidden");
    cargarAreasYRenderizarCheckboxes(user.suscripciones || []);
    showModal();
  }

  function showModalError(message) {
    modalError.textContent = message;
    modalError.classList.remove("hidden");
  }

  document.getElementById("user-details-form").addEventListener("submit", event => { event.preventDefault(); saveBtn.click(); });

  saveBtn.addEventListener("click", async () => {
    if (saveBtn.disabled) return;
    if (!areasReady) { showModalError("Espere a que se carguen las áreas antes de guardar."); return; }
    const mode = modal.getAttribute("data-mode");

    const checkboxes = subscriptionContainer.querySelectorAll('input[type="checkbox"]:checked');
    const suscripcionesSeleccionadas = Array.from(checkboxes).map(cb => cb.value);

    if (mode === "create") {
       await handleCreateUser(suscripcionesSeleccionadas);
    } else {
       await handleEditUser(suscripcionesSeleccionadas);
    }
  });

  function validateUserFields() {
    if (!formUsuario.value.trim() || !formNombre.value.trim()) {
      showModalError("Ingrese usuario y nombre completo.");
      return false;
    }
    if (!formEmail.value.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(formEmail.value.trim())) {
      showModalError("Ingrese un email válido.");
      return false;
    }
    if (!["Admin", "Supervisor", "Tecnico", "Visitante"].includes(formRol.value)) {
      showModalError("Seleccione un rol válido.");
      return false;
    }
    return true;
  }

  async function saveUser(subs, create) {
    modalError.classList.add("hidden");
    if (!validateUserFields()) return;
    if (create) {
      if (!validatePasswordRealtime(formPassword.value)) {
        showModalError("La contraseña no cumple todos los requisitos.");
        return;
      }
      if (formPassword.value !== formPasswordConfirm.value) {
        showModalError("Las contraseñas no coinciden.");
        return;
      }
    }
    if (saveBtn.disabled) return;
    const username = formUsuario.value.trim();
    const payload = { nombre_completo: formNombre.value.trim(), email: formEmail.value.trim(),
      rol: formRol.value, puesto: formPuesto.value.trim(), suscripciones: subs };
    if (create) Object.assign(payload, { username, password: formPassword.value });
    saveBtn.disabled = true;
    const originalText = saveBtn.textContent;
    saveBtn.textContent = "Guardando...";
    try {
      const response = await fetchWithToken(create ? '/api/usuarios/crear' : `/api/usuarios/editar/${encodeURIComponent(username)}`, {
        method: create ? "POST" : "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
      });
      checkResponse(response, await readResponse(response));
      formPassword.value = "";
      formPasswordConfirm.value = "";
      hideModal();
      await cargarUsuarios();
    } catch (error) {
      showModalError(error.userMessage || "No se pudo guardar el usuario. Intente nuevamente.");
    } finally {
      saveBtn.disabled = false;
      saveBtn.textContent = originalText;
    }
  }

  async function handleCreateUser(subs) { return saveUser(subs, true); }
  async function handleEditUser(subs) { return saveUser(subs, false); }

  deleteForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = document.getElementById("delete-modal-confirm-btn");
    if (button.disabled) return;
    deleteModalError.classList.add("hidden");
    
    const usernameToDelete = deleteForm.getAttribute("data-delete-user");
    const adminPassword = deletePasswordInput.value;

    if (usernameToDelete === currentUsername) return;
    if (!adminPassword) {
      deleteModalError.textContent = "Ingrese su contraseña.";
      deleteModalError.classList.remove("hidden");
      return;
    }

    const originalText = button.textContent;
    button.disabled = true;
    button.textContent = "Borrando...";
    try {
      const response = await fetchWithToken(`/api/usuarios/borrar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          username_to_delete: usernameToDelete,
          admin_password: adminPassword
        })
      });

      checkResponse(response, await readResponse(response));
      deletePasswordInput.value = "";
      hideDeleteModal();
      await cargarUsuarios();
    } catch (error) {
      deleteModalError.textContent = error.userMessage || "No se pudo borrar el usuario.";
      deleteModalError.classList.remove("hidden");
    } finally {
      button.disabled = false;
      button.textContent = originalText;
    }
  });


  async function cargarUsuarios() {
    const requestId = ++userLoadId;
    try {
      const [usersResponse, meResponse] = await Promise.all([
        fetchWithToken('/api/usuarios/all'), fetchWithToken('/api/usuarios/me')
      ]);
      checkResponse(usersResponse);
      checkResponse(meResponse);
      const [users, me] = await Promise.all([usersResponse.json(), meResponse.json()]);
      if (!Array.isArray(users) || typeof me?.username !== "string") throw new Error("Respuesta inválida");
      if (requestId !== userLoadId) return;
      currentUsername = me.username;
      usersByUsername.clear();
      users.forEach(user => usersByUsername.set(user.username, user));
      renderizarTabla(users);
    } catch (error) {
      if (requestId === userLoadId) tableMessage(tableBody, error.userMessage || "No se pudieron cargar los usuarios.", 6);
    }
  }

  function renderizarTabla(users) {
    tableBody.replaceChildren();
    if (!users.length) return tableMessage(tableBody, "No hay usuarios registrados.", 6);
    users.forEach(user => {
      const row = document.createElement("tr");
      row.className = "user-row";
      [user.nombre_completo, user.username, user.rol, user.puesto || "", user.email].forEach((value, index) => {
        const cell = document.createElement("td");
        if (index === 2) {
          const badge = document.createElement("span");
          badge.className = `status-badge ${user.rol === "Admin" ? "status-admin" : "status-tecnico"}`;
          badge.textContent = value;
          cell.appendChild(badge);
        } else cell.textContent = value;
        row.appendChild(cell);
      });
      const actionsCell = document.createElement("td");
      const actions = document.createElement("div");
      actions.className = "table-actions";
      [["Editar", "edit-user-btn"], ...(user.username === currentUsername ? [] : [["Borrar", "action-delete"]])].forEach(([label, className]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `btn btn-sm ${className === "edit-user-btn" ? "btn-secondary" : "btn-danger"} ${className}`;
        button.dataset.username = user.username;
        button.textContent = label;
        actions.appendChild(button);
      });
      actionsCell.appendChild(actions);
      row.appendChild(actionsCell);
      tableBody.appendChild(row);
    });
  }

  async function cargarAreasYRenderizarCheckboxes(activeSubscriptions = []) {
    const requestId = ++areasRequestId;
    areasReady = false;
    subscriptionContainer.textContent = "Cargando áreas...";
    try {
      const response = await fetchWithToken('/api/nodos/all');
      checkResponse(response);
      const nodes = await response.json();
      const areas = [...new Set(nodes.filter(node => nodeState(node) === "ACTIVE").map(node => node.area).filter(Boolean))].sort((a, b) => a.localeCompare(b));
      if (requestId !== areasRequestId) return;
      subscriptionContainer.replaceChildren();
      if (!areas.length) subscriptionContainer.textContent = "No hay áreas configuradas.";
      areas.forEach((area, index) => {
        const group = document.createElement("div");
        group.className = "input-group-checkbox";
        const input = document.createElement("input");
        input.type = "checkbox";
        input.id = `sub-area-${index}`;
        input.value = area;
        input.checked = activeSubscriptions.includes(area);
        const label = document.createElement("label");
        label.htmlFor = input.id;
        label.textContent = area;
        group.append(input, label);
        subscriptionContainer.appendChild(group);
      });
      areasReady = true;
    } catch (error) {
      if (requestId === areasRequestId) subscriptionContainer.textContent = error.userMessage || "No se pudieron cargar las áreas.";
    }
  }

  formPassword.addEventListener("input", () => {
    validatePasswordRealtime(formPassword.value);
  });

  function validatePasswordRealtime(password) {
    let valid = true;
    if (password.length >= 8) modalReqLength.classList.add("valid");
    else { modalReqLength.classList.remove("valid"); valid = false; }
    
    if (/[A-Z]/.test(password)) modalReqUpper.classList.add("valid");
    else { modalReqUpper.classList.remove("valid"); valid = false; }
    
    if (/[0-9]/.test(password)) modalReqNumber.classList.add("valid");
    else { modalReqNumber.classList.remove("valid"); valid = false; }
    return valid;
  }


});
