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

  const tabLinks = document.querySelectorAll(".tab-link");
  const tabPanes = document.querySelectorAll(".tab-pane");

  const filterForm = document.getElementById("alarm-filter-form");
  const filterDesde = document.getElementById("filter-desde");
  const filterHasta = document.getElementById("filter-hasta");
  const filterSensor = document.getElementById("filter-sensor");

  const tbodies = {
    "tab-alarmas": document.getElementById("alarmas-table-body"),
    "tab-conexiones": document.getElementById("conexiones-table-body"),
  };

  const endpoints = {
    "tab-alarmas": "/api/logs/alarmas",
    "tab-conexiones": "/api/logs/conexiones",
  };

  async function cargarLogs(tabId) {
    const endpoint = endpoints[tabId];
    const tbody = tbodies[tabId];
    if (!endpoint || !tbody) return;

    tableMessage(tbody, "Cargando datos...");

    try {

      const params = new URLSearchParams();
      if (filterDesde.value) params.append('desde', filterDesde.value);
      if (filterHasta.value) params.append('hasta', filterHasta.value);
      if (filterSensor.value && filterSensor.value !== 'todos') {
          params.append('sensor_id', filterSensor.value);
      }

      const url = `${endpoint}?${params.toString()}`;
      const response = await fetchWithToken(url);
      
      checkResponse(response);
      const logs = await response.json();
      if (!Array.isArray(logs)) throw new Error("Respuesta inválida");
      
      renderTablaEventos(tbody, logs);

    } catch (error) {
      tableMessage(tbody, error.userMessage || "No se pudieron cargar los eventos. Intente nuevamente.");
    }
  }

  async function popularFiltroSensores() {
      try {
          const response = await fetchWithToken(`/api/nodos/all`);
          checkResponse(response);
          const nodos = await response.json();
          filterSensor.replaceChildren(new Option("Todos los Sensores", "todos"));
          const sensores = nodos.filter(n => nodeState(n) === "ACTIVE").flatMap(n => n.sensores || []);
          sensores.sort((a, b) => (a.nombre_tarjeta || a.id).localeCompare(b.nombre_tarjeta || b.id));
          sensores.forEach(sensor => filterSensor.appendChild(
            new Option(`${sensor.nombre_tarjeta} (${sensor.id})`, sensor.id)));

      } catch (e) { console.error("Error cargando sensores para filtro", e); }
  }


  tabLinks.forEach(link => {
    link.addEventListener("click", () => {
      const tabId = link.getAttribute("data-tab");

      tabLinks.forEach(item => item.classList.remove("active"));
      tabPanes.forEach(pane => pane.classList.remove("active"));

      link.classList.add("active");
      document.getElementById(tabId).classList.add("active");

      cargarLogs(tabId);
    });
  });

  if (filterForm) {
      filterForm.addEventListener("submit", (e) => {
          e.preventDefault(); // Evitar recarga de página
          const activeTab = document.querySelector(".tab-link.active").getAttribute("data-tab");
          cargarLogs(activeTab);
      });
  }

  popularFiltroSensores();
  cargarLogs("tab-alarmas");


  const exportBtn = document.getElementById("export-btn");

  if (exportBtn) {
      exportBtn.addEventListener("click", () => {

          const activeTabId = document.querySelector(".tab-link.active").getAttribute("data-tab");
          let tipoReporte = "alarmas"; // Por defecto
          
          if (activeTabId === "tab-conexiones") tipoReporte = "conexiones";

          const params = new URLSearchParams();
          if (filterDesde.value) params.append('desde', filterDesde.value);
          if (filterHasta.value) params.append('hasta', filterHasta.value);
          if (filterSensor.value && filterSensor.value !== 'todos') {
              params.append('sensor_id', filterSensor.value);
          }



          
          descargarCSV(tipoReporte, params);
      });
  }

  async function descargarCSV(tipo, params) {
    const btn = document.getElementById("export-btn");
    if (btn.disabled) return;
    const originalText = btn.textContent;
    btn.textContent = "Generando...";
    btn.disabled = true;
    let downloadUrl;
    try {
      const response = await fetchWithToken(`/api/exportar/${tipo}?${params}`);
      checkResponse(response);
      downloadUrl = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = downloadUrl;
      link.download = `reporte_${tipo}_${new Date().toISOString().slice(0, 10)}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
    } catch (error) {
      tableMessage(tbodies[document.querySelector(".tab-link.active").dataset.tab],
        error.userMessage || "No se pudo descargar el reporte.");
    } finally {
      if (downloadUrl) URL.revokeObjectURL(downloadUrl);
      btn.textContent = originalText;
      btn.disabled = false;
    }
  }
});

function renderTablaEventos(tbody, logs) {
  tbody.replaceChildren();
  if (!logs.length) {
    tableMessage(tbody, "No se encontraron eventos con estos filtros.");
    return;
  }
  logs.forEach(log => {
    const row = document.createElement("tr");
    const date = new Date(log.ts);
    const values = [log.ts && Number.isFinite(date.getTime()) ? date.toLocaleString() : "Fecha no disponible", log.id_sensor || "-", log.tipo_evento || "-", log.detalle || ""];
    values.forEach((value, index) => {
      const cell = document.createElement("td");
      if (index === 2) {
        const badge = document.createElement("span");
        const badgeClass = ["ALARMA_ALTA", "ALARMA_BAJA"].includes(log.tipo_evento) ? "status-alarm"
          : log.tipo_evento === "DESCONECTADO" ? "status-warn" : "status-ok";
        badge.className = `status-badge ${badgeClass}`;
        badge.textContent = value;
        cell.appendChild(badge);
      } else cell.textContent = value;
      row.appendChild(cell);
    });
    tbody.appendChild(row);
  });
}
