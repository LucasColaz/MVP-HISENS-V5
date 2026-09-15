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
  cell.textContent = message;
  row.appendChild(cell);
  tbody.replaceChildren(row);
}

let currentTab = 'alarmas';

document.addEventListener("DOMContentLoaded", () => {

    const today = new Date();
    const lastWeek = new Date();
    lastWeek.setDate(today.getDate() - 7);
    
    document.getElementById("filter-date-to").valueAsDate = today;
    document.getElementById("filter-date-from").valueAsDate = lastWeek;

    document.querySelectorAll(".tab-btn").forEach(btn => {
        btn.addEventListener("click", (e) => {

            document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
            e.target.classList.add("active");

            currentTab = e.target.dataset.tab;
            updateUIForTab();
            cargarRegistros();
        });
    });

    document.getElementById("btn-search").addEventListener("click", cargarRegistros);
    document.getElementById("btn-export").addEventListener("click", exportarCSV);

    updateUIForTab();
    cargarRegistros();
});

function updateUIForTab() {
    const label = document.getElementById("dynamic-filter-label");
    const input = document.getElementById("filter-dynamic");
    const headers = document.getElementById("table-headers");

    input.value = "";

    if (currentTab === 'alarmas' || currentTab === 'conexiones') {
        label.textContent = "ID Sensor (Opcional):";
        input.placeholder = "Ej: LAB-T1";
        headers.innerHTML = `<th>Fecha/Hora</th><th>Tipo</th><th>Sensor</th><th>Detalle</th>`;
    } else if (currentTab === 'auditoria') {
        label.textContent = "Usuario (Opcional):";
        input.placeholder = "Ej: admin";
        headers.innerHTML = `<th>Fecha/Hora</th><th>Acción</th><th>Usuario</th><th>Detalle</th>`;
    } else if (currentTab === 'accesos') {
        label.textContent = "Usuario (Opcional):";
        input.placeholder = "Ej: admin";
        headers.innerHTML = `<th>Fecha/Hora</th><th>Resultado</th><th>Usuario</th><th>IP / Detalle</th>`;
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
