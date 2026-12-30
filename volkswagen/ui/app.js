const fields = {
  coolant_c: ["coolant", (v) => `${Math.round(v)} °C`],
  throttle_pct: ["throttle", (v) => `${v.toFixed(1)} %`],
  intake_c: ["intake", (v) => `${Math.round(v)} °C`],
  fuel_pct: ["fuel", (v) => `${Math.round(v)} %`],
  voltage_v: ["voltage", (v) => `${v.toFixed(2)} V`],
  engine_load: ["load", (v) => `${Math.round(v)} %`],
  map_kpa: ["map", (v) => `${Math.round(v)} kPa`],
  maf_gps: ["maf", (v) => `${v.toFixed(2)} g/s`],
};

function pidValue(pids, name) {
  const item = pids && pids[name];
  return item && item.value !== undefined && item.value !== null ? item.value : null;
}

function setNeedle(id, ratio) {
  const needle = document.getElementById(id);
  const angle = Math.PI * (1 - Math.max(0, Math.min(1, ratio)));
  const x = 100 + Math.cos(angle) * 70;
  const y = 110 - Math.sin(angle) * 70;
  needle.setAttribute("x2", x.toFixed(1));
  needle.setAttribute("y2", y.toFixed(1));
}

function setArc(id, ratio) {
  const arc = document.getElementById(id);
  const clamped = Math.max(0, Math.min(1, ratio));
  arc.style.strokeDasharray = `${clamped * 251} 251`;
}

function renderList(id, codes) {
  const list = document.getElementById(id);
  list.innerHTML = "";
  if (!codes || !codes.length) {
    const item = document.createElement("li");
    item.className = "muted";
    item.textContent = "none";
    list.appendChild(item);
    return;
  }
  for (const code of codes) {
    const item = document.createElement("li");
    item.textContent = code;
    list.appendChild(item);
  }
}

function drawHistory(history) {
  const canvas = document.getElementById("history");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const values = (history || []).map((point) => point.rpm).filter((value) => value != null);
  if (values.length < 2) return;
  const min = Math.min(...values, 600);
  const max = Math.max(...values, 1200);
  ctx.strokeStyle = "#4cc3ff";
  ctx.lineWidth = 2;
  ctx.beginPath();
  values.forEach((value, index) => {
    const x = (index / (values.length - 1)) * canvas.width;
    const y = canvas.height - ((value - min) / (max - min || 1)) * (canvas.height - 8) - 4;
    if (index === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function render(state) {
  const pill = document.getElementById("status-pill");
  pill.textContent = state.status || "unknown";
  pill.className = `pill ${state.status || ""}`;
  const source = [state.source, state.product, state.error].filter(Boolean).join(" · ");
  document.getElementById("source-line").textContent = source || "Waiting for data…";

  const pids = state.pids || {};
  const rpm = pidValue(pids, "rpm");
  const speed = pidValue(pids, "speed_kph");
  document.getElementById("rpm-value").textContent = rpm == null ? "—" : Math.round(rpm);
  document.getElementById("speed-value").textContent = speed == null ? "—" : Math.round(speed);
  setNeedle("rpm-needle", (rpm || 0) / 7000);
  setNeedle("speed-needle", (speed || 0) / 240);
  setArc("rpm-arc", (rpm || 0) / 7000);
  setArc("speed-arc", (speed || 0) / 240);

  for (const [name, [id, format]] of Object.entries(fields)) {
    const value = pidValue(pids, name);
    document.getElementById(id).textContent = value == null ? "—" : format(value);
  }

  const dtcs = state.dtcs || {};
  renderList("stored-dtcs", dtcs.stored);
  renderList("pending-dtcs", dtcs.pending);
  const monitor = pids.monitor_status && pids.monitor_status.value;
  document.getElementById("mil-line").textContent = monitor
    ? `MIL ${monitor.mil ? "ON" : "off"} · ${monitor.dtc_count} stored count`
    : "MIL status unknown";
  document.getElementById("supported").textContent = (state.supported || []).length
    ? state.supported.map((pid) => pid.toString(16).toUpperCase().padStart(2, "0")).join("  ")
    : "No supported-PID bitmap yet";
  drawHistory(state.history);
}

function connect() {
  const stream = new EventSource("/api/stream");
  stream.onmessage = (event) => render(JSON.parse(event.data));
  stream.onerror = () => {
    document.getElementById("status-pill").textContent = "reconnecting";
  };
}

connect();
fetch("/api/live").then((response) => response.json()).then(render).catch(() => {});
