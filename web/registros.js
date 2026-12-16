const fetchWithToken = window.fetchWithToken;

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

function tableMessage(tbody, message, columns = 4) {
  const row = document.createElement("tr");
  const cell = document.createElement("td");
  cell.colSpan = columns;
  cell.style.textAlign = "center";
  cell.textContent = message;
  row.appendChild(cell);
  tbody.replaceChildren(row);
}

let currentTab = 'alarmas';

// Estado de la pestaña "Mediciones por Nodo"
let nodesCache = [];
let nodesLoaded = false;
let selectedNodeId = "";
let selectedSensorId = "";
let medCurrentPage = 1;
let medTotalPages = 0;
let medRequestId = 0;
let medChartInstance = null;

document.addEventListener("DOMContentLoaded", () => {
    const today = new Date();
    const lastWeek = new Date();
    lastWeek.setDate(today.getDate() - 7);

    document.getElementById("filter-date-to").valueAsDate = today;
    document.getElementById("filter-date-from").valueAsDate = lastWeek;
    document.getElementById("med-date-to").valueAsDate = today;
    document.getElementById("med-date-from").valueAsDate = lastWeek;

    document.querySelectorAll(".tab-btn").forEach(btn => {
        btn.addEventListener("click", (e) => {
            const targetBtn = e.currentTarget;
            document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
            targetBtn.classList.add("active");

            currentTab = targetBtn.dataset.tab;
            switchMainTab();
        });
    });

    document.getElementById("btn-search").addEventListener("click", cargarRegistros);
    document.getElementById("btn-export").addEventListener("click", exportarCSV);

    document.getElementById("med-node-select").addEventListener("change", (e) => {
        selectedNodeId = e.target.value;
        medCurrentPage = 1;
        renderNodeMetaAndSensors();
        cargarMedicionesHistoricas();
    });
    document.getElementById("med-btn-search").addEventListener("click", () => {
        medCurrentPage = 1;
        cargarMedicionesHistoricas();
    });
    document.getElementById("med-status-filter").addEventListener("change", () => {
        medCurrentPage = 1;
        cargarMedicionesHistoricas();
    });
    document.getElementById("med-page-size").addEventListener("change", () => {
        medCurrentPage = 1;
        cargarMedicionesHistoricas();
    });
    document.getElementById("med-btn-prev").addEventListener("click", () => {
        if (medCurrentPage > 1) {
            medCurrentPage--;
            cargarMedicionesHistoricas();
        }
    });
    document.getElementById("med-btn-next").addEventListener("click", () => {
        if (medCurrentPage < medTotalPages) {
            medCurrentPage++;
            cargarMedicionesHistoricas();
        }
    });
    document.getElementById("med-btn-csv").addEventListener("click", () => exportarMediciones("csv"));
    document.getElementById("med-btn-pdf").addEventListener("click", () => exportarMediciones("pdf"));

    switchMainTab();
});

function switchMainTab() {
    const logsSection = document.getElementById("logs-section");
    const measurementsSection = document.getElementById("measurements-section");

    if (currentTab === "mediciones") {
        logsSection.classList.add("hidden");
        measurementsSection.classList.remove("hidden");
        if (!nodesLoaded) {
            cargarNodosYSensores();
        } else if (selectedNodeId && selectedSensorId) {
            cargarMedicionesHistoricas();
        }
        return;
    }

    measurementsSection.classList.add("hidden");
    logsSection.classList.remove("hidden");
    updateUIForTab();
    cargarRegistros();
}

function setTableHeaders(headersEl, titles) {
    const cells = titles.map(title => {
        const th = document.createElement("th");
        th.textContent = title;
        return th;
    });
    headersEl.replaceChildren(...cells);
}

function updateUIForTab() {
    const label = document.getElementById("dynamic-filter-label");
    const input = document.getElementById("filter-dynamic");
    const headers = document.getElementById("table-headers");

    input.value = "";

    if (currentTab === 'alarmas' || currentTab === 'conexiones') {
        label.textContent = "ID Sensor (Opcional):";
        input.placeholder = "Ej: LAB-T1";
        setTableHeaders(headers, ["Fecha/Hora", "Tipo", "Sensor", "Detalle"]);
    } else if (currentTab === 'auditoria') {
        label.textContent = "Usuario (Opcional):";
        input.placeholder = "Ej: admin";
        setTableHeaders(headers, ["Fecha/Hora", "Acción", "Usuario", "Detalle"]);
    } else if (currentTab === 'accesos') {
        label.textContent = "Usuario (Opcional):";
        input.placeholder = "Ej: admin";
        setTableHeaders(headers, ["Fecha/Hora", "Resultado", "Usuario", "IP / Detalle"]);
    }
}

function filterParams(tab = currentTab) {
  const params = new URLSearchParams();
  const desde = document.getElementById("filter-date-from").value;
  const hasta = document.getElementById("filter-date-to").value;
  const extra = document.getElementById("filter-dynamic").value.trim();
  if (desde) params.set("desde", desde);
  if (hasta) params.set("hasta", hasta);
  if (extra) params.set(["alarmas", "conexiones"].includes(tab) ? "sensor_id" : "username", extra);
  return params;
}

let logRequestId = 0;
async function cargarRegistros() {
  const requestId = ++logRequestId;
  const tbody = document.getElementById("table-body");
  tableMessage(tbody, "Cargando datos...");
  try {
    const res = await fetchWithToken(`/api/logs/${currentTab}?${filterParams()}`);
    checkResponse(res);
    const logs = await res.json();
    if (!Array.isArray(logs)) throw new Error("Respuesta inválida");
    if (requestId === logRequestId) renderTable(logs);
  } catch (error) {
    if (requestId === logRequestId) tableMessage(tbody, error.userMessage || "No se pudieron cargar los registros.");
  }
}

function renderTable(logs) {
  const tbody = document.getElementById("table-body");
  tbody.replaceChildren();
  if (!logs.length) return tableMessage(tbody, "No se encontraron registros en este rango.");
  logs.forEach(log => {
    const row = document.createElement("tr");
    const date = new Date(log.ts);
    const tipo = log.tipo_evento || "";
    const badge = document.createElement("span");
    badge.className = ["ALARMA_ALTA", "ALARMA_BAJA"].includes(tipo) ? "badge-alarma"
      : ["ALARMA_RECUPERADA", "DESCONECTADO", "RECONECTADO"].includes(tipo) ? "badge-conn" : "badge-audit";
    badge.textContent = tipo;
    const origin = ["alarmas", "conexiones"].includes(currentTab) ? log.id_sensor || "Desconocido" : log.username || "Sistema";
    [log.ts && Number.isFinite(date.getTime()) ? date.toLocaleString() : "Fecha no disponible", badge, origin, log.detalle || ""].forEach(value => {
      const cell = document.createElement("td");
      if (value === badge) cell.appendChild(badge);
      else cell.textContent = value;
      row.appendChild(cell);
    });
    tbody.appendChild(row);
  });
}

async function exportarCSV() {
  const btn = document.getElementById("btn-export");
  if (btn.disabled) return;
  btn.disabled = true;
  btn.textContent = "Generando...";
  const tab = currentTab;
  let downloadUrl;
  try {
    const response = await fetchWithToken(`/api/exportar/${tab}?${filterParams(tab)}`);
    checkResponse(response);
    downloadUrl = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = downloadUrl;
    link.download = `reporte_${tab}_${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } catch (error) {
    tableMessage(document.getElementById("table-body"), error.userMessage || "No se pudo descargar el reporte.");
  } finally {
    if (downloadUrl) URL.revokeObjectURL(downloadUrl);
    btn.textContent = "Exportar CSV";
    btn.disabled = false;
  }
}

// ============================================================================
// PESTAÑA "MEDICIONES POR NODO"
// ============================================================================

function showMedError(message) {
  const banner = document.getElementById("med-error-banner");
  if (!message) {
    banner.textContent = "";
    banner.classList.add("hidden");
    return;
  }
  banner.textContent = message;
  banner.classList.remove("hidden");
}

async function cargarNodosYSensores() {
  showMedError("");
  const select = document.getElementById("med-node-select");
  try {
    const res = await fetchWithToken("/api/nodes");
    const data = await res.json().catch(() => null);
    checkResponse(res, data);
    if (!Array.isArray(data)) throw new Error("Respuesta inválida");

    nodesCache = data.filter(n => (n.status || "").toLowerCase() !== "pending" && n.estado !== "PENDING");
    nodesLoaded = true;
    select.replaceChildren();

    if (!nodesCache.length) {
      select.add(new Option("Sin nodos registrados", ""));
      selectedNodeId = "";
      selectedSensorId = "";
      renderNodeMetaAndSensors();
      clearMeasurementsView("No hay nodos registrados.");
      return;
    }

    nodesCache.forEach(node => {
      const location = [node.area, node.direccion, node.piso].filter(Boolean).join(" - ");
      const displayName = node.nombre_equipo ? `${node.nombre_equipo} [${node.id}]` : node.id;
      const isRetired = node.status === "retired" || node.is_active === false || ["RETIRED", "DISABLED"].includes(node.estado);
      const retiredTag = isRetired ? " [Dado de baja]" : "";
      const label = location ? `${displayName} — ${location}${retiredTag}` : `${displayName}${retiredTag}`;
      select.add(new Option(label, node.id));
    });

    if (!selectedNodeId || !nodesCache.some(n => n.id === selectedNodeId)) {
      selectedNodeId = nodesCache[0].id;
    }
    select.value = selectedNodeId;
    medCurrentPage = 1;
    renderNodeMetaAndSensors();
    cargarMedicionesHistoricas();
  } catch (error) {
    select.replaceChildren(new Option("Error al cargar nodos", ""));
    showMedError(error.userMessage || "No se pudieron cargar los nodos.");
  }
}

function renderNodeMetaAndSensors() {
  const metaContainer = document.getElementById("med-node-meta");
  const sensorTabs = document.getElementById("med-sensor-tabs");
  metaContainer.replaceChildren();
  sensorTabs.replaceChildren();

  const node = nodesCache.find(n => n.id === selectedNodeId);
  if (!node) {
    selectedSensorId = "";
    return;
  }

  const location = [node.area, node.direccion, node.piso].filter(Boolean).join(" · ") || "Sin ubicación";
  const isRetired = node.status === "retired" || node.is_active === false || ["RETIRED", "DISABLED"].includes(node.estado);
  const badgeText = isRetired ? "DADO DE BAJA" : (node.estado || "ACTIVO");
  const badge = document.createElement("span");
  badge.className = `status-badge ${!isRetired && node.estado === "ACTIVE" ? "status-ok" : node.estado === "PENDING" ? "status-warn" : "status-alarm"}`;
  badge.textContent = badgeText;

  const locSpan = document.createElement("span");
  locSpan.textContent = `📍 ${location}`;
  metaContainer.append(locSpan, badge);

  const sensors = Array.isArray(node.sensores) ? node.sensores : [];
  if (!sensors.length) {
    selectedSensorId = "";
    const emptyMsg = document.createElement("span");
    emptyMsg.style.color = "#64748b";
    emptyMsg.textContent = "Este nodo aún no tiene sensores asociados.";
    sensorTabs.appendChild(emptyMsg);
    clearMeasurementsView("El nodo seleccionado no tiene sensores.");
    return;
  }

  if (!selectedSensorId || !sensors.some(s => s.id === selectedSensorId)) {
    selectedSensorId = sensors[0].id;
  }

  sensors.forEach((sensor, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `med-sensor-tab${sensor.id === selectedSensorId ? " active" : ""}`;
    btn.setAttribute("role", "tab");
    btn.setAttribute("aria-selected", sensor.id === selectedSensorId ? "true" : "false");
    const displayName = sensor.nombre_tarjeta || `Sensor ${idx + 1}`;
    btn.textContent = `${displayName} (${sensor.id})`;
    btn.addEventListener("click", () => {
      selectedSensorId = sensor.id;
      medCurrentPage = 1;
      document.querySelectorAll(".med-sensor-tab").forEach(el => {
        el.classList.remove("active");
        el.setAttribute("aria-selected", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      cargarMedicionesHistoricas();
    });
    sensorTabs.appendChild(btn);
  });
}

function buildMeasurementsParams(includePagination = true) {
  const params = new URLSearchParams();
  params.set("node_id", selectedNodeId);
  params.set("sensor_id", selectedSensorId);
  const startDate = document.getElementById("med-date-from").value;
  const endDate = document.getElementById("med-date-to").value;
  const statusVal = document.getElementById("med-status-filter").value;
  if (startDate) params.set("start_date", startDate);
  if (endDate) params.set("end_date", endDate);
  if (statusVal && statusVal !== "Todos") params.set("status", statusVal);
  if (includePagination) {
    params.set("page", String(medCurrentPage));
    params.set("page_size", document.getElementById("med-page-size").value || "25");
  }
  return params;
}

function clearMeasurementsView(message) {
  tableMessage(document.getElementById("med-table-body"), message, 4);
  updateSummaryCards(null);
  updatePaginationUI(0, 0);
  renderHistoryChart([]);
}

async function cargarMedicionesHistoricas() {
  if (!selectedNodeId || !selectedSensorId) return;
  showMedError("");
  const requestId = ++medRequestId;
  const tbody = document.getElementById("med-table-body");
  tableMessage(tbody, "Cargando mediciones históricas...", 4);

  try {
    const params = buildMeasurementsParams(true);
    const res = await fetchWithToken(`/api/records/history?${params}`);
    const payload = await res.json().catch(() => null);
    checkResponse(res, payload);
    if (requestId !== medRequestId) return;

    const items = Array.isArray(payload?.items) ? payload.items : [];
    medTotalPages = Number(payload?.total_pages || 0);
    medCurrentPage = Number(payload?.page || 1);

    updateSummaryCards(payload?.summary || null);
    renderMeasurementsTable(items);
    updatePaginationUI(medCurrentPage, medTotalPages);
    renderHistoryChart(Array.isArray(payload?.chart_points) ? payload.chart_points : []);
  } catch (error) {
    if (requestId !== medRequestId) return;
    showMedError(error.userMessage || "No se pudo cargar el historial de mediciones.");
    clearMeasurementsView("Error al cargar datos.");
  }
}

function updateSummaryCards(summary) {
  const fmt = (val) => (typeof val === "number" && Number.isFinite(val) ? `${val.toFixed(2)} °C` : "--");
  document.getElementById("med-sum-min").textContent = fmt(summary?.min_temp);
  document.getElementById("med-sum-max").textContent = fmt(summary?.max_temp);
  document.getElementById("med-sum-avg").textContent = fmt(summary?.avg_temp);
  document.getElementById("med-sum-total").textContent = String(summary?.total_records ?? 0);
}

function updatePaginationUI(page, totalPages) {
  const info = document.getElementById("med-page-info");
  const prevBtn = document.getElementById("med-btn-prev");
  const nextBtn = document.getElementById("med-btn-next");
  info.textContent = totalPages > 0 ? `Página ${page} de ${totalPages}` : "Sin resultados";
  prevBtn.disabled = page <= 1;
  nextBtn.disabled = totalPages === 0 || page >= totalPages;
}

function getStatusVisuals(status) {
  if (status === "Normal") return { badgeClass: "status-ok", tempClass: "temp-normal" };
  if (status === "Alerta Alta") return { badgeClass: "status-alarm", tempClass: "temp-high" };
  if (status === "Alerta Baja") return { badgeClass: "status-warn", tempClass: "temp-low" };
  return { badgeClass: "status-warn", tempClass: "temp-error" };
}

function formatRangeAndDeviation(rec) {
  const hasMin = typeof rec.min_threshold === "number" && Number.isFinite(rec.min_threshold);
  const hasMax = typeof rec.max_threshold === "number" && Number.isFinite(rec.max_threshold);
  const rangeText = (hasMin || hasMax)
    ? `${hasMin ? rec.min_threshold.toFixed(1) : "--"} °C a ${hasMax ? rec.max_threshold.toFixed(1) : "--"} °C`
    : "Sin umbrales";

  if (typeof rec.temperature !== "number" || !Number.isFinite(rec.temperature)) {
    return `${rangeText} · Lectura inválida`;
  }
  if (hasMax && rec.temperature > rec.max_threshold) {
    const diff = (rec.temperature - rec.max_threshold).toFixed(2);
    return `${rangeText} (+${diff} °C sobre máx)`;
  }
  if (hasMin && rec.temperature < rec.min_threshold) {
    const diff = (rec.min_threshold - rec.temperature).toFixed(2);
    return `${rangeText} (-${diff} °C bajo mín)`;
  }
  return `${rangeText} · En rango`;
}

function renderMeasurementsTable(items) {
  const tbody = document.getElementById("med-table-body");
  tbody.replaceChildren();
  if (!items.length) {
    return tableMessage(tbody, "No hay mediciones registradas para este filtro.", 4);
  }

  items.forEach(rec => {
    const row = document.createElement("tr");
    const visuals = getStatusVisuals(rec.status);

    const dateCell = document.createElement("td");
    const dateObj = new Date(rec.recorded_at);
    dateCell.textContent = Number.isFinite(dateObj.getTime()) ? dateObj.toLocaleString() : "--";

    const tempCell = document.createElement("td");
    tempCell.className = visuals.tempClass;
    tempCell.textContent = typeof rec.temperature === "number" && Number.isFinite(rec.temperature)
      ? `${rec.temperature.toFixed(2)} °C` : "--";

    const statusCell = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = `status-badge ${visuals.badgeClass}`;
    badge.textContent = rec.status || "Desconocido";
    statusCell.appendChild(badge);

    const rangeCell = document.createElement("td");
    rangeCell.textContent = formatRangeAndDeviation(rec);

    row.append(dateCell, tempCell, statusCell, rangeCell);
    tbody.appendChild(row);
  });
}

function renderHistoryChart(points) {
  const canvas = document.getElementById("med-history-chart");
  if (medChartInstance) {
    medChartInstance.destroy();
    medChartInstance = null;
  }

  const ctx = canvas.getContext("2d");
  if (!points.length) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    return;
  }

  const labels = [];
  const temps = [];
  const minLine = [];
  const maxLine = [];

  points.forEach(p => {
    const dt = new Date(p.recorded_at);
    labels.push(Number.isFinite(dt.getTime())
      ? dt.toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
      : "");
    temps.push(typeof p.temperature === "number" ? p.temperature : null);
    minLine.push(typeof p.min_threshold === "number" ? p.min_threshold : null);
    maxLine.push(typeof p.max_threshold === "number" ? p.max_threshold : null);
  });

  const datasets = [
    {
      label: "Temperatura (°C)",
      data: temps,
      borderColor: "#007bff",
      backgroundColor: "rgba(0, 123, 255, 0.12)",
      fill: true,
      tension: 0.25,
      spanGaps: false,
      pointRadius: points.length > 40 ? 0 : 3,
    },
  ];

  if (maxLine.some(v => v !== null)) {
    datasets.push({
      label: "Umbral Máx (°C)",
      data: maxLine,
      borderColor: "#dc3545",
      borderDash: [6, 4],
      borderWidth: 1.5,
      pointRadius: 0,
      fill: false,
    });
  }

  if (minLine.some(v => v !== null)) {
    datasets.push({
      label: "Umbral Mín (°C)",
      data: minLine,
      borderColor: "#f59e0b",
      borderDash: [6, 4],
      borderWidth: 1.5,
      pointRadius: 0,
      fill: false,
    });
  }

  medChartInstance = new Chart(ctx, {
    type: "line",
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { position: "top" } },
      scales: {
        x: { ticks: { maxTicksLimit: 8 } },
        y: { title: { display: true, text: "°C" } },
      },
    },
  });
}

async function exportarMediciones(format) {
  if (!selectedNodeId || !selectedSensorId) {
    showMedError("Seleccione un nodo y un sensor antes de exportar.");
    return;
  }
  const btnId = format === "pdf" ? "med-btn-pdf" : "med-btn-csv";
  const btn = document.getElementById(btnId);
  if (btn.disabled) return;

  const originalText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Generando...";
  showMedError("");

  let downloadUrl;
  try {
    const params = buildMeasurementsParams(false);
    const res = await fetchWithToken(`/api/records/export/${format}?${params}`);
    if (!res.ok) {
      const errData = (res.headers.get("Content-Type") || "").includes("application/json")
        ? await res.json().catch(() => null) : null;
      checkResponse(res, errData);
    }
    const blob = await res.blob();
    downloadUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = downloadUrl;
    const ext = format === "pdf" ? "pdf" : "csv";
    link.download = `historial_${selectedNodeId}_${selectedSensorId}_${new Date().toISOString().slice(0, 10)}.${ext}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } catch (error) {
    showMedError(error.userMessage || `No se pudo descargar el reporte ${format.toUpperCase()}.`);
  } finally {
    if (downloadUrl) URL.revokeObjectURL(downloadUrl);
    btn.textContent = originalText;
    btn.disabled = false;
  }
}
