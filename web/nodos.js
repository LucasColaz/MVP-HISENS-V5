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

let allNodosData = [];
let nodeMutationBusy = false;
let nodesRequestId = 0;

function el(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function showNodeError(message) {
  const target = document.querySelector(".modal:not(.hidden) .node-error") || document.getElementById("node-message");
  target.textContent = message;
  target.classList.remove("hidden");
}

function hideAllModals() {
  document.querySelectorAll(".modal, .modal-backdrop").forEach(element => element.classList.add("hidden"));
  document.getElementById("device-api-key").value = "";
  document.getElementById("device-key-message").textContent = "";
}

function showModal(id, backdrop) {
  document.querySelectorAll(".node-error").forEach(element => element.classList.add("hidden"));
  document.getElementById(id).classList.remove("hidden");
  document.getElementById(backdrop).classList.remove("hidden");
}

async function runNodeAction(buttonId, action) {
  if (nodeMutationBusy) return;
  const button = document.getElementById(buttonId);
  const originalText = button.textContent;
  nodeMutationBusy = true;
  button.disabled = true;
  button.textContent = "Guardando...";
  try {
    await action();
  } catch (error) {
    showNodeError(error.userMessage || "No se pudo completar la operación. Intente nuevamente.");
  } finally {
    nodeMutationBusy = false;
    button.disabled = false;
    button.textContent = originalText;
  }
}

async function nodeRequest(url, method, data) {
  const response = await fetchWithToken(url, {
    method, headers: { "Content-Type": "application/json" },
    ...(data === undefined ? {} : { body: JSON.stringify(data) })
  });
  const body = await readResponse(response);
  checkResponse(response, body);
  return body;
}

async function cargarNodos() {
  const requestId = ++nodesRequestId;
  const container = document.getElementById("nodos-container");
  try {
    const response = await fetchWithToken('/api/nodos/all');
    checkResponse(response);
    const nodes = await response.json();
    if (!Array.isArray(nodes)) throw new Error("Respuesta inválida");
    if (requestId !== nodesRequestId) return;
    allNodosData = nodes;
    const pending = nodes.filter(node => nodeState(node) === "PENDING");
    const active = nodes.filter(node => nodeState(node) === "ACTIVE");
    document.getElementById("incoming-count").textContent = pending.length;
    document.getElementById("incoming-nodes-btn").classList.toggle("hidden", !pending.length);
    container.replaceChildren();
    if (!active.length) container.appendChild(el("p", "No hay nodos activos configurados."));
    active.forEach(crearTarjetaNodo);
    const select = document.getElementById("area-select");
    const selected = select.value;
    const areas = [...new Set(active.map(node => node.area).filter(Boolean))].sort((a, b) => a.localeCompare(b));
    select.replaceChildren(new Option("Todas las Áreas", ""));
    const list = document.getElementById("areas-list");
    list.replaceChildren();
    areas.forEach(area => {
      select.appendChild(new Option(area, area));
      list.appendChild(new Option(area, area));
    });
    if (areas.includes(selected)) select.value = selected;
    onAreaChange();
  } catch (error) {
    if (requestId === nodesRequestId) showNodeError(error.userMessage || "No se pudieron cargar los nodos.");
  }
}

function diagnosticText(node) {
  const parts = [];
  if (node.firmware_version != null) parts.push(`Firmware: ${node.firmware_version}`);
  if (node.rssi != null) parts.push(`RSSI: ${node.rssi} dBm`);
  if (node.last_seen) {
    const date = new Date(node.last_seen);
    if (Number.isFinite(date.getTime())) parts.push(`Última conexión: ${date.toLocaleString()}`);
  }
  return parts.join(" | ");
}

function crearTarjetaNodo(node) {
  const card = el("div", null, "node-card");
  card.dataset.nodeId = node.id;
  card.dataset.area = node.area || "";
  const title = el("h2");
  title.appendChild(el("span", node.id));
  const edit = el("button", "Editar", "btn btn-sm btn-secondary edit-node-btn");
  edit.type = "button";
  edit.addEventListener("click", () => abrirModalEditarNodo(node.id, node.area, node.direccion, node.piso));
  title.appendChild(edit);
  const status = el("div", null, "node-status");
  const location = [node.area, node.direccion, node.piso].filter(Boolean).join(" - ");
  status.append(el("span", location || "Sin ubicación"), el("span", nodeState(node), "status-badge status-ok"),
    el("span", `${node.bateria ?? "--"}%`, `node-battery ${node.bateria > 20 ? "batt-ok" : "batt-low"}`));
  card.append(title, status);
  const diagnostics = diagnosticText(node);
  if (diagnostics) card.appendChild(el("p", diagnostics));
  const tableContainer = el("div", null, "sensor-table-container");
  const table = el("table", null, "styled-table");
  const head = el("thead"), headings = el("tr"), body = el("tbody");
  ["ID", "Nombre", "Tipo", "Unidad", "Conf"].forEach(text => headings.appendChild(el("th", text)));
  head.appendChild(headings);
  (node.sensores || []).forEach(sensor => {
    const row = el("tr", null, "sensor-row");
    [sensor.id, `${sensor.nombre_tarjeta || ""}${sensor.visible ? "" : " (Deshabilitado)"}`, sensor.tipo, sensor.unidad || "-"].forEach(text => row.appendChild(el("td", text)));
    const cell = el("td"), button = el("button", "Configurar", "btn btn-sm btn-secondary edit-sensor-btn");
    button.type = "button";
    button.addEventListener("click", () => abrirModalConfig(sensor));
    cell.appendChild(button);
    row.appendChild(cell);
    body.appendChild(row);
  });
  table.append(head, body);
  tableContainer.appendChild(table);
  card.appendChild(tableContainer);
  document.getElementById("nodos-container").appendChild(card);
}

function abrirModalEditarNodo(id, area, direccion, piso) {
  const node = allNodosData.find(item => item.id === id);
  if (!node) return;
  const pending = nodeState(node) === "PENDING";
  document.getElementById("edit-node-action-label").textContent = pending ? "Activar Nodo:" : "Editar Nodo:";
  document.getElementById("edit-node-id-display").textContent = id;
  document.getElementById("edit-node-id-hidden").value = id;
  document.getElementById("edit-node-area").value = pending && ["Pendiente", "Sin asignar"].includes(area?.trim()) ? "" : area || "";
  document.getElementById("edit-node-direccion").value = direccion || "";
  document.getElementById("edit-node-piso").value = piso || "";
  document.getElementById("edit-node-save").textContent = pending ? "Autorizar" : "Guardar";
  document.getElementById("edit-node-replace").classList.toggle("hidden", nodeState(node) !== "ACTIVE");
  document.getElementById("edit-node-disable").classList.toggle("hidden", nodeState(node) !== "ACTIVE");
  showModal("edit-node-modal", "edit-node-backdrop");
}

function abrirModalConfig(sensor) {
  document.getElementById("modal-title").textContent = `Configurar: ${sensor.id}`;
  document.getElementById("modal-sensor-nombre").textContent = sensor.nombre_tarjeta;
  document.getElementById("modal-sensor-id").value = sensor.id;
  document.getElementById("modal-lim-alto").value = sensor.limite_alto ?? 30;
  document.getElementById("modal-lim-bajo").value = sensor.limite_bajo ?? 0;
  document.getElementById("modal-visible").checked = sensor.visible;
  document.getElementById("modal-alarm-delay").value = sensor.alarm_delay_seconds ?? 300;
  document.getElementById("modal-hysteresis").value = sensor.hysteresis ?? 0.5;
  showModal("config-modal", "config-modal-backdrop");
}

function showDiscoveryModal() {
  const container = document.getElementById("discovery-list-container");
  container.replaceChildren(el("p", "Selecciona un dispositivo para activarlo:"));
  const pending = allNodosData.filter(node => nodeState(node) === "PENDING");
  if (!pending.length) container.appendChild(el("p", "No hay dispositivos nuevos."));
  pending.forEach(node => {
    const item = el("button", null, "discovery-item btn");
    item.type = "button";
    item.append(el("strong", node.id), el("span", ` | PENDING | Sensores: ${node.sensores?.length ?? 0} | Batería: ${node.bateria ?? "--"}%`), el("span", diagnosticText(node)));
    item.addEventListener("click", () => {
      hideAllModals();
      abrirModalEditarNodo(node.id, node.area, node.direccion, node.piso);
    });
    container.appendChild(item);
  });
  showModal("discovery-modal", "discovery-backdrop");
}

function readNodeLocation() {
  const data = {
    area: document.getElementById("edit-node-area").value.trim(),
    direccion: document.getElementById("edit-node-direccion").value.trim(),
    piso: document.getElementById("edit-node-piso").value.trim()
  };
  if (!data.area || ["Pendiente", "Sin asignar"].includes(data.area)) {
    const message = "Asigne un área válida.";
    throw Object.assign(new Error(message), { userMessage: message });
  }
  return data;
}

async function authorizePendingNode(id) {
  const node = allNodosData.find(item => item.id === id);
  if (!node || nodeState(node) !== "PENDING") throw Object.assign(new Error(), { userMessage: "El nodo debe estar PENDING." });
  const location = readNodeLocation();
  await nodeRequest(`/api/nodos/editar/${encodeURIComponent(id)}`, "PUT", location);
  Object.assign(node, location, { estado: "PENDING" });
  const credential = await nodeRequest(`/api/v1/devices/${encodeURIComponent(id)}/authorize`, "POST");
  if (credential?.device_id !== id || typeof credential.api_key !== "string" || !credential.api_key) {
    throw Object.assign(new Error(), { userMessage: "El servidor no devolvió la credencial esperada. Revise el estado del nodo antes de reintentar." });
  }
  node.estado = "ACTIVE";
  hideAllModals();
  document.getElementById("device-key-id").textContent = credential.device_id;
  document.getElementById("device-api-key").value = credential.api_key;
  showModal("device-key-modal", "device-key-backdrop");
  await cargarNodos();
}

async function handleEditNode() {
  return runNodeAction("edit-node-save", async () => {
    const id = document.getElementById("edit-node-id-hidden").value;
    const node = allNodosData.find(item => item.id === id);
    if (node && nodeState(node) === "PENDING") return authorizePendingNode(id);
    await nodeRequest(`/api/nodos/editar/${encodeURIComponent(id)}`, "PUT", readNodeLocation());
    hideAllModals();
    await cargarNodos();
  });
}

async function handleDisableNode() {
  if (nodeMutationBusy) return;
  const id = document.getElementById("edit-node-id-hidden").value;
  if (!confirm(`¿Deshabilitar el nodo ${id}? Se conservará su historial.`)) return;
  return runNodeAction("edit-node-disable", async () => {
    await nodeRequest(`/api/v1/devices/${encodeURIComponent(id)}/disable`, "POST");
    hideAllModals();
    await cargarNodos();
  });
}

function abrirModalReemplazo() {
  const oldId = document.getElementById("edit-node-id-hidden").value;
  const oldNode = allNodosData.find(node => node.id === oldId);
  if (!oldNode || nodeState(oldNode) !== "ACTIVE") return;
  const pending = allNodosData.filter(node => nodeState(node) === "PENDING" && node.id !== oldId);
  const select = document.getElementById("replace-new-select");
  select.replaceChildren(new Option(pending.length ? "Seleccione un dispositivo" : "No hay dispositivos PENDING", ""));
  pending.forEach(node => select.appendChild(new Option(node.id, node.id)));
  document.getElementById("replace-old-id").textContent = oldId;
  document.getElementById("replace-confirm").disabled = !pending.length;
  hideAllModals();
  showModal("replace-modal", "replace-backdrop");
}

async function handleReplaceNode() {
  const oldId = document.getElementById("replace-old-id").textContent;
  const newId = document.getElementById("replace-new-select").value;
  if (!newId || newId === oldId || !allNodosData.some(node => node.id === newId && nodeState(node) === "PENDING")) {
    showNodeError("Seleccione un dispositivo PENDING distinto del actual.");
    return;
  }
  return runNodeAction("replace-confirm", async () => {
    await nodeRequest('/api/nodos/reemplazar', "POST", { id_viejo: oldId, id_nuevo: newId });
    hideAllModals();
    await cargarNodos();
    showNodeError("Reemplazo completado. Autorice el dispositivo nuevo desde Dispositivos Detectados.");
  });
}

async function guardarConfiguracionSensor() {
  return runNodeAction("modal-save-btn", async () => {
    const id = document.getElementById("modal-sensor-id").value;
    const inputs = ["modal-lim-alto", "modal-lim-bajo", "modal-alarm-delay", "modal-hysteresis"].map(name => document.getElementById(name).value.trim());
    const [high, low, delay, hysteresis] = inputs.map(Number);
    if (inputs.some(value => value === "") || ![high, low, delay, hysteresis].every(Number.isFinite) || low >= high || !Number.isInteger(delay) || delay < 0 || hysteresis < 0) {
      throw Object.assign(new Error(), { userMessage: "Revise los límites (bajo < alto), el retardo entero y la histéresis no negativa." });
    }
    await nodeRequest(`/api/sensor/config/${encodeURIComponent(id)}`, "POST", {
      limite_alto: high, limite_bajo: low, visible: document.getElementById("modal-visible").checked,
      alarm_delay_seconds: delay, hysteresis
    });
    hideAllModals();
    await cargarNodos();
  });
}

function onAreaChange() {
  const area = document.getElementById("area-select").value;
  const select = document.getElementById("node-select");
  const previous = select.value;
  const nodes = allNodosData.filter(node => nodeState(node) === "ACTIVE" && (!area || node.area === area));
  select.replaceChildren(new Option("Todos los Nodos", ""));
  nodes.forEach(node => select.appendChild(new Option(node.id, node.id)));
  if (nodes.some(node => node.id === previous)) select.value = previous;
  filtrarVista();
}

function filtrarVista() {
  const area = document.getElementById("area-select").value;
  const id = document.getElementById("node-select").value;
  document.querySelectorAll(".node-card").forEach(card => {
    card.classList.toggle("hidden", Boolean((area && card.dataset.area !== area) || (id && card.dataset.nodeId !== id)));
  });
  buscarSensor();
}

function buscarSensor() {
  const text = document.getElementById("sensor-search").value.trim().toLowerCase();
  document.querySelectorAll(".sensor-row").forEach(row => { row.style.display = row.textContent.toLowerCase().includes(text) ? "" : "none"; });
}

async function copyDeviceKey() {
  const input = document.getElementById("device-api-key");
  if (!input.value) return;
  try {
    await navigator.clipboard.writeText(input.value);
    document.getElementById("device-key-message").textContent = "Credencial copiada.";
  } catch (error) {
    input.focus();
    input.select();
    document.getElementById("device-key-message").textContent = "No se pudo copiar automáticamente. Copie la credencial seleccionada.";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  cargarNodos();
  document.getElementById("area-select").addEventListener("change", onAreaChange);
  document.getElementById("node-select").addEventListener("change", filtrarVista);
  document.getElementById("sensor-search").addEventListener("input", buscarSensor);
  const actions = { "incoming-nodes-btn": showDiscoveryModal, "edit-node-save": handleEditNode,
    "edit-node-disable": handleDisableNode, "edit-node-replace": abrirModalReemplazo,
    "replace-confirm": handleReplaceNode, "modal-save-btn": guardarConfiguracionSensor,
    "device-key-copy": copyDeviceKey };
  Object.entries(actions).forEach(([id, fn]) => document.getElementById(id).addEventListener("click", fn));
  document.querySelectorAll(".modal-close-btn, .modal-footer .btn-secondary").forEach(button => button.addEventListener("click", hideAllModals));
  document.querySelectorAll(".modal form").forEach(form => form.addEventListener("submit", event => event.preventDefault()));
});
