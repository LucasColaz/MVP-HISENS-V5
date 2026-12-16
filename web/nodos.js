const fetchWithToken = window.fetchWithToken;

async function readResponse(response) {
  return (response.headers.get("Content-Type") || "").includes("application/json")
    ? response.json().catch(() => null)
    : response.text();
}

function checkResponse(response, data) {
  if (response.ok) return;
  let message = "No se pudo completar la solicitud.";
  if (response.status === 401) message = "Sesión expirada. Inicie sesión nuevamente.";
  else if (response.status === 403) message = "No tiene permisos para realizar esta operación.";
  else if (response.status >= 500) message = "Error del servidor. Intente nuevamente.";
  else if ([400, 409, 422].includes(response.status)) {
    message = typeof data?.detail === "string" ? data.detail : "Revise los datos ingresados.";
  } else if (response.status === 404) message = "No se encontró el recurso solicitado.";
  throw Object.assign(new Error(message), { userMessage: message });
}

function nodeStatusNormalized(node) {
  if (node.status) return node.status;
  if (node.is_active === false || ["RETIRED", "DISABLED"].includes(node.estado)) return "retired";
  if (node.estado === "PENDING") return "pending";
  return "active";
}

let allNodosData = [];
let pendingDevicesData = [];
let nodeMutationBusy = false;
let nodesRequestId = 0;

function el(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function showNodeMessage(message) {
  const banner = document.getElementById("node-message");
  if (!message) {
    banner.textContent = "";
    banner.classList.add("hidden");
    return;
  }
  banner.textContent = message;
  banner.classList.remove("hidden");
}

function showNodeError(message) {
  const target = document.querySelector(".modal:not(.hidden) .node-error");
  if (target) {
    target.textContent = message;
    target.classList.remove("hidden");
    return;
  }
  showNodeMessage(message);
}

function hideAllModals() {
  document.querySelectorAll(".modal, .modal-backdrop").forEach(element => element.classList.add("hidden"));
  document.querySelectorAll(".node-error").forEach(element => element.classList.add("hidden"));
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
    method,
    headers: { "Content-Type": "application/json" },
    ...(data === undefined ? {} : { body: JSON.stringify(data) }),
  });
  const body = await readResponse(response);
  checkResponse(response, body);
  return body;
}

function formatDateTime(iso) {
  if (!iso) return "--";
  const dt = new Date(iso);
  return Number.isFinite(dt.getTime()) ? dt.toLocaleString() : "--";
}

function formatLastReading(dev) {
  if (typeof dev.last_temperature === "number" && Number.isFinite(dev.last_temperature)) {
    return `${dev.last_temperature.toFixed(2)} °C`;
  }
  const lr = dev.last_reading;
  if (lr && Array.isArray(lr.readings) && lr.readings.length) {
    const first = lr.readings[0];
    if (typeof first.value === "number") return `${first.value.toFixed(2)} (${first.status || "OK"})`;
    if (first.status) return first.status;
  }
  return "Sin lectura numérica";
}

async function cargarNodos() {
  const requestId = ++nodesRequestId;
  try {
    const [nodesRes, pendingRes] = await Promise.all([
      fetchWithToken("/api/nodes"),
      fetchWithToken("/api/nodes/pending"),
    ]);
    const [nodesBody, pendingBody] = await Promise.all([
      readResponse(nodesRes),
      readResponse(pendingRes),
    ]);
    checkResponse(nodesRes, nodesBody);
    checkResponse(pendingRes, pendingBody);
    if (!Array.isArray(nodesBody) || !Array.isArray(pendingBody)) {
      throw new Error("Respuesta inválida del servidor");
    }
    if (requestId !== nodesRequestId) return;

    allNodosData = nodesBody;
    pendingDevicesData = pendingBody;

    renderPendingDevicesBanner();
    renderNodesList();
  } catch (error) {
    if (requestId === nodesRequestId) {
      showNodeMessage(error.userMessage || "No se pudieron cargar los nodos.");
    }
  }
}

function renderPendingDevicesBanner() {
  const banner = document.getElementById("pending-devices-banner");
  const list = document.getElementById("pending-devices-list");
  const incomingBtn = document.getElementById("incoming-nodes-btn");
  const count = pendingDevicesData.length;

  document.getElementById("incoming-count").textContent = count;
  document.getElementById("pending-banner-count").textContent = count;
  incomingBtn.classList.toggle("hidden", count === 0);
  banner.classList.toggle("hidden", count === 0);

  list.replaceChildren();
  pendingDevicesData.forEach(dev => {
    const card = el("div", null, "pending-device-card");
    const header = el("div", null);
    header.style.display = "flex";
    header.style.justifyContent = "space-between";
    header.style.alignItems = "center";
    header.append(
      el("strong", `MAC: ${dev.mac_address}`),
      el("span", "PENDING", "status-badge status-warn")
    );

    const meta = el("div", null, "pending-device-meta");
    meta.append(
      el("span", `IP: ${dev.ip_address || "Desconocida"}`),
      el("span", `Última lectura: ${formatLastReading(dev)}`),
      el("span", `Detectado: ${formatDateTime(dev.last_seen_at)}`)
    );
    if (dev.firmware_version) meta.append(el("span", `FW: ${dev.firmware_version}`));
    if (dev.rssi != null) meta.append(el("span", `RSSI: ${dev.rssi} dBm`));

    const actions = el("div", null, "pending-device-actions");
    const approveBtn = el("button", "Dar de alta como Nodo nuevo", "btn btn-primary");
    approveBtn.type = "button";
    approveBtn.addEventListener("click", () => abrirModalCrearNodo(dev));

    const replaceBtn = el("button", "Usar como reemplazo de un Nodo existente", "btn btn-warning-soft");
    replaceBtn.type = "button";
    replaceBtn.addEventListener("click", () => abrirModalReemplazo(null, dev.id));

    const dismissBtn = el("button", "Descartar", "btn btn-secondary");
    dismissBtn.type = "button";
    dismissBtn.addEventListener("click", async () => {
      if (!confirm(`¿Descartar el dispositivo pendiente ${dev.mac_address}?`)) return;
      try {
        await nodeRequest(`/api/nodes/pending/${dev.id}`, "DELETE");
        await cargarNodos();
      } catch (err) {
        showNodeMessage(err.userMessage || "No se pudo descartar el dispositivo.");
      }
    });

    actions.append(approveBtn, replaceBtn, dismissBtn);
    card.append(header, meta, actions);
    list.appendChild(card);
  });
}

function renderNodesList() {
  const statusFilter = document.getElementById("status-filter-select").value || "active";
  const container = document.getElementById("nodos-container");
  const filteredByStatus = allNodosData.filter(node => {
    const st = nodeStatusNormalized(node);
    if (statusFilter === "all") return st !== "pending";
    return st === statusFilter;
  });

  container.replaceChildren();
  if (!filteredByStatus.length) {
    const emptyMsg = statusFilter === "retired"
      ? "No hay nodos dados de baja."
      : "No hay nodos activos configurados.";
    container.appendChild(el("p", emptyMsg));
  } else {
    filteredByStatus.forEach(node => container.appendChild(crearTarjetaNodo(node)));
  }

  const areaSelect = document.getElementById("area-select");
  const prevArea = areaSelect.value;
  const areas = [...new Set(
    allNodosData
      .filter(n => nodeStatusNormalized(n) !== "pending")
      .map(n => n.area)
      .filter(Boolean)
  )].sort((a, b) => a.localeCompare(b));

  areaSelect.replaceChildren(new Option("Todas las Áreas", ""));
  const datalist = document.getElementById("areas-list");
  datalist.replaceChildren();
  areas.forEach(area => {
    areaSelect.appendChild(new Option(area, area));
    datalist.appendChild(new Option(area, area));
  });
  if (areas.includes(prevArea)) areaSelect.value = prevArea;
  onAreaChange();
}

function diagnosticText(node) {
  const parts = [];
  if (node.firmware_version != null) parts.push(`Firmware: ${node.firmware_version}`);
  if (node.rssi != null) parts.push(`RSSI: ${node.rssi} dBm`);
  if (node.last_seen) parts.push(`Última conexión: ${formatDateTime(node.last_seen)}`);
  if (node.retired_at) parts.push(`Fecha de baja: ${formatDateTime(node.retired_at)}`);
  return parts.join(" | ");
}

function crearTarjetaNodo(node) {
  const st = nodeStatusNormalized(node);
  const isActive = st === "active";
  const card = el("div", null, "node-card");
  card.dataset.nodeId = node.id;
  card.dataset.area = node.area || "";

  const header = el("h2");
  const titleWrap = el("div");
  titleWrap.style.display = "flex";
  titleWrap.style.flexDirection = "column";
  titleWrap.style.gap = "2px";
  const displayName = node.nombre_equipo ? `${node.nombre_equipo}` : node.id;
  const titleMain = el("strong", displayName);
  const titleSub = el("small", `ID: ${node.id}`);
  titleSub.style.color = "#64748b";
  titleSub.style.fontWeight = "500";
  titleWrap.append(titleMain, titleSub);

  const actions = el("div", null, "node-card-actions");

  const auditBtn = el("button", "Historial / Auditoría", "btn btn-sm btn-audit-soft");
  auditBtn.type = "button";
  auditBtn.addEventListener("click", () => abrirModalAuditoria(node.id));
  actions.appendChild(auditBtn);

  if (isActive) {
    const editBtn = el("button", "Editar", "btn btn-sm btn-secondary");
    editBtn.type = "button";
    editBtn.addEventListener("click", () => abrirModalEditarNodo(node));

    const replaceBtn = el("button", "Reemplazar Hardware", "btn btn-sm btn-warning-soft");
    replaceBtn.type = "button";
    replaceBtn.addEventListener("click", () => abrirModalReemplazo(node.id, null));

    const retireBtn = el("button", "Dar de baja", "btn btn-sm btn-danger-soft");
    retireBtn.type = "button";
    retireBtn.addEventListener("click", () => abrirModalBaja(node));

    actions.append(editBtn, replaceBtn, retireBtn);
  }

  header.append(titleWrap, actions);

  const statusBar = el("div", null, "node-status");
  const location = [node.area, node.direccion, node.piso].filter(Boolean).join(" - ");
  const badge = el(
    "span",
    isActive ? "ACTIVO" : "DADO DE BAJA",
    `status-badge ${isActive ? "status-ok" : "status-retired"}`
  );
  statusBar.append(
    el("span", location || "Sin ubicación"),
    badge,
    el("span", `${node.bateria ?? "--"}%`, `node-battery ${node.bateria > 20 ? "batt-ok" : "batt-low"}`)
  );

  const hwBar = el("div", null, "node-hw-bar");
  const thresholdsText = (node.min_threshold != null || node.max_threshold != null)
    ? `${node.min_threshold ?? "--"} °C a ${node.max_threshold ?? "--"} °C`
    : "Según sensor";
  hwBar.append(
    el("span", `Placa MAC: ${node.mac_address || (isActive ? "Sin vincular" : "Revocada")}`),
    el("span", `Hardware ID: ${node.hardware_id || "--"}`),
    el("span", `Umbrales nodo: ${thresholdsText}`)
  );

  card.append(header, statusBar, hwBar);

  const diagnostics = diagnosticText(node);
  if (diagnostics) card.appendChild(el("p", diagnostics, "node-diagnostics-line"));

  const tableContainer = el("div", null, "sensor-table-container table-responsive");
  tableContainer.tabIndex = 0;
  tableContainer.setAttribute("role", "region");
  tableContainer.setAttribute("aria-label", "Sensores del nodo: tabla desplazable");
  const table = el("table", null, "styled-table");
  const head = el("thead");
  const headings = el("tr");
  const body = el("tbody");
  ["ID", "Nombre", "Tipo", "Umbrales", "Conf"].forEach(text => headings.appendChild(el("th", text)));
  head.appendChild(headings);

  const sensors = node.sensores || [];
  if (!sensors.length) {
    const emptyRow = el("tr");
    const emptyCell = el("td", "Sin sensores registrados aún.");
    emptyCell.colSpan = 5;
    emptyCell.style.textAlign = "center";
    emptyCell.style.color = "#64748b";
    emptyRow.appendChild(emptyCell);
    body.appendChild(emptyRow);
  } else {
    sensors.forEach(sensor => {
      const row = el("tr", null, "sensor-row");
      const rangeStr = (sensor.limite_bajo != null || sensor.limite_alto != null)
        ? `${sensor.limite_bajo ?? "--"} a ${sensor.limite_alto ?? "--"} ${sensor.unidad || ""}`.trim()
        : "--";
      [
        sensor.id,
        `${sensor.nombre_tarjeta || ""}${sensor.visible ? "" : " (Oculto)"}`,
        sensor.tipo,
        rangeStr,
      ].forEach(text => row.appendChild(el("td", text)));
      const cell = el("td");
      const button = el("button", "Configurar", "btn btn-sm btn-secondary edit-sensor-btn");
      button.type = "button";
      button.disabled = !isActive;
      button.addEventListener("click", () => abrirModalConfig(sensor));
      const actions = el("div", null, "table-actions");
      actions.appendChild(button);
      cell.appendChild(actions);
      row.appendChild(cell);
      body.appendChild(row);
    });
  }

  table.append(head, body);
  tableContainer.appendChild(table);
  card.appendChild(tableContainer);
  return card;
}

function addSensorDraftRow(defaults = {}) {
  const container = document.getElementById("create-sensors-list");
  const row = el("div", null, "sensor-draft-row");

  const sidInput = el("input");
  sidInput.type = "text";
  sidInput.className = "styled-input draft-sensor-id";
  sidInput.placeholder = "ID / ROM (ej: temp_1)";
  sidInput.value = defaults.sensor_id || "";

  const nameInput = el("input");
  nameInput.type = "text";
  nameInput.className = "styled-input draft-sensor-name";
  nameInput.placeholder = "Nombre tarjeta (ej: Sonda Principal)";
  nameInput.value = defaults.nombre_tarjeta || "";

  const typeSelect = el("select");
  typeSelect.className = "styled-select draft-sensor-type";
  ["Temperatura", "Humedad", "Presión", "Contacto"].forEach(t => typeSelect.add(new Option(t, t)));
  typeSelect.value = defaults.tipo || "Temperatura";

  const removeBtn = el("button", "✕", "btn btn-danger-soft");
  removeBtn.type = "button";
  removeBtn.style.width = "auto";
  removeBtn.style.padding = "6px 10px";
  removeBtn.addEventListener("click", () => row.remove());

  row.append(sidInput, nameInput, typeSelect, removeBtn);
  container.appendChild(row);
}

function abrirModalCrearNodo(pendingDevice = null) {
  document.getElementById("create-node-title").textContent = pendingDevice
    ? `Aprobar Dispositivo: ${pendingDevice.mac_address}`
    : "Crear Nodo Nuevo";
  document.getElementById("create-pending-id").value = pendingDevice ? String(pendingDevice.id) : "";
  document.getElementById("create-node-name").value = "";
  document.getElementById("create-node-id").value = "";
  document.getElementById("create-node-area").value = "";
  document.getElementById("create-node-mac").value = pendingDevice ? pendingDevice.mac_address : "";
  document.getElementById("create-node-mac").readOnly = Boolean(pendingDevice);
  document.getElementById("create-node-direccion").value = "";
  document.getElementById("create-node-piso").value = "";
  document.getElementById("create-node-min").value = "2";
  document.getElementById("create-node-max").value = "8";

  const sensorsList = document.getElementById("create-sensors-list");
  sensorsList.replaceChildren();
  const lr = pendingDevice?.last_reading;
  const detectedReadings = Array.isArray(lr?.readings) ? lr.readings : [];
  if (detectedReadings.length) {
    detectedReadings.forEach((r, idx) => {
      addSensorDraftRow({
        sensor_id: r.sensor_id || r.rom || `sensor_${idx + 1}`,
        nombre_tarjeta: "",
        tipo: "Temperatura",
      });
    });
  } else {
    addSensorDraftRow({ sensor_id: "temp_1", nombre_tarjeta: "", tipo: "Temperatura" });
  }
  showModal("create-node-modal", "create-node-backdrop");
}

async function handleCreateNode() {
  return runNodeAction("create-node-save", async () => {
    const pendingRaw = document.getElementById("create-pending-id").value;
    const nombre_equipo = document.getElementById("create-node-name").value.trim();
    const node_id = document.getElementById("create-node-id").value.trim() || null;
    const area = document.getElementById("create-node-area").value.trim();
    const mac_address = document.getElementById("create-node-mac").value.trim() || null;
    const direccion = document.getElementById("create-node-direccion").value.trim() || null;
    const piso = document.getElementById("create-node-piso").value.trim() || null;
    const minRaw = document.getElementById("create-node-min").value.trim();
    const maxRaw = document.getElementById("create-node-max").value.trim();
    const min_threshold = minRaw === "" ? null : Number(minRaw);
    const max_threshold = maxRaw === "" ? null : Number(maxRaw);

    if (!nombre_equipo) throw Object.assign(new Error(), { userMessage: "Ingrese el nombre del equipo." });
    if (!area || ["Pendiente", "Sin asignar"].includes(area)) {
      throw Object.assign(new Error(), { userMessage: "Asigne un sector/área válido." });
    }
    if ((min_threshold !== null && !Number.isFinite(min_threshold)) ||
        (max_threshold !== null && !Number.isFinite(max_threshold)) ||
        (min_threshold !== null && max_threshold !== null && min_threshold >= max_threshold)) {
      throw Object.assign(new Error(), { userMessage: "Revise los umbrales mínimo y máximo (mín < máx)." });
    }

    const sensors = [];
    document.querySelectorAll("#create-sensors-list .sensor-draft-row").forEach(row => {
      const sid = row.querySelector(".draft-sensor-id").value.trim();
      const sname = row.querySelector(".draft-sensor-name").value.trim();
      const stype = row.querySelector(".draft-sensor-type").value;
      if (sid) {
        sensors.push({
          sensor_id: sid,
          nombre_tarjeta: sname || nombre_equipo,
          tipo: stype,
          unidad: stype === "Temperatura" ? "°C" : stype === "Humedad" ? "%" : stype === "Presión" ? "Pa" : "",
          limite_bajo: min_threshold,
          limite_alto: max_threshold,
          visible: true,
        });
      }
    });

    const payload = {
      node_id,
      nombre_equipo,
      area,
      direccion,
      piso,
      pending_device_id: pendingRaw ? Number(pendingRaw) : null,
      mac_address,
      min_threshold,
      max_threshold,
      sensors,
    };

    const created = await nodeRequest("/api/nodes", "POST", payload);
    hideAllModals();
    showApiKeyModal(created.node.id, created.api_key);
    await cargarNodos();
  });
}

function showApiKeyModal(nodeId, apiKey) {
  document.getElementById("device-key-id").textContent = nodeId;
  document.getElementById("device-api-key").value = apiKey;
  showModal("device-key-modal", "device-key-backdrop");
}

function abrirModalEditarNodo(node) {
  document.getElementById("edit-node-id-display").textContent = node.id;
  document.getElementById("edit-node-id-hidden").value = node.id;
  document.getElementById("edit-node-name").value = node.nombre_equipo || "";
  document.getElementById("edit-node-area").value = node.area || "";
  document.getElementById("edit-node-direccion").value = node.direccion || "";
  document.getElementById("edit-node-piso").value = node.piso || "";
  document.getElementById("edit-node-min").value = node.min_threshold ?? "";
  document.getElementById("edit-node-max").value = node.max_threshold ?? "";
  document.getElementById("edit-node-apply-thresholds").checked = false;
  showModal("edit-node-modal", "edit-node-backdrop");
}

async function handleEditNode() {
  return runNodeAction("edit-node-save", async () => {
    const id = document.getElementById("edit-node-id-hidden").value;
    const area = document.getElementById("edit-node-area").value.trim();
    if (!area || ["Pendiente", "Sin asignar"].includes(area)) {
      throw Object.assign(new Error(), { userMessage: "Asigne un sector/área válido." });
    }
    const minRaw = document.getElementById("edit-node-min").value.trim();
    const maxRaw = document.getElementById("edit-node-max").value.trim();
    const min_threshold = minRaw === "" ? null : Number(minRaw);
    const max_threshold = maxRaw === "" ? null : Number(maxRaw);
    if ((min_threshold !== null && !Number.isFinite(min_threshold)) ||
        (max_threshold !== null && !Number.isFinite(max_threshold)) ||
        (min_threshold !== null && max_threshold !== null && min_threshold >= max_threshold)) {
      throw Object.assign(new Error(), { userMessage: "El umbral mínimo debe ser menor que el máximo." });
    }
    await nodeRequest(`/api/nodes/${encodeURIComponent(id)}`, "PUT", {
      nombre_equipo: document.getElementById("edit-node-name").value.trim() || null,
      area,
      direccion: document.getElementById("edit-node-direccion").value.trim() || null,
      piso: document.getElementById("edit-node-piso").value.trim() || null,
      min_threshold,
      max_threshold,
      apply_thresholds_to_sensors: document.getElementById("edit-node-apply-thresholds").checked,
    });
    hideAllModals();
    showNodeMessage(`Nodo ${id} actualizado correctamente.`);
    await cargarNodos();
  });
}

function abrirModalReemplazo(preselectedNodeId = null, preselectedPendingId = null) {
  const activeNodes = allNodosData.filter(n => nodeStatusNormalized(n) === "active");
  if (!activeNodes.length) {
    showNodeMessage("No hay nodos activos disponibles para reemplazar.");
    return;
  }

  const nodeSelect = document.getElementById("replace-target-node-select");
  nodeSelect.replaceChildren();
  activeNodes.forEach(n => {
    const label = n.nombre_equipo ? `${n.nombre_equipo} [${n.id}] (${n.mac_address || "sin MAC"})` : `${n.id} (${n.mac_address || "sin MAC"})`;
    nodeSelect.add(new Option(label, n.id));
  });
  if (preselectedNodeId && activeNodes.some(n => n.id === preselectedNodeId)) {
    nodeSelect.value = preselectedNodeId;
  }

  const pendingSelect = document.getElementById("replace-pending-select");
  pendingSelect.replaceChildren(new Option(
    pendingDevicesData.length ? "-- Elegir placa pendiente (opcional) --" : "No hay placas pendientes detectadas",
    ""
  ));
  pendingDevicesData.forEach(dev => {
    pendingSelect.add(new Option(`${dev.mac_address} (IP: ${dev.ip_address || "N/A"})`, String(dev.id)));
  });
  if (preselectedPendingId && pendingDevicesData.some(p => p.id === preselectedPendingId)) {
    pendingSelect.value = String(preselectedPendingId);
  }

  document.getElementById("replace-manual-mac").value = "";
  document.getElementById("replace-reason").value = "";
  showModal("replace-modal", "replace-backdrop");
}

async function handleReplaceNode() {
  return runNodeAction("replace-confirm", async () => {
    const nodeId = document.getElementById("replace-target-node-select").value;
    const pendingVal = document.getElementById("replace-pending-select").value;
    const manualMac = document.getElementById("replace-manual-mac").value.trim();
    const reason = document.getElementById("replace-reason").value.trim();

    if (!nodeId) throw Object.assign(new Error(), { userMessage: "Seleccione el nodo a reemplazar." });
    if (!pendingVal && !manualMac) {
      throw Object.assign(new Error(), { userMessage: "Seleccione una placa pendiente o ingrese la nueva MAC manualmente." });
    }
    if (reason.length < 3) {
      throw Object.assign(new Error(), { userMessage: "Ingrese el motivo del reemplazo (mínimo 3 caracteres)." });
    }

    const payload = {
      pending_device_id: pendingVal ? Number(pendingVal) : null,
      new_mac_address: pendingVal ? null : manualMac,
      reason,
    };

    const res = await nodeRequest(`/api/nodes/${encodeURIComponent(nodeId)}/replace`, "POST", payload);
    hideAllModals();
    showNodeMessage(`Hardware reemplazado en ${nodeId}: ${res.old_mac_address} -> ${res.new_mac_address}.`);
    showApiKeyModal(res.node_id, res.api_key);
    await cargarNodos();
  });
}

function abrirModalBaja(node) {
  document.getElementById("retire-node-id").value = node.id;
  document.getElementById("retire-node-label").textContent = node.nombre_equipo ? `${node.nombre_equipo} (${node.id})` : node.id;
  document.getElementById("retire-reason").value = "";
  showModal("retire-modal", "retire-backdrop");
}

async function handleRetireNode() {
  return runNodeAction("retire-confirm-btn", async () => {
    const id = document.getElementById("retire-node-id").value;
    const reason = document.getElementById("retire-reason").value.trim() || null;
    await nodeRequest(`/api/nodes/${encodeURIComponent(id)}`, "DELETE", { reason });
    hideAllModals();
    showNodeMessage(`Nodo ${id} dado de baja lógica. Su historial se mantiene disponible en Registros.`);
    await cargarNodos();
  });
}

async function abrirModalAuditoria(nodeId) {
  document.getElementById("audit-node-id").textContent = nodeId;
  const tbody = document.getElementById("audit-events-body");
  const loadingRow = el("tr");
  const loadingCell = el("td", "Cargando historial...");
  loadingCell.colSpan = 4;
  loadingCell.style.textAlign = "center";
  loadingRow.appendChild(loadingCell);
  tbody.replaceChildren(loadingRow);
  showModal("audit-modal", "audit-backdrop");

  try {
    const events = await nodeRequest(`/api/nodes/${encodeURIComponent(nodeId)}/events`, "GET");
    tbody.replaceChildren();
    if (!events.length) {
      const row = el("tr");
      const cell = el("td", "No hay eventos registrados para este nodo.");
      cell.colSpan = 4;
      cell.style.textAlign = "center";
      row.appendChild(cell);
      tbody.appendChild(row);
      return;
    }
    events.forEach(ev => {
      const row = el("tr");
      const badge = el("span", ev.event_type, `audit-event-badge ev-${ev.event_type}`);
      const typeCell = el("td");
      typeCell.appendChild(badge);
      row.append(
        el("td", formatDateTime(ev.created_at)),
        el("td", ev.username || "Sistema"),
        typeCell,
        el("td", ev.detail || "")
      );
      tbody.appendChild(row);
    });
  } catch (err) {
    showNodeError(err.userMessage || "No se pudo cargar la auditoría del nodo.");
  }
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

async function guardarConfiguracionSensor() {
  return runNodeAction("modal-save-btn", async () => {
    const id = document.getElementById("modal-sensor-id").value;
    const inputs = ["modal-lim-alto", "modal-lim-bajo", "modal-alarm-delay", "modal-hysteresis"].map(
      name => document.getElementById(name).value.trim()
    );
    const [high, low, delay, hysteresis] = inputs.map(Number);
    if (inputs.some(value => value === "") || ![high, low, delay, hysteresis].every(Number.isFinite) ||
        low >= high || !Number.isInteger(delay) || delay < 0 || hysteresis < 0) {
      throw Object.assign(new Error(), {
        userMessage: "Revise los límites (bajo < alto), el retardo entero y la histéresis no negativa.",
      });
    }
    await nodeRequest(`/api/sensor/config/${encodeURIComponent(id)}`, "POST", {
      limite_alto: high,
      limite_bajo: low,
      visible: document.getElementById("modal-visible").checked,
      alarm_delay_seconds: delay,
      hysteresis,
    });
    hideAllModals();
    await cargarNodos();
  });
}

function onAreaChange() {
  const area = document.getElementById("area-select").value;
  const statusFilter = document.getElementById("status-filter-select").value || "active";
  const select = document.getElementById("node-select");
  const previous = select.value;
  const nodes = allNodosData.filter(node => {
    const st = nodeStatusNormalized(node);
    const matchesStatus = statusFilter === "all" ? st !== "pending" : st === statusFilter;
    return matchesStatus && (!area || node.area === area);
  });
  select.replaceChildren(new Option("Todos los Nodos", ""));
  nodes.forEach(node => {
    const label = node.nombre_equipo ? `${node.nombre_equipo} (${node.id})` : node.id;
    select.appendChild(new Option(label, node.id));
  });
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
  document.querySelectorAll(".node-card").forEach(card => {
    if (!text) {
      card.querySelectorAll(".sensor-row").forEach(row => { row.style.display = ""; });
      return;
    }
    const cardMatch = card.textContent.toLowerCase().includes(text);
    card.querySelectorAll(".sensor-row").forEach(row => {
      row.style.display = (cardMatch || row.textContent.toLowerCase().includes(text)) ? "" : "none";
    });
  });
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
  document.getElementById("status-filter-select").addEventListener("change", renderNodesList);
  document.getElementById("area-select").addEventListener("change", onAreaChange);
  document.getElementById("node-select").addEventListener("change", filtrarVista);
  document.getElementById("sensor-search").addEventListener("input", buscarSensor);
  document.getElementById("incoming-nodes-btn").addEventListener("click", () => {
    document.getElementById("pending-devices-banner").scrollIntoView({ behavior: "smooth" });
  });
  document.getElementById("new-node-btn").addEventListener("click", () => abrirModalCrearNodo(null));
  document.getElementById("add-sensor-draft-btn").addEventListener("click", () => addSensorDraftRow());

  const actions = {
    "create-node-save": handleCreateNode,
    "edit-node-save": handleEditNode,
    "replace-confirm": handleReplaceNode,
    "retire-confirm-btn": handleRetireNode,
    "modal-save-btn": guardarConfiguracionSensor,
    "device-key-copy": copyDeviceKey,
  };
  Object.entries(actions).forEach(([id, fn]) => document.getElementById(id).addEventListener("click", fn));

  document.querySelectorAll(".modal-close-btn, .modal-footer .btn-secondary").forEach(
    button => button.addEventListener("click", hideAllModals)
  );
  document.querySelectorAll(".modal form").forEach(
    form => form.addEventListener("submit", event => event.preventDefault())
  );
});
