const getToken = window.getGlobalToken;
const getRole = window.getGlobalRole;
const fetchWithToken = window.fetchWithToken;

// --- Constantes ---
const POLL_MS = 5000;
let pollTimer = null;
let pollInFlight = false;
let pollRequest = null;
let dashboardLoad = null;
let pollingListenersReady = false;
let soundSystemReady = false;
let fullscreenControlsReady = false;
let graphRequestId = 0;
const contenedor = document.getElementById("contenedor");
const tarjetas = {};
const estadoNodos = {};

// Modales
const graphModalBackdrop = document.getElementById("graph-modal-backdrop");
const graphModal = document.getElementById("graph-modal");
const chartCanvas = document.getElementById("history-chart");
const configModal = document.getElementById("config-modal");
const configBackdrop = document.getElementById("config-modal-backdrop");

let historyChartInstance = null;

// --- AUDIO SYSTEM ---
let audioCtx = null;
let isSoundEnabled = false;
let alarmInterval = null;
let activeAlarms = 0; // Contador de alarmas activas

async function iniciarDashboard() {
  setupSoundSystem();
  setupConfigModalListeners();
  setupFullscreenControls();
  const closeGraphBtn = document.getElementById("graph-modal-close-btn");
  if (closeGraphBtn) closeGraphBtn.onclick = cerrarModalGrafico;
  if (graphModalBackdrop) graphModalBackdrop.onclick = cerrarModalGrafico;
  return recargarDashboard();
}

function nodoActivo(nodo) {
  if (nodo.is_active === false) return false;
  if (nodo.status) return nodo.status === "active";
  return nodo.estado == null ? nodo.area !== "Pendiente" : nodo.estado === "ACTIVE";
}

function renderizarDashboard({ configNodos, estadoMap }) {
  const locationSelect = document.getElementById("location-select");
  const selectedArea = locationSelect?.value;
  const nodosActivos = configNodos.filter(nodoActivo);
  const allCards = [];

  if (contenedor) contenedor.replaceChildren();
  Object.keys(tarjetas).forEach(key => delete tarjetas[key]);
  Object.keys(estadoNodos).forEach(key => delete estadoNodos[key]);
  activeAlarms = 0;
  stopAlarmLoop();

  if (locationSelect) {
    const areas = new Set(nodosActivos.map(nodo => nodo.area).filter(Boolean));
    locationSelect.replaceChildren();
    if (areas.size === 0) locationSelect.add(new Option("Sin áreas", ""));
    else areas.forEach(area => locationSelect.add(new Option(area, area)));
    if (areas.has(selectedArea)) locationSelect.value = selectedArea;
    locationSelect.onchange = () => filtrarTarjetasVisibles(allCards);
  }

  nodosActivos.forEach(nodo => {
    const subUbicacion = [nodo.piso, nodo.direccion].filter(Boolean).join(" - ");
    const detalleNodo = { subUbicacion, nodeId: nodo.id };
    nodo.sensores.forEach(sensorConfig => {
      if (!sensorConfig.visible) return;
      const estadoSensor = {
        conectado: false, valor: null, bateria: nodo.bateria,
        ...estadoMap[sensorConfig.id],
        unidad: sensorConfig.unidad,
        tipo: sensorConfig.tipo
      };
      estadoSensor.bateria = estadoSensor.bateria ?? nodo.bateria;
      const card = crearTarjeta(sensorConfig, estadoSensor, nodo.area, detalleNodo);
      if (contenedor) contenedor.appendChild(card);
      allCards.push(card);
    });
  });
  filtrarTarjetasVisibles(allCards);
}

function recargarDashboard() {
  if (dashboardLoad) return dashboardLoad;
  clearInterval(pollTimer);
  pollTimer = null;
  dashboardLoad = (async () => {
    await pollRequest;
    pollInFlight = true;
    let loaded = false;
    try {
      const data = await cargarConfiguracionDesdeAPI();
      renderizarDashboard(data);
      setSystemStatus(true);
      loaded = true;
    } catch (error) {
      console.error("No se pudo cargar el dashboard:", error);
      setSystemStatus(false);
    } finally {
      pollInFlight = false;
      dashboardLoad = null;
      if (loaded) iniciarPollingEstado();
    }
  })();
  return dashboardLoad;
}

function iniciarPollingEstado() {
  clearInterval(pollTimer);
  actualizarEstadosDesdeAPI();
  pollTimer = setInterval(actualizarEstadosDesdeAPI, POLL_MS);
  if (!pollingListenersReady) {
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && !dashboardLoad) actualizarEstadosDesdeAPI();
    });
    pollingListenersReady = true;
  }
}

function actualizarEstadosDesdeAPI() {
  if (pollInFlight || dashboardLoad) return pollRequest;
  pollInFlight = true;
  pollRequest = (async () => {
    try {
      const res = await fetchWithToken("/api/sensores/estado-actual");
      if (!res.ok) throw new Error(`Estado de sensores: HTTP ${res.status}`);
      const estados = await res.json();
      if (!Array.isArray(estados)) throw new Error("Respuesta de estados inválida");
      estados.forEach(e => {
        const id = `card-${e.id}`;
        const estado = estadoNodos[id];
        if (!estado) return;
        Object.assign(estado, {
          valor: e.valor,
          bateria: e.bateria,
          conectado: e.conectado,
          status: e.status || "OK",
          alarmState: e.alarm_state || "NORMAL",
          hasAlarmState: typeof e.alarm_state === "string" && e.alarm_state.length > 0,
          lastSeen: e.last_seen || null
        });
        actualizarTarjeta(id, estado);
      });
      setSystemStatus(true);
      pulseHeartbeat();
    } catch (error) {
      console.error("No se pudo actualizar el estado de sensores:", error);
      setSystemStatus(false);
    } finally {
      pollInFlight = false;
      pollRequest = null;
    }
  })();
  return pollRequest;
}

// --- GESTIÓN DE SONIDO ---
function setupSoundSystem() {
  const btn = document.getElementById("btn-sound-toggle");
  if (!btn || soundSystemReady) return;
  soundSystemReady = true;

  btn.addEventListener("click", () => {
    isSoundEnabled = !isSoundEnabled;
    if (isSoundEnabled) {
      // Necesario para desbloquear audio en navegadores
      if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === 'suspended') audioCtx.resume();

      // Prueba de sonido (beep corto)
      beep(0.1, 880, "sine");

      btn.textContent = "Sonido ON";
      btn.classList.add("sound-on");
      btn.classList.remove("sound-off");
      checkGlobalAlarmState();
    } else {
      stopAlarmLoop();
      btn.textContent = "Sonido OFF";
      btn.classList.remove("sound-on");
      btn.classList.add("sound-off");
    }
  });
}

function beep(duration, frequency, type) {
  if (!isSoundEnabled || !audioCtx) return;
  const osc = audioCtx.createOscillator();
  const gainNode = audioCtx.createGain();

  osc.type = type;
  osc.frequency.value = frequency;
  osc.connect(gainNode);
  gainNode.connect(audioCtx.destination);

  osc.start();
  gainNode.gain.exponentialRampToValueAtTime(0.00001, audioCtx.currentTime + duration);
  osc.stop(audioCtx.currentTime + duration);
}

function checkGlobalAlarmState() {
  // Si hay al menos una alarma activa, iniciamos el loop de sonido
  if (activeAlarms > 0) {
    if (!alarmInterval && isSoundEnabled) {
      // Loop: Beep-Beep cada segundo
      const btn = document.getElementById("btn-sound-toggle");
      if (btn) btn.classList.add("sound-active"); // Efecto visual botón

      alarmInterval = setInterval(() => {
        beep(0.2, 1000, "square"); // Tono agudo
        setTimeout(() => beep(0.2, 1000, "square"), 300); // Doble beep
      }, 2000);
    }
  } else {
    stopAlarmLoop();
  }
}

function stopAlarmLoop() {
  if (alarmInterval) {
    clearInterval(alarmInterval);
    alarmInterval = null;
  }
  const btn = document.getElementById("btn-sound-toggle");
  if (btn) btn.classList.remove("sound-active");
}

// --- INDICADOR VISUAL (HEARTBEAT) ---
function setSystemStatus(isOnline) {
  const el = document.getElementById("system-heartbeat");
  if (!el) return;
  el.style.color = isOnline ? "#28a745" : "#dc3545";
  const indicator = document.createElement("span");
  if (isOnline) {
    indicator.className = "pulse-dot";
    indicator.textContent = "●";
  }
  el.replaceChildren(indicator, document.createTextNode(isOnline ? " Sistema Online" : " Desconectado"));
}

function pulseHeartbeat() {
  const dot = document.querySelector(".pulse-dot");
  if (dot) {
    dot.style.transform = "scale(1.5)";
    setTimeout(() => dot.style.transform = "scale(1)", 200);
  }
}

// --- CREAR TARJETA ---
function crearTarjeta(sensorConfig, estadoSensor, areaGlobal, detalleNodo) {
  const cardId = `card-${sensorConfig.id}`;
  const userRole = getRole();

  const card = document.createElement("div");
  card.className = "status-card";
  card.id = cardId;
  card.setAttribute("data-location", areaGlobal);
  card.setAttribute("data-visible", sensorConfig.visible);

  // Header
  const h2 = document.createElement("h2");
  h2.textContent = sensorConfig.nombre_tarjeta;

  // Ubicación
  const subTitle = document.createElement("div");
  subTitle.className = "card-sublocation";
  subTitle.style.fontSize = "0.75rem";
  subTitle.style.color = "#666";
  subTitle.style.padding = "0 20px 5px 20px";
  subTitle.style.borderBottom = "1px solid #eee";
  if (detalleNodo && typeof detalleNodo === "object") {
    if (detalleNodo.subUbicacion) {
      subTitle.appendChild(document.createTextNode(`${detalleNodo.subUbicacion} `));
    }
    const idSmall = document.createElement("small");
    idSmall.style.opacity = "0.7";
    idSmall.textContent = `[${detalleNodo.nodeId}]`;
    subTitle.appendChild(idSmall);
  } else {
    subTitle.textContent = detalleNodo || "";
  }

  const valorEl = document.createElement("div");
  valorEl.className = "valor";
  valorEl.id = `dato-${sensorConfig.id}`;

  const infoEl = document.createElement("div");
  infoEl.className = "info";

  // Botón Config (Supervisor)
  if (['Admin', 'Supervisor'].includes(userRole)) {
    const configBtn = document.createElement("button");
    configBtn.className = "card-config-btn";
    configBtn.textContent = "⚙️";
    configBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      abrirModalConfiguracion(sensorConfig);
    });
    card.appendChild(configBtn);
  }

  card.append(h2, subTitle, valorEl, infoEl);
  card.addEventListener("click", () => abrirModalGrafico(sensorConfig.id, sensorConfig.nombre_tarjeta));

  tarjetas[cardId] = { card, valorEl, infoEl };

  estadoNodos[cardId] = {
    titulo: sensorConfig.nombre_tarjeta,
    limAlto: parseFloat(sensorConfig.limite_alto),
    limBajo: parseFloat(sensorConfig.limite_bajo),
    conectado: estadoSensor.conectado,
    valor: estadoSensor.valor,
    bateria: estadoSensor.bateria,
    status: estadoSensor.status || "OK",
    alarmState: estadoSensor.alarm_state || "NORMAL",
    hasAlarmState: typeof estadoSensor.alarm_state === "string" && estadoSensor.alarm_state.length > 0,
    lastSeen: estadoSensor.last_seen || null,
    unidad: estadoSensor.unidad,
    isAlarm: false // Estado local de alarma
  };

  actualizarTarjeta(cardId, estadoNodos[cardId]);
  return card;
}

function renderCardInfo(infoEl, estado, suffixText, limitsText = null) {
  const bateria = Number(estado.bateria);
  const tieneBateria = estado.bateria != null && estado.bateria !== "" && Number.isFinite(bateria);
  const bateriaIcono = tieneBateria ? (bateria > 20 ? '🔋' : '🪫') : '';

  const battSpan = document.createElement("span");
  battSpan.className = "card-battery-info";
  battSpan.textContent = `${estado.bateria ?? "--"}% ${bateriaIcono}`;

  const nodes = [battSpan, document.createTextNode(" | ")];
  if (limitsText) {
    const small = document.createElement("small");
    small.textContent = limitsText;
    nodes.push(small);
  } else {
    nodes.push(document.createTextNode(suffixText));
  }
  infoEl.replaceChildren(...nodes);
}

// --- ACTUALIZAR UI (Con Lógica de Alarma Sonora) ---
function actualizarTarjeta(id, estado) {
  if (!tarjetas[id]) return;
  const { card, valorEl, infoEl } = tarjetas[id];
  card.classList.remove("estado-ok", "estado-alarma", "estado-aviso");

  const unidad = estado.unidad || "";

  if (estado.status && estado.status !== "OK") {
    const mensajes = {
      SENSOR_DISCONNECTED: "Sensor desconectado",
      INVALID_READING: "Lectura inválida",
      CRC_ERROR: "Error de sensor"
    };
    card.classList.add("estado-aviso");
    valorEl.textContent = mensajes[estado.status] || "Error de sensor";
    renderCardInfo(infoEl, estado, "Lectura no válida");
    updateAlarmState(id, false);
    return;
  }

  if (!estado.conectado) {
    card.classList.add("estado-aviso");
    valorEl.textContent = "Desconectado";
    renderCardInfo(infoEl, estado, "Sin Conexión");
    updateAlarmState(id, false);
    return;
  }

  const valor = Number(estado.valor);
  if (estado.valor == null || estado.valor === "" || !Number.isFinite(valor)) {
    card.classList.add("estado-aviso");
    valorEl.textContent = "---";
    renderCardInfo(infoEl, estado, "Esperando...");
    updateAlarmState(id, false);
    return;
  }

  const hasAlarmState = estado.hasAlarmState ?? (estado.alarmState != null);
  const hayAlarma = hasAlarmState
    ? ["ALARMA_ALTA", "ALARMA_BAJA", "ALTA", "BAJA"].includes(estado.alarmState)
    : valor > estado.limAlto || valor < estado.limBajo;

  if (!unidad) {
    valorEl.textContent = valor > 0.5 ? "ABIERTA / ON" : "CERRADA / OFF";
    renderCardInfo(infoEl, estado, "Digital");
  } else {
    valorEl.textContent = `${valor.toFixed(1)} ${unidad}`;
    renderCardInfo(infoEl, estado, "", `H:${estado.limAlto} / L:${estado.limBajo}`);
  }
  card.classList.add(hayAlarma ? "estado-alarma" : "estado-ok");
  updateAlarmState(id, hayAlarma);
}

function updateAlarmState(id, isAlarming) {
  const estado = estadoNodos[id];
  if (estado && estado.isAlarm !== isAlarming) {
    estado.isAlarm = isAlarming;
    if (isAlarming) activeAlarms++;
    else activeAlarms = Math.max(0, activeAlarms - 1);

    checkGlobalAlarmState(); // Encender/Apagar sonido según el contador
  }
}

// --- MODALES (Config, Graficos) ---
function abrirModalConfiguracion(sensorConfig) {
  // Llenar datos
  document.getElementById("config-modal-title").textContent = `Ajustar: ${sensorConfig.nombre_tarjeta}`;
  document.getElementById("config-sensor-id").value = sensorConfig.id;
  document.getElementById("config-lim-alto").value = sensorConfig.limite_alto;
  document.getElementById("config-lim-bajo").value = sensorConfig.limite_bajo;
  document.getElementById("config-visible").checked = sensorConfig.visible;
  const delayInput = document.getElementById("config-alarm-delay");
  const hysteresisInput = document.getElementById("config-hysteresis");
  if (delayInput) delayInput.value = sensorConfig.alarm_delay_seconds ?? 300;
  if (hysteresisInput) hysteresisInput.value = sensorConfig.hysteresis ?? 0.5;

  // Mostrar
  configModal.classList.remove("hidden");
  configBackdrop.classList.remove("hidden");
}

function cerrarModalConfig() {
  configModal.classList.add("hidden");
  configBackdrop.classList.add("hidden");
}

function setupConfigModalListeners() {
  const btnClose = document.getElementById("config-modal-close-btn");
  const btnCancel = document.getElementById("config-modal-cancel-btn");
  const btnSave = document.getElementById("config-modal-save-btn");

  // Listeners para cerrar
  if (btnClose) btnClose.onclick = cerrarModalConfig;
  if (btnCancel) btnCancel.onclick = cerrarModalConfig;

  if (btnSave) {
    btnSave.onclick = async () => {
      if (btnSave.disabled) return;
      const id = document.getElementById("config-sensor-id").value;
      const limAlto = parseFloat(document.getElementById("config-lim-alto").value);
      const limBajo = parseFloat(document.getElementById("config-lim-bajo").value);
      const payload = {
        limite_alto: limAlto,
        limite_bajo: limBajo,
        visible: document.getElementById("config-visible").checked
      };
      if (!Number.isFinite(limAlto) || !Number.isFinite(limBajo)) {
        alert("Por favor ingrese valores numéricos válidos.");
        return;
      }
      const delayInput = document.getElementById("config-alarm-delay");
      const hysteresisInput = document.getElementById("config-hysteresis");
      if (delayInput) {
        const delay = Number(delayInput.value);
        if (delayInput.value.trim() === "" || !Number.isInteger(delay) || delay < 0) {
          alert("La demora debe ser un entero mayor o igual a cero.");
          return;
        }
        payload.alarm_delay_seconds = delay;
      }
      if (hysteresisInput) {
        const hysteresis = Number(hysteresisInput.value);
        if (hysteresisInput.value.trim() === "" || !Number.isFinite(hysteresis) || hysteresis < 0) {
          alert("La histéresis debe ser un número mayor o igual a cero.");
          return;
        }
        payload.hysteresis = hysteresis;
      }
      const originalText = btnSave.textContent;
      btnSave.textContent = "Guardando...";
      btnSave.disabled = true;
      try {
        const response = await fetchWithToken(`/api/sensor/config/${encodeURIComponent(id)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        if (!response.ok) throw new Error(`Configuración de sensor: HTTP ${response.status}`);
        alert("Cambios guardados correctamente.");
        cerrarModalConfig();
        await recargarDashboard();
      } catch (error) {
        console.error("No se pudo guardar la configuración:", error);
        alert("Error: " + error.message);
      } finally {
        btnSave.textContent = originalText;
        btnSave.disabled = false;
      }
    };
  }
}

async function abrirModalGrafico(sensorId, titulo) {
  if (!estadoNodos[`card-${sensorId}`]) return;

  const requestId = ++graphRequestId;

  graphModal.classList.remove("hidden");
  if (graphModalBackdrop) graphModalBackdrop.classList.remove("hidden");
  document.getElementById("graph-modal-title").textContent = `Histórico (1h) - ${titulo}`;

  if (historyChartInstance) { historyChartInstance.destroy(); historyChartInstance = null; }

  const ctx = chartCanvas.getContext("2d");
  ctx.clearRect(0, 0, chartCanvas.width, chartCanvas.height);
  ctx.font = "16px sans-serif";
  ctx.fillStyle = "#666";
  ctx.textAlign = "center";
  ctx.fillText("Cargando...", chartCanvas.width / 2, chartCanvas.height / 2);

  let historial;
  try {
    const res = await fetchWithToken(`/api/sensor/${encodeURIComponent(sensorId)}/historial`);
    if (!res.ok) throw new Error(`Historial: HTTP ${res.status}`);
    historial = await res.json();
    if (!Array.isArray(historial)) throw new Error("Respuesta de historial inválida");
  } catch (error) {
    if (requestId !== graphRequestId) return;
    console.error("No se pudo cargar el historial:", error);
    ctx.clearRect(0, 0, chartCanvas.width, chartCanvas.height);
    ctx.fillStyle = "#dc3545";
    ctx.fillText("Error al cargar el historial", chartCanvas.width / 2, chartCanvas.height / 2);
    return;
  }
  if (requestId !== graphRequestId || !estadoNodos[`card-${sensorId}`]) return;

  const labels = [], dataPoints = [];
  historial.forEach(p => {
    labels.push(new Date(p.ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
    dataPoints.push(p.valor);
  });

  const estado = estadoNodos[`card-${sensorId}`];

  historyChartInstance = new Chart(ctx, {
    type: "line",
    data: {
      labels: labels,
      datasets: [
        {
          label: titulo,
          data: dataPoints,
          borderColor: "#007bff",
          backgroundColor: "rgba(0,123,255,0.1)",
          fill: true,
          tension: 0.3,
          pointRadius: dataPoints.length > 20 ? 0 : 3
        },
        { label: 'Máx', data: Array(labels.length).fill(estado.limAlto), borderColor: "red", borderDash: [5, 5], pointRadius: 0, borderWidth: 1 },
        { label: 'Mín', data: Array(labels.length).fill(estado.limBajo), borderColor: "red", borderDash: [5, 5], pointRadius: 0, borderWidth: 1 }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        y: { suggestedMin: estado.limBajo - 5, suggestedMax: estado.limAlto + 5 }
      }
    }
  });
}

function cerrarModalGrafico() {
  graphRequestId++;
  if (graphModalBackdrop) graphModalBackdrop.classList.add("hidden");
  graphModal.classList.add("hidden");
  if (historyChartInstance) { historyChartInstance.destroy(); historyChartInstance = null; }
}

// --- UTILS ---
async function cargarConfiguracionDesdeAPI() {
  try {
    const [cRes, eRes] = await Promise.all([
      fetchWithToken("/api/nodes?status=active"),
      fetchWithToken("/api/sensores/estado-actual")
    ]);
    if (!cRes.ok) throw new Error(`Configuración de nodos: HTTP ${cRes.status}`);
    if (!eRes.ok) throw new Error(`Estado de sensores: HTTP ${eRes.status}`);
    const [configNodos, estados] = await Promise.all([cRes.json(), eRes.json()]);
    if (!Array.isArray(configNodos) || !Array.isArray(estados)) throw new Error("Respuesta de dashboard inválida");
    const estadoMap = Object.fromEntries(estados.map(e => [e.id, e]));
    setSystemStatus(true);
    return { configNodos, estadoMap };
  } catch (error) {
    setSystemStatus(false);
    throw error;
  }
}

function filtrarTarjetasVisibles(allCards) {
  const sel = document.getElementById("location-select");
  if (!sel) return;
  const val = sel.value;
  allCards.forEach(c => {
    const loc = c.getAttribute("data-location");
    if (c.getAttribute("data-visible") === 'true' && (!val || loc === val)) c.classList.remove("hidden");
    else c.classList.add("hidden");
  });
}

function setupFullscreenControls() {
  const fullscreenBtn = document.getElementById("fullscreen-btn");
  if (!fullscreenBtn || fullscreenControlsReady) return;
  fullscreenControlsReady = true;

  function toggleFullscreen() {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch(err => console.warn("Error:", err));
    } else {
      document.exitFullscreen();
    }
  }

  fullscreenBtn.onclick = toggleFullscreen;

  document.addEventListener("dblclick", (e) => {
    if (document.fullscreenElement && !e.target.closest(".status-card")) {
      document.exitFullscreen();
    }
  });

  document.addEventListener("fullscreenchange", () => {
    if (document.fullscreenElement) {
      fullscreenBtn.textContent = "Salir Pantalla Completa";
      document.body.classList.add("fullscreen-mode");
    } else {
      fullscreenBtn.textContent = "Pantalla Completa";
      document.body.classList.remove("fullscreen-mode");
    }
  });
}

document.addEventListener("DOMContentLoaded", iniciarDashboard);