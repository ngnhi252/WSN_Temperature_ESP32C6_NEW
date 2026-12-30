/* WSN Temperature Realtime Dashboard Frontend (Zero-dependency Canvas + SVG + WebSocket) */

(() => {
  const state = {
    topology: [],
    nodesById: new Map(),
    pdr: [],
    events: [],
    portsStatus: { readers: {}, saved: {} },
    portChoice: {}, // lựa chọn trên web chưa bấm Kết nối: { GW: "COM12", ... }
    serial: { state: "disconnected", port: null, baud: 115200, error: null }, // = readers.GW
    simulator: { enabled: false, interval_s: 3 },
    measure: { active: null, last: null },
    blynk: { enabled: false, has_token: false, state: "disabled", push_ok: 0, push_err: 0, pin_docs: [] },
    ports: [],
    sessionId: "",
    selectedNodeId: null, // null = all nodes
    rangeMinutes: 60,
    sessionOnly: false,
    runConfig: null, // { period_s, sleep, pending: [id] } do gateway báo
    historyPoints: [],
    ws: null,
    wsConnected: false,
    hoverPoint: null,
    activePulses: [], // { path: [id...], startedAt }
  };

  // Fixed clean tree coordinates for SVG viewBox 560x360
  const TOPO_POS = {
    0: { x: 280, y: 48 },   // GW
    3: { x: 280, y: 142 },  // N
    1: { x: 150, y: 232 },  // N1
    2: { x: 410, y: 232 },  // N2
    5: { x: 150, y: 318 },  // N1.1
    6: { x: 410, y: 318 },  // N2.1
  };

  // DOM refs
  const el = {
    wsDot: document.getElementById("wsDot"),
    wsStatusText: document.getElementById("wsStatusText"),
    sessionId: document.getElementById("sessionId"),
    portRows: document.getElementById("portRows"),
    btnPortsConnect: document.getElementById("btnPortsConnect"),
    btnPortsDisconnect: document.getElementById("btnPortsDisconnect"),
    portsMsg: document.getElementById("portsMsg"),
    mTest: document.getElementById("mTest"),
    mScenario: document.getElementById("mScenario"),
    mDistance: document.getElementById("mDistance"),
    mNodes: document.getElementById("mNodes"),
    cPeriod: document.getElementById("cPeriod"),
    cSleep: document.getElementById("cSleep"),
    btnConfigApply: document.getElementById("btnConfigApply"),
    configState: document.getElementById("configState"),
    configMsg: document.getElementById("configMsg"),
    btnMeasureStart: document.getElementById("btnMeasureStart"),
    btnMeasureStop: document.getElementById("btnMeasureStop"),
    measureMsg: document.getElementById("measureMsg"),
    measureLive: document.getElementById("measureLive"),
    measureResult: document.getElementById("measureResult"),
    t6Box: document.getElementById("t6Box"),
    t6Relay: document.getElementById("t6Relay"),
    btnT6Cut: document.getElementById("btnT6Cut"),
    btnT6Plug: document.getElementById("btnT6Plug"),
    t6Msg: document.getElementById("t6Msg"),
    t6Table: document.getElementById("t6Table"),
    sessionsBody: document.getElementById("sessionsBody"),
    logsDir: document.getElementById("logsDir"),
    btnRefreshPorts: document.getElementById("btnRefreshPorts"),
    btnSimToggle: document.getElementById("btnSimToggle"),
    btnResetSession: document.getElementById("btnResetSession"),
    serialBanner: document.getElementById("serialBanner"),
    kpiOnline: document.getElementById("kpiOnline"),
    kpiGatewayState: document.getElementById("kpiGatewayState"),
    kpiAlarmCard: document.getElementById("kpiAlarmCard"),
    kpiAlarms: document.getElementById("kpiAlarms"),
    kpiAlarmSub: document.getElementById("kpiAlarmSub"),
    kpiPdr: document.getElementById("kpiPdr"),
    kpiPackets: document.getElementById("kpiPackets"),
    kpiDupSub: document.getElementById("kpiDupSub"),
    topoSvg: document.getElementById("topoSvg"),
    nodeCards: document.getElementById("nodeCards"),
    nodeFilterPills: document.getElementById("nodeFilterPills"),
    rangePills: document.getElementById("rangePills"),
    chkSessionOnly: document.getElementById("chkSessionOnly"),
    chartHint: document.getElementById("chartHint"),
    tempChart: document.getElementById("tempChart"),
    chartTooltip: document.getElementById("chartTooltip"),
    chartLegend: document.getElementById("chartLegend"),
    pdrTableBody: document.getElementById("pdrTableBody"),
    eventList: document.getElementById("eventList"),
    btnUiSettings: document.getElementById("btnUiSettings"),
    uiPopover: document.getElementById("uiPopover"),
    themeModePills: document.getElementById("themeModePills"),
    accentSwatches: document.getElementById("accentSwatches"),
    densityPills: document.getElementById("densityPills"),
    btnBlynkModal: document.getElementById("btnBlynkModal"),
    blynkModal: document.getElementById("blynkModal"),
    btnCloseBlynk: document.getElementById("btnCloseBlynk"),
    blynkStatusBar: document.getElementById("blynkStatusBar"),
    blynkToken: document.getElementById("blynkToken"),
    blynkServer: document.getElementById("blynkServer"),
    blynkInterval: document.getElementById("blynkInterval"),
    blynkEventCode: document.getElementById("blynkEventCode"),
    blynkEnabled: document.getElementById("blynkEnabled"),
    btnBlynkTest: document.getElementById("btnBlynkTest"),
    btnBlynkSave: document.getElementById("btnBlynkSave"),
    blynkTestResult: document.getElementById("blynkTestResult"),
    blynkPinTable: document.getElementById("blynkPinTable"),
  };

  // ---------------- UI Preferences (saved in localStorage) ----------------
  const UI_STORAGE_KEY = "wsn_dashboard_ui_prefs_v1";
  const uiPrefs = (() => {
    const def = {
      theme: "light",
      accent: "#0284c7",
      density: "normal",
      sections: { topo: true, chart: true, pdr: true, events: true },
    };
    try {
      const saved = JSON.parse(localStorage.getItem(UI_STORAGE_KEY) || "{}");
      return {
        theme: saved.theme === "dark" ? "dark" : "light",
        accent: saved.accent || def.accent,
        density: saved.density === "compact" ? "compact" : "normal",
        sections: { ...def.sections, ...(saved.sections || {}) },
      };
    } catch {
      return def;
    }
  })();

  function isDark() {
    return uiPrefs.theme === "dark";
  }

  function applyUiPrefs() {
    document.documentElement.setAttribute("data-theme", uiPrefs.theme);
    document.documentElement.style.setProperty("--accent", uiPrefs.accent);
    document.body.classList.toggle("density-compact", uiPrefs.density === "compact");

    // Sync controls state
    el.themeModePills?.querySelectorAll(".pill").forEach((b) =>
      b.classList.toggle("active", b.dataset.theme === uiPrefs.theme)
    );
    el.accentSwatches?.querySelectorAll(".swatch-btn").forEach((b) =>
      b.classList.toggle("active", b.dataset.accent === uiPrefs.accent)
    );
    el.densityPills?.querySelectorAll(".pill").forEach((b) =>
      b.classList.toggle("active", b.dataset.density === uiPrefs.density)
    );
    el.uiPopover?.querySelectorAll("input[data-section]").forEach((chk) => {
      chk.checked = Boolean(uiPrefs.sections[chk.dataset.section]);
    });

    // Show / hide sections
    const topoPanel = document.querySelector(".topo-panel");
    const chartPanel = document.querySelector(".chart-panel");
    const pdrPanel = document.querySelector(".pdr-panel");
    const eventsPanel = document.querySelector(".events-panel");
    const splitMain = document.querySelector(".split-main");
    const splitBottom = document.querySelector(".split-bottom");

    topoPanel?.classList.toggle("hidden", !uiPrefs.sections.topo);
    splitMain?.classList.toggle("single-col", !uiPrefs.sections.topo);
    chartPanel?.classList.toggle("hidden", !uiPrefs.sections.chart);
    pdrPanel?.classList.toggle("hidden", !uiPrefs.sections.pdr);
    eventsPanel?.classList.toggle("hidden", !uiPrefs.sections.events);
    splitBottom?.classList.toggle(
      "hidden",
      !uiPrefs.sections.pdr && !uiPrefs.sections.events
    );
    splitBottom?.classList.toggle(
      "single-col",
      uiPrefs.sections.pdr !== uiPrefs.sections.events
    );

    try {
      localStorage.setItem(UI_STORAGE_KEY, JSON.stringify(uiPrefs));
    } catch {}

    renderTopology();
    drawChart();
  }

  el.btnUiSettings?.addEventListener("click", (e) => {
    e.stopPropagation();
    el.uiPopover.classList.toggle("hidden");
  });

  document.addEventListener("click", (e) => {
    if (el.uiPopover && !el.uiPopover.classList.contains("hidden")) {
      if (!el.uiPopover.contains(e.target) && e.target !== el.btnUiSettings) {
        el.uiPopover.classList.add("hidden");
      }
    }
  });

  el.themeModePills?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-theme]");
    if (!btn) return;
    uiPrefs.theme = btn.dataset.theme;
    applyUiPrefs();
  });

  el.accentSwatches?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-accent]");
    if (!btn) return;
    uiPrefs.accent = btn.dataset.accent;
    applyUiPrefs();
  });

  el.densityPills?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-density]");
    if (!btn) return;
    uiPrefs.density = btn.dataset.density;
    applyUiPrefs();
  });

  el.uiPopover?.addEventListener("change", (e) => {
    const chk = e.target.closest("input[data-section]");
    if (!chk) return;
    uiPrefs.sections[chk.dataset.section] = chk.checked;
    applyUiPrefs();
  });

  function esc(text) {
    return String(text ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  }

  // Gọi API JSON; lỗi thì ném Error có nội dung "detail" của server
  async function api(path, body) {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = json.detail;
      throw new Error(typeof d === "string" ? d : d ? JSON.stringify(d) : `HTTP ${res.status}`);
    }
    return json;
  }

  function fmtTime(epochSec) {
    const d = new Date(epochSec * 1000);
    return d.toLocaleTimeString("vi-VN", { hour12: false });
  }

  function fmtAgo(epochSec) {
    if (!epochSec) return "Chưa có dữ liệu";
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - epochSec));
    if (diff < 2) return "Vừa xong";
    if (diff < 60) return `${diff} giây trước`;
    if (diff < 3600) return `${Math.floor(diff / 60)} phút trước`;
    return `${Math.floor(diff / 3600)} giờ trước`;
  }

  function roleLabel(role) {
    if (role === "coordinator") return "Coordinator";
    if (role === "router") return "Router";
    if (role === "end_device") return "End Device";
    return role || "Node";
  }

  // ---------------- WebSocket ----------------
  function connectWs() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    state.ws = ws;

    state.lastMessageAt = Date.now();
    ws.onopen = () => {
      state.wsConnected = true;
      el.wsDot.className = "brand-dot live";
      el.wsStatusText.textContent = "WebSocket Realtime";
    };

    ws.onclose = () => {
      if (state.ws !== ws) return;
      state.wsConnected = false;
      renderAll();
      el.wsDot.className = "brand-dot error";
      el.wsStatusText.textContent = "Mất kết nối server — đang thử lại...";
      setTimeout(connectWs, 2000);
    };

    ws.onerror = () => {
      ws.close();
    };

    ws.onmessage = (ev) => {
      state.lastMessageAt = Date.now();
      try {
        const msg = JSON.parse(ev.data);
        handleWsMessage(msg);
      } catch (err) {
        console.error("WS parse error:", err);
      }
    };
  }

  function handleWsMessage(msg) {
    if (msg.type === "snapshot") {
      const snap = msg.data;
      state.topology = snap.topology || [];
      state.sessionId = snap.session_id || "";
      state.nodesById.clear();
      (snap.nodes || []).forEach((n) => state.nodesById.set(n.node_id, n));
      state.pdr = snap.pdr || [];
      state.events = snap.events || [];
      setPortsStatus(snap.ports_status);
      state.measure = snap.measure || state.measure;
      state.simulator = snap.simulator || state.simulator;
      setRunConfig(snap.config);
      state.blynk = snap.blynk || state.blynk;
      state.ports = snap.ports || [];

      el.sessionId.textContent = state.sessionId || "—";
      renderPorts();
      renderControls();
      renderBlynkUi();
      renderNodeFilterPills();
      renderAll();
      fetchHistory();
      fetchSessions();
      return;
    }

    if (msg.type === "ports_status") {
      setPortsStatus(msg.data);
      if (msg.measure) state.measure = msg.measure;
      renderMeasure();
      renderPorts();
      renderControls();
      renderKpis();
      renderTopology();
      renderNodeCards();
      return;
    }

    if (msg.type === "simulator_status") {
      state.simulator = msg.data;
      renderControls();
      renderKpis();
      renderTopology();
      return;
    }

    if (msg.type === "config") {
      setRunConfig(msg.data);
      return;
    }

    if (msg.type === "nodes") {
      msg.data.forEach((n) => state.nodesById.set(n.node_id, n));
      renderAll();
      return;
    }

    if (msg.type === "rtt") {
      state.pdr = msg.pdr;
      renderNodeCards();
      renderPdrTable();
      return;
    }

    if (msg.type === "blynk_status") {
      state.blynk = msg.data;
      renderBlynkUi();
      return;
    }

    if (msg.type === "telemetry") {
      const row = msg.data;
      if (msg.node) state.nodesById.set(row.node_id, msg.node);
      if (msg.pdr) state.pdr = msg.pdr;
      if (Array.isArray(msg.events) && msg.events.length) {
        state.events = [...msg.events, ...state.events].slice(0, 120);
      }
      if (row.sensor_ok && row.temp !== null && row.temp !== undefined) {
        if (state.selectedNodeId === null || state.selectedNodeId === row.node_id) {
          state.historyPoints.push({
            pc_time: row.pc_time,
            pc_epoch: row.pc_epoch,
            node_id: row.node_id,
            name: row.name,
            seq: row.seq,
            temp: row.temp,
            alarm: row.alarm,
            hop: row.hop,
            relay_cnt: row.relay_cnt,
          });
          trimHistoryWindow();
        }
      }
      if (Array.isArray(row.path) && row.path.length > 1) {
        triggerTopologyPulse(row.path);
      }
      renderAll();
      return;
    }

    if (msg.type === "node_status") {
      const row = msg.data;
      if (msg.node) state.nodesById.set(row.node_id, msg.node);
      if (msg.pdr) state.pdr = msg.pdr;
      if (Array.isArray(msg.events) && msg.events.length) {
        state.events = [...msg.events, ...state.events].slice(0, 120);
      }
      renderAll();
    }
  }

  function trimHistoryWindow() {
    if (state.rangeMinutes > 0) {
      const cutoff = Date.now() / 1000 - state.rangeMinutes * 60;
      while (state.historyPoints.length && state.historyPoints[0].pc_epoch < cutoff) {
        state.historyPoints.shift();
      }
    }
    if (state.historyPoints.length > 3000) {
      state.historyPoints = state.historyPoints.slice(-3000);
    }
  }

  async function fetchHistory() {
    const params = new URLSearchParams();
    if (state.selectedNodeId !== null) params.set("node_id", String(state.selectedNodeId));
    params.set("minutes", String(state.rangeMinutes));
    if (state.sessionOnly) params.set("session_only", "true");
    params.set("limit", "2500");

    try {
      const res = await fetch(`/api/history?${params.toString()}`);
      if (!res.ok) return;
      const json = await res.json();
      state.historyPoints = json.points || [];
      drawChart();
    } catch (err) {
      console.error("fetchHistory error:", err);
    }
  }

  // ---------------- Controls ----------------
  function setPortsStatus(ps) {
    if (!ps) return;
    state.portsStatus = ps;
    state.serial = (ps.readers || {}).GW || state.serial;
  }

  const PORT_STATE = {
    connected: ["ok", "Đang đọc"],
    connecting: ["wait", "Đang nối…"],
    error: ["err", "Mất cổng"],
    disconnected: ["off", "Chưa nối"],
  };

  function renderPorts() {
    const readers = state.portsStatus.readers || {};
    const saved = state.portsStatus.saved || {};
    if (el.portRows.contains(document.activeElement)) {
      // Đang mở danh sách chọn cổng: chỉ cập nhật cột trạng thái
      Object.entries(readers).forEach(([name, r]) => {
        const cell = el.portRows.querySelector(`[data-port-state="${name}"]`);
        if (cell) cell.outerHTML = portStateHtml(name, r);
      });
      return;
    }
    el.portRows.innerHTML = Object.entries(readers)
      .map(([name, r]) => {
        const cur = state.portChoice[name] ?? (r.state !== "disconnected" ? r.port : saved[name]) ?? "";
        const list = state.ports.map((p) => p.device);
        if (cur && !list.includes(cur)) list.push(cur);
        const opts = list
          .map((dev) => {
            const p = state.ports.find((x) => x.device === dev);
            const label = !p ? `${dev} (không thấy)` : p.description !== dev ? `${dev} — ${p.description}` : dev;
            return `<option value="${esc(dev)}" ${dev === cur ? "selected" : ""}>${esc(label)}</option>`;
          })
          .join("");
        return `<div class="port-row">
          <label for="port-${esc(name)}">${name === "GW" ? "Gateway" : esc(name)}</label>
          <select id="port-${esc(name)}" data-port-name="${esc(name)}"><option value="">— để trống —</option>${opts}</select>
          ${portStateHtml(name, r)}
        </div>`;
      })
      .join("");
  }

  function portStateHtml(name, r) {
    const [cls, label] = r.warning ? ["err", "Sai cổng?"] : PORT_STATE[r.state] || PORT_STATE.disconnected;
    const count = r.state === "connected" ? ` · ${r.lines_rx} dòng` : "";
    return `<span class="port-state ${cls}" data-port-state="${esc(name)}" title="${esc(r.warning || r.error || "")}">${label}${count}</span>`;
  }

  el.portRows.addEventListener("change", (e) => {
    const sel = e.target.closest("select[data-port-name]");
    if (!sel) return;
    state.portChoice[sel.dataset.portName] = sel.value;
    sel.blur();
  });

  function renderControls() {
    const problems = Object.entries(state.portsStatus.readers || {}).flatMap(([name, r]) => {
      const who = name === "GW" ? "gateway" : name;
      if (r.state === "error") return [`Lỗi cổng ${r.port} (${who}): ${r.error} — đang tự thử lại mỗi 2 giây, kiểm tra cáp và idf monitor.`];
      if (r.warning) return [`${r.port}: ${r.warning}.`];
      return [];
    });
    el.serialBanner.textContent = problems.join("  ");
    el.serialBanner.classList.toggle("hidden", !problems.length);

    const simOn = Boolean(state.simulator.enabled);
    el.btnSimToggle.textContent = simOn ? "Giả lập: Đang chạy" : "Giả lập: Tắt";
    el.btnSimToggle.classList.toggle("active", simOn);
  }

  el.btnRefreshPorts.addEventListener("click", async () => {
    const res = await fetch("/api/serial/ports");
    if (res.ok) {
      const json = await res.json();
      state.ports = json.ports || [];
      renderPorts();
    }
  });

  const SERVER_LOST = "Mất kết nối server. Kiểm tra cửa sổ PowerShell chạy run_dashboard.ps1 rồi thử lại.";

  function chosenPorts() {
    const chosen = {};
    el.portRows.querySelectorAll("select[data-port-name]").forEach((s) => {
      chosen[s.dataset.portName] = s.value;
    });
    return chosen;
  }

  async function connectPorts() {
    if (!state.wsConnected) {
      el.portsMsg.textContent = SERVER_LOST;
      return;
    }
    const chosen = chosenPorts();
    if (!Object.values(chosen).some(Boolean)) {
      el.portsMsg.textContent = "Chưa chọn cổng nào.";
      return;
    }
    try {
      const json = await api("/api/ports/connect", { ports: chosen });
      state.portChoice = {};
      el.portsMsg.textContent = "";
      setPortsStatus(json.ports_status);
      renderPorts();
      renderControls();
    } catch (err) {
      el.portsMsg.textContent = err.message;
    }
  }

  el.btnPortsConnect.addEventListener("click", connectPorts);

  el.btnPortsDisconnect.addEventListener("click", async () => {
    try {
      await api("/api/ports/disconnect");
      el.portsMsg.textContent = "";
    } catch (err) {
      el.portsMsg.textContent = err.message;
    }
  });

  el.btnSimToggle.addEventListener("click", async () => {
    const next = !state.simulator.enabled;
    await fetch("/api/simulator/toggle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: next, interval_s: 3.0 }),
    });
  });

  el.btnResetSession.addEventListener("click", async () => {
    if (!confirm("Reset bộ đếm PDR để bắt đầu phiên đo mới? (Dữ liệu cũ vẫn được giữ trong SQLite)")) {
      return;
    }
    await fetch("/api/session/reset", { method: "POST" });
  });

  // ---------------- Phiên đo T1–T8 ----------------
  const TARGET_PACKETS = 100;

  function sensorNodes() {
    return state.topology.filter((n) => n.role !== "coordinator");
  }

  function fmtDuration(sec) {
    const s = Math.max(0, Math.round(sec));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  function measuredRows() {
    const ids = state.measure.active ? state.measure.active.node_ids : [];
    return state.pdr.filter((r) => (ids.length ? ids.includes(r.node_id) : r.rx > 0));
  }

  // ---------------- Chu kỳ gửi và chế độ ngủ ----------------
  const SLEEP_MIN_S = 30;
  const TEST_CONFIG = { T6: [3, false], T7: [30, true], T8: [30, true] }; // còn lại: 5 s, không ngủ

  function configText(c) {
    return `chu kỳ ${c.period_s} s, ngủ ${c.sleep ? "bật" : "tắt"}`;
  }

  function fillConfig(period, sleep) {
    if (![...el.cPeriod.options].some((o) => Number(o.value) === period)) {
      el.cPeriod.add(new Option(`${period} s`, period));
    }
    el.cPeriod.value = String(period);
    el.cSleep.value = sleep ? "1" : "0";
  }

  // Các node đang ONLINE mà chưa chạy cấu hình mới
  function pendingNodes() {
    return ((state.runConfig && state.runConfig.pending) || [])
      .map((id) => state.nodesById.get(id))
      .filter((n) => n && n.status === "online")
      .map((n) => n.name);
  }

  function setRunConfig(cfg) {
    const old = state.runConfig;
    state.runConfig = cfg || null;
    if (cfg && (!old || old.period_s !== cfg.period_s || old.sleep !== cfg.sleep)) {
      fillConfig(cfg.period_s, cfg.sleep);
    }
    renderConfig();
  }

  function chosenConfig() {
    return { period_s: Number(el.cPeriod.value), sleep: el.cSleep.value === "1" };
  }

  function configApplied() {
    const c = chosenConfig();
    return Boolean(state.runConfig) && c.period_s === state.runConfig.period_s && c.sleep === state.runConfig.sleep;
  }

  function renderConfig() {
    const busy = Boolean(state.measure.active);
    const canSleep = Number(el.cPeriod.value) >= SLEEP_MIN_S;
    if (!canSleep) el.cSleep.value = "0";
    el.cPeriod.disabled = busy;
    el.cSleep.disabled = busy || !canSleep;
    el.btnConfigApply.disabled = busy;
    const cfg = state.runConfig;
    const waiting = pendingNodes();
    let text = "Gateway chưa báo cấu hình.";
    if (cfg) {
      text = `Đang dùng: ${configText(cfg)}. `;
      if (!configApplied()) text += "Lựa chọn mới chưa áp dụng.";
      else if (waiting.length) text += `Chờ xác nhận: ${waiting.join(", ")}.`;
      else text += "Mọi node đang online đã chạy đúng.";
    }
    el.configState.textContent = text;
    el.configState.classList.toggle("ok", configApplied() && !waiting.length);
    el.configState.classList.toggle("wait", Boolean(cfg) && (!configApplied() || waiting.length > 0));
  }

  el.cPeriod.addEventListener("change", renderConfig);
  el.cSleep.addEventListener("change", renderConfig);
  el.mTest.addEventListener("change", () => {
    fillConfig(...(TEST_CONFIG[el.mTest.value] || [5, false]));
    renderConfig();
  });

  el.btnConfigApply.addEventListener("click", async () => {
    el.configMsg.textContent = "";
    el.btnConfigApply.disabled = true;
    try {
      setRunConfig((await api("/api/config", chosenConfig())).config);
    } catch (err) {
      el.configMsg.textContent = err.message;
    }
    renderConfig();
  });

  function renderMeasure() {
    renderConfig();
    if (!el.mNodes.children.length && state.topology.length) {
      el.mNodes.innerHTML = sensorNodes()
        .map((n) => `<label class="checkbox-inline"><input type="checkbox" value="${n.id}" /> ${esc(n.name)}</label>`)
        .join("");
    }
    const act = state.measure.active;
    [el.mTest, el.mScenario, el.mDistance, ...el.mNodes.querySelectorAll("input")].forEach((i) => {
      i.disabled = Boolean(act);
    });
    el.btnMeasureStart.disabled = Boolean(act);
    el.btnMeasureStop.disabled = !act;
    el.btnResetSession.disabled = Boolean(act);
    el.measureLive.classList.toggle("hidden", !act);
    if (state.measure.blocked) el.measureMsg.textContent = state.measure.blocked;
    renderMeasureResult();
    renderT6(act);
    if (!act) return;

    const rows = measuredRows();
    const chips = rows
      .map((r) => {
        const done = r.rx >= TARGET_PACKETS;
        return `<span class="count-chip ${done ? "done" : ""}">${esc(r.name)}: <strong>${r.rx}</strong>${done ? " ✓ đủ 100 gói" : ` / ${TARGET_PACKETS}`}</span>`;
      })
      .join("");
    const allDone = rows.length > 0 && rows.every((r) => r.rx >= TARGET_PACKETS);
    el.measureLive.innerHTML = `
      <div><strong>Đang đo ${esc(act.session_id)}</strong> · ${fmtDuration(Date.now() / 1000 - act.start_epoch)}${act.simulated ? " · DỮ LIỆU GIẢ LẬP" : ""}</div>
      <div class="path-text">${esc(act.dir)}</div>
      <div class="count-chips">${chips || "Chưa nhận gói nào."}</div>
      ${allDone ? `<div class="measure-done">Mọi node đã đủ ${TARGET_PACKETS} gói. Có thể bấm “Kết thúc đo”.</div>` : ""}
      ${act.write_error ? `<div class="bench-msg">${esc(act.write_error)}</div>` : ""}`;
  }

  // ---------------- T6: ngắt nguồn relay ----------------
  function t6TableHtml(rows) {
    if (!rows || !rows.length) return "";
    const sec = (v) => (v == null ? "—" : `${v} s`);
    const time = (v) => (v ? esc(v.slice(11, 19)) : "—");
    const body = rows
      .map((r) => `<tr><td>${r.lan}</td><td>${esc(r.relay)}</td><td><strong>${esc(r.node)}</strong></td>
        <td>${time(r.rut_luc)}</td><td><strong>${sec(r.phat_hien_s)}</strong></td>
        <td>${time(r.cam_lai_luc)}</td><td><strong>${sec(r.phuc_hoi_s)}</strong></td>
        <td class="cell-note">${esc(r.ghi_chu)}</td></tr>`)
      .join("");
    return `<div class="table-wrap"><table class="pdr-table"><thead><tr><th>Lần ngắt</th><th>Relay</th><th>Node</th>
      <th>Rút lúc</th><th>Phát hiện (mục tiêu &lt; 15 s)</th><th>Cắm lúc</th><th>Phục hồi</th><th>Ghi chú</th></tr></thead>
      <tbody>${body}</tbody></table></div>`;
  }

  // Nút và ô chọn nằm sẵn trong HTML, không vẽ lại mỗi nhịp 2 s để không mất cú bấm
  function renderT6(act) {
    const on = Boolean(act && act.test === "T6");
    el.t6Box.classList.toggle("hidden", !on);
    if (!on) {
      el.t6Msg.textContent = "";
      return;
    }
    if (!el.t6Relay.options.length) {
      el.t6Relay.innerHTML = sensorNodes()
        .filter((n) => n.role === "router")
        .map((n) => `<option value="${n.id}">${esc(n.name)}</option>`)
        .join("");
    }
    const cut = act.t6_dang_ngat;
    el.btnT6Plug.disabled = cut == null;
    const relay = state.topology.find((n) => n.id === cut);
    el.btnT6Plug.textContent = relay ? `Vừa cắm lại ${relay.name}` : "Vừa cắm lại";
    el.t6Table.innerHTML = t6TableHtml(act.t6_ket_qua);
  }

  async function t6Mark(moc) {
    el.t6Msg.textContent = "";
    el.btnT6Cut.disabled = el.btnT6Plug.disabled = true;
    try {
      const json = await api("/api/measure/t6", { moc, relay_id: Number(el.t6Relay.value) });
      state.measure = json.measure;
    } catch (err) {
      el.t6Msg.textContent = err.message;
    }
    el.btnT6Cut.disabled = false;
    renderMeasure();
  }

  el.btnT6Cut.addEventListener("click", () => {
    const act = state.measure.active;
    if (act && act.t6_dang_ngat != null
      && !confirm("Lần ngắt trước chưa bấm “Vừa cắm lại”. Bỏ qua phục hồi của lần đó và bắt đầu lần ngắt mới?")) return;
    t6Mark("rut_nguon");
  });
  el.btnT6Plug.addEventListener("click", () => t6Mark("cam_lai"));

  // Nhãn lấy nguyên từ ket_luan() trong tieu_chi.py; ở đây chỉ chọn màu
  function verdictClass(text) {
    if (text === "DAT") return "verdict-dat";
    if (text === "KHONG DAT") return "verdict-fail";
    return /^(DAT PDR, )?CHUA DU MAU/.test(text) ? "verdict-warn" : "verdict-none";
  }

  function rttCell(avg, count, ackLost) {
    return `${avg == null ? "—" : `${avg} ms`}<div class="cell-sub">${count ?? 0} mẫu · ${ackLost ?? 0} ACK mất</div>`;
  }

  const isLocal = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);

  function sessionButtons(s) {
    const open = `<button class="btn btn-sm btn-secondary" data-open="${esc(s.session_id)}" ${isLocal ? "" : "disabled"}
      title="${isLocal ? "Mở bằng Explorer" : "Chỉ dùng được khi mở web tại http://127.0.0.1 trên máy chạy server"}">Mở thư mục</button>`;
    const retry = s.state === "pending"
      ? ` <button class="btn btn-sm btn-danger" data-retry="${esc(s.session_id)}">Ghi lại</button>` : "";
    return open + retry;
  }

  let resultShown = null;
  function renderMeasureResult() {
    const last = state.measure.last;
    el.measureResult.classList.toggle("hidden", !last);
    const key = JSON.stringify(last);
    if (!last || key === resultShown) return; // không vẽ lại mỗi nhịp 2 s, tránh mất cú bấm nút
    resultShown = key;
    const rows = (last.summary || [])
      .map((r) => `<tr><td><strong>${esc(r.name)}</strong></td><td>${r.so_goi_nhan}/${r.so_goi_phat}</td>
        <td>${r.pdr_pct == null ? "—" : `${r.pdr_pct}%`}</td><td>${rttCell(r.rtt_tb_ms, r.so_mau_rtt, r.so_ack_mat)}</td>
        <td>${r.rtt_max_ms == null ? "—" : `${r.rtt_max_ms} ms`}</td><td class="${verdictClass(r.ket_qua)}">${esc(r.ket_qua)}</td>
        <td class="cell-note">${esc(r.ghi_chu)}</td></tr>`)
      .join("");
    el.measureResult.innerHTML = `
      <div><strong>${last.state === "done" ? "Đã lưu xong" : "CHƯA LƯU XONG"}: ${esc(last.session_id)}</strong></div>
      <div class="path-text">${esc(last.dir)}</div>
      ${(last.errors || []).map((e) => `<div class="bench-msg">${esc(e)}</div>`).join("")}
      <div>${sessionButtons(last)}</div>
      ${rows ? `<div class="table-wrap"><table class="pdr-table"><thead><tr><th>Node</th><th>Nhận/Phát</th><th>PDR (gói tới gateway)</th>
        <th>RTT TB</th><th>RTT max</th><th>Kết quả</th><th>Ghi chú</th></tr></thead><tbody>${rows}</tbody></table></div>`
        : "<div>Không nhận được gói nào. Kiểm tra nguồn node, gateway và cổng COM.</div>"}
      ${t6TableHtml(last.t6_ket_qua)}`;
  }

  // ---------------- Các phiên đã đo ----------------
  async function fetchSessions() {
    try {
      const res = await fetch("/api/sessions");
      if (res.ok) renderSessions((await res.json()).sessions);
    } catch (err) {
      console.error("fetchSessions error:", err);
    }
  }

  function renderSessions(list) {
    el.logsDir.textContent = state.measure.logs_dir || "wsn_logs";
    const STATE = { done: "Xong", measuring: "Đang đo", pending: "Chưa lưu xong" };
    el.sessionsBody.innerHTML = list.length
      ? list
          .map((s) => {
            const links = s.files
              .map((f) => `<a href="/api/sessions/${encodeURIComponent(s.session_id)}/files/${encodeURIComponent(f)}">${esc(f)}</a>`)
              .join(" · ");
            const notes = [s.interrupted ? "server tắt đột ngột" : "", s.simulated ? "giả lập" : ""].filter(Boolean).join(", ");
            return `<tr>
              <td><strong>${esc(s.session_id)}</strong></td>
              <td>${new Date(s.start_epoch * 1000).toLocaleString("vi-VN", { hour12: false })}</td>
              <td>${s.end_epoch ? fmtDuration(s.end_epoch - s.start_epoch) : "—"}</td>
              <td title="${esc((s.errors || []).join(" "))}">${STATE[s.state] || esc(s.state)}${notes ? ` (${notes})` : ""}</td>
              <td class="file-links">${links}</td>
              <td>${s.state === "measuring" ? "" : sessionButtons(s)}</td>
            </tr>`;
          })
          .join("")
      : `<tr><td colspan="6" style="text-align:center;color:#94a3b8;padding:18px">Chưa có phiên đo nào</td></tr>`;
  }

  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-open], button[data-retry]");
    if (!btn) return;
    const sid = btn.dataset.open || btn.dataset.retry;
    btn.disabled = true;
    try {
      const json = await api(`/api/sessions/${encodeURIComponent(sid)}/${btn.dataset.open ? "open" : "retry"}`);
      el.measureMsg.textContent = "";
      if (json.measure) {
        state.measure = json.measure;
        renderMeasure();
        renderSessions(json.sessions);
        const s = json.sessions.find((x) => x.session_id === sid);
        if (s && s.errors && s.errors.length) alert(s.errors.join("\n"));
      }
    } catch (err) {
      alert(err.message);
    }
    btn.disabled = false;
  });

  async function measureAction(button, path, body) {
    button.disabled = true;
    el.measureMsg.textContent = "";
    try {
      const json = await api(path, body);
      state.measure = json.measure;
    } catch (err) {
      el.measureMsg.textContent = err.message;
    }
    renderMeasure();
  }

  el.btnMeasureStart.addEventListener("click", async () => {
    if (!state.wsConnected) {
      el.measureMsg.textContent = SERVER_LOST;
      return;
    }
    // Đã chọn cổng mà chưa bấm "Kết nối": nối luôn rồi mới đo
    const readers = state.portsStatus.readers || {};
    const waiting = Object.entries(chosenPorts()).some(([name, port]) => port && (readers[name]?.port !== port
      || readers[name]?.state === "disconnected"));
    if (waiting && !state.simulator.enabled) {
      el.btnMeasureStart.disabled = true;
      el.measureMsg.textContent = "Đang nối các cổng đã chọn…";
      await connectPorts();
      for (let i = 0; i < 30 && state.serial.state === "connecting"; i++) {
        await new Promise((r) => setTimeout(r, 100));
      }
      el.measureMsg.textContent = "";
      el.btnMeasureStart.disabled = false;
      if (el.portsMsg.textContent) return; // lỗi chọn cổng, đã báo ở khung Cổng COM
    }
    if (state.serial.state !== "connected" && !state.simulator.enabled) {
      if (!confirm("Chưa kết nối được cổng gateway nên sẽ chưa có dữ liệu. Vẫn bắt đầu đo?")) return;
    }
    if (state.runConfig) {
      const waitingNodes = pendingNodes();
      if (!configApplied()) {
        if (!confirm(`Lựa chọn mới chưa áp dụng. Các node đang dùng ${configText(state.runConfig)}. Vẫn đo với cấu hình này?`)) return;
      } else if (waitingNodes.length
        && !confirm(`${waitingNodes.join(", ")} chưa xác nhận chu kỳ mới. Vẫn bắt đầu đo?`)) return;
    }
    const distance = el.mDistance.value.trim();
    measureAction(el.btnMeasureStart, "/api/measure/start", {
      test: el.mTest.value,
      scenario: el.mScenario.value,
      distance_m: distance === "" ? null : Number(distance),
      node_ids: [...el.mNodes.querySelectorAll("input:checked")].map((i) => Number(i.value)),
    });
  });

  el.btnMeasureStop.addEventListener("click", () => measureAction(el.btnMeasureStop, "/api/measure/stop"));

  // ---------------- Blynk Cloud Modal ----------------
  function renderBlynkUi() {
    const b = state.blynk || {};
    if (el.btnBlynkModal) {
      let label = "☁ Blynk: Tắt";
      el.btnBlynkModal.classList.remove("active");
      if (b.enabled && b.has_token) {
        if (b.state === "ok") {
          label = `☁ Blynk: OK (${b.push_ok || 0})`;
          el.btnBlynkModal.classList.add("active");
        } else if (b.state === "error") {
          label = "☁ Blynk: Lỗi";
        } else {
          label = "☁ Blynk: Bật";
          el.btnBlynkModal.classList.add("active");
        }
      }
      el.btnBlynkModal.textContent = label;
    }

    if (el.blynkStatusBar) {
      el.blynkStatusBar.className = "blynk-status-bar";
      if (!b.enabled) {
        el.blynkStatusBar.textContent = b.has_token
          ? `Trạng thái: Đang tắt (đã lưu token ${b.token_masked})`
          : "Trạng thái: Chưa cấu hình Auth Token";
      } else if (b.state === "ok") {
        el.blynkStatusBar.classList.add("ok");
        el.blynkStatusBar.textContent = `Đang đẩy lên ${b.server} · Thành công: ${b.push_ok} lần · Lỗi: ${b.push_err} · Token: ${b.token_masked}`;
      } else if (b.state === "error") {
        el.blynkStatusBar.classList.add("err");
        el.blynkStatusBar.textContent = `Lỗi đẩy lên ${b.server}: ${b.last_error || "Không rõ"}`;
      } else {
        el.blynkStatusBar.textContent = `Đã bật (${b.server}) · Đang chờ gói tin mới để đẩy...`;
      }
    }

    if (el.blynkPinTable && Array.isArray(b.pin_docs) && !el.blynkPinTable.children.length) {
      el.blynkPinTable.innerHTML = b.pin_docs
        .map(
          (p) => `<tr><td><strong>${p.pin}</strong></td><td>${p.name}</td><td>${p.type}</td><td>${p.unit || "—"}</td></tr>`
        )
        .join("");
    }
  }

  function openBlynkModal() {
    const b = state.blynk || {};
    el.blynkToken.value = "";
    el.blynkToken.placeholder = b.has_token
      ? `Đã lưu token (${b.token_masked}) — nhập mới nếu muốn đổi`
      : "Dán BLYNK_AUTH_TOKEN lấy từ blynk.cloud";
    if (b.server) el.blynkServer.value = b.server;
    el.blynkInterval.value = b.push_interval_s || 2;
    el.blynkEventCode.value = b.event_code || "";
    el.blynkEnabled.checked = Boolean(b.enabled);
    el.blynkTestResult.classList.add("hidden");
    renderBlynkUi();
    el.blynkModal.classList.remove("hidden");
  }

  el.btnBlynkModal?.addEventListener("click", openBlynkModal);
  el.btnCloseBlynk?.addEventListener("click", () => el.blynkModal.classList.add("hidden"));
  el.blynkModal?.addEventListener("click", (e) => {
    if (e.target === el.blynkModal) el.blynkModal.classList.add("hidden");
  });

  el.btnBlynkTest?.addEventListener("click", async () => {
    el.blynkTestResult.className = "blynk-test-result";
    el.blynkTestResult.textContent = "Đang kiểm tra kết nối tới Blynk Cloud...";
    el.blynkTestResult.classList.remove("hidden");
    try {
      const res = await fetch("/api/blynk/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          token: el.blynkToken.value.trim() || null,
          server: el.blynkServer.value,
        }),
      });
      const json = await res.json();
      el.blynkTestResult.className = `blynk-test-result ${json.ok ? "ok" : "err"}`;
      el.blynkTestResult.textContent = json.message || (json.ok ? "OK" : "Thất bại");
    } catch (err) {
      el.blynkTestResult.className = "blynk-test-result err";
      el.blynkTestResult.textContent = `Lỗi kết nối server: ${err}`;
    }
  });

  el.btnBlynkSave?.addEventListener("click", async () => {
    const res = await fetch("/api/blynk/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        enabled: el.blynkEnabled.checked,
        token: el.blynkToken.value.trim() || null,
        server: el.blynkServer.value,
        push_interval_s: Number(el.blynkInterval.value) || 2,
        event_code: el.blynkEventCode.value.trim(),
      }),
    });
    if (res.ok) {
      const json = await res.json();
      state.blynk = json.blynk;
      renderBlynkUi();
      el.blynkTestResult.className = "blynk-test-result ok";
      el.blynkTestResult.textContent = "Đã lưu cấu hình Blynk Cloud!";
      el.blynkTestResult.classList.remove("hidden");
    }
  });

  el.rangePills.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-min]");
    if (!btn) return;
    state.rangeMinutes = Number(btn.dataset.min);
    el.rangePills.querySelectorAll(".pill").forEach((p) => p.classList.toggle("active", p === btn));
    fetchHistory();
  });

  el.chkSessionOnly.addEventListener("change", () => {
    state.sessionOnly = el.chkSessionOnly.checked;
    fetchHistory();
  });

  function selectNodeFilter(nodeId) {
    state.selectedNodeId = state.selectedNodeId === nodeId ? null : nodeId;
    renderNodeFilterPills();
    renderNodeCards();
    renderTopology();
    fetchHistory();
  }

  function renderNodeFilterPills() {
    el.nodeFilterPills.innerHTML = "";
    const allBtn = document.createElement("button");
    allBtn.className = `pill ${state.selectedNodeId === null ? "active" : ""}`;
    allBtn.textContent = "Tất cả";
    allBtn.onclick = () => {
      state.selectedNodeId = null;
      renderNodeFilterPills();
      renderNodeCards();
      renderTopology();
      fetchHistory();
    };
    el.nodeFilterPills.appendChild(allBtn);

    for (const n of state.nodesById.values()) {
      const btn = document.createElement("button");
      btn.className = `pill ${state.selectedNodeId === n.node_id ? "active" : ""}`;
      btn.textContent = n.name;
      btn.onclick = () => {
        state.selectedNodeId = n.node_id;
        renderNodeFilterPills();
        renderNodeCards();
        renderTopology();
        fetchHistory();
      };
      el.nodeFilterPills.appendChild(btn);
    }

    if (state.selectedNodeId === null) {
      el.chartHint.textContent = "Hiển thị tất cả node · Di chuột vào biểu đồ để xem chi tiết";
    } else {
      const n = state.nodesById.get(state.selectedNodeId);
      const range = n && rangeText(n) ? ` · Vùng an toàn ${rangeText(n)}` : "";
      el.chartHint.textContent = `Đang lọc riêng node ${n ? n.name : state.selectedNodeId}${range}`;
    }
  }

  // ---------------- Renderers ----------------
  // N2, N2.1 trong báo cáo chỉ có ngưỡng trên: ngưỡng dưới 0 không hiện
  const hasLowLimit = (n) => n.temp_low_c > 0;
  function rangeText(n) {
    if (n.temp_low_c == null || n.temp_high_c == null) return "";
    return hasLowLimit(n) ? `${n.temp_low_c}–${n.temp_high_c} °C` : `≤ ${n.temp_high_c} °C`;
  }
  function alarmRuleText(n) {
    if (n.temp_low_c == null || n.temp_high_c == null) return "Không đặt ngưỡng";
    return hasLowLimit(n)
      ? `ALARM khi < ${n.temp_low_c} hoặc > ${n.temp_high_c} °C`
      : `ALARM khi > ${n.temp_high_c} °C`;
  }
  // Mạch báo ALARM dù nhiệt độ đã nằm sâu trong ngưỡng (hysteresis 1 °C): node còn firmware ngưỡng cũ
  function thresholdMismatch(n) {
    if (!n.alarm || n.sensor_ok === false || n.temp == null || n.temp_low_c == null || n.temp_high_c == null) return false;
    return n.temp >= n.temp_low_c + 1 && n.temp <= n.temp_high_c - 1;
  }

  // Nguồn dữ liệu còn sống không: server + (cổng gateway hoặc giả lập)
  function linkLost() {
    return !state.wsConnected || !(state.simulator.enabled || state.serial.state === "connected");
  }

  // Trạng thái hiển thị: mất đường truyền thì không giữ ONLINE/OFFLINE từ dữ liệu cũ
  function shownStatus(n) {
    if (!linkLost()) return n.status;
    return n.last_seen_epoch || n.status !== "unknown" ? "lost" : "unknown";
  }

  function renderAll() {
    renderMeasure();
    renderKpis();
    renderTopology();
    renderNodeCards();
    renderPdrTable();
    renderEvents();
    drawChart();
  }

  function renderKpis() {
    const nodes = [...state.nodesById.values()];
    const total = nodes.length || 5;
    const online = nodes.filter((n) => shownStatus(n) === "online").length;
    const alarms = nodes.filter((n) => n.alarm).length;
    const sensorErrs = nodes.filter((n) => n.sensor_ok === false).length;

    el.kpiOnline.textContent = `${online} / ${total}`;
    if (!state.wsConnected) {
      el.kpiGatewayState.textContent = "Mất kết nối server";
    } else if (state.simulator.enabled) {
      el.kpiGatewayState.textContent = `Nguồn: Giả lập (${state.simulator.interval_s}s/chu kỳ)`;
    } else if (state.serial.state === "connected") {
      el.kpiGatewayState.textContent = `Gateway: ${state.serial.port} (${state.serial.data_rx} gói JSON)`;
    } else if (state.serial.state === "connecting") {
      el.kpiGatewayState.textContent = `Gateway: Đang kết nối ${state.serial.port}...`;
    } else if (state.serial.state === "error") {
      el.kpiGatewayState.textContent = `Gateway: MẤT CỔNG ${state.serial.port}`;
    } else {
      el.kpiGatewayState.textContent = "Gateway: chưa kết nối";
    }

    const totalAlerts = alarms + sensorErrs;
    el.kpiAlarms.textContent = String(totalAlerts);
    el.kpiAlarmCard.classList.toggle("alert-hot", totalAlerts > 0);
    if (totalAlerts === 0) {
      el.kpiAlarmSub.textContent = "Tất cả node trong ngưỡng an toàn";
    } else {
      el.kpiAlarmSub.textContent = `${alarms} vượt ngưỡng nhiệt · ${sensorErrs} lỗi DHT11`;
    }

    const validPdr = state.pdr.filter((r) => r.pdr_pct !== null && r.tx > 0);
    const totalTx = state.pdr.reduce((acc, r) => acc + (r.tx || 0), 0);
    const totalRx = state.pdr.reduce((acc, r) => acc + (r.rx || 0), 0);
    const totalLost = state.pdr.reduce((acc, r) => acc + (r.lost || 0), 0);
    const totalDup = state.pdr.reduce((acc, r) => acc + (r.dup || 0), 0);

    if (totalTx > 0) {
      const avgPdr = ((100 * totalRx) / totalTx).toFixed(2);
      el.kpiPdr.textContent = `${avgPdr}%`;
    } else if (validPdr.length > 0) {
      const avg = (validPdr.reduce((s, r) => s + r.pdr_pct, 0) / validPdr.length).toFixed(2);
      el.kpiPdr.textContent = `${avg}%`;
    } else {
      el.kpiPdr.textContent = "—";
    }

    el.kpiPackets.textContent = `${totalRx} / ${totalLost}`;
    el.kpiDupSub.textContent = `Tổng phát ước lượng: ${totalTx} · Trùng: ${totalDup}`;
  }

  function renderNodeCards() {
    el.nodeCards.innerHTML = "";
    for (const n of state.nodesById.values()) {
      const card = document.createElement("div");
      const classes = ["node-card"];
      if (state.selectedNodeId === n.node_id) classes.push("selected");
      const status = shownStatus(n);
      if (status === "lost") classes.push("state-lost");
      else if (status === "offline") classes.push("state-offline");
      else if (n.alarm || n.sensor_ok === false) classes.push("state-alarm");
      card.className = classes.join(" ");
      card.onclick = () => selectNodeFilter(n.node_id);

      const statusBadge =
        status === "lost"
          ? `<span class="badge badge-unknown">MẤT KẾT NỐI</span>`
          : status === "online"
          ? `<span class="badge badge-online">ONLINE</span>`
          : status === "offline"
          ? `<span class="badge badge-offline">OFFLINE</span>`
          : `<span class="badge badge-unknown">CHỜ DỮ LIỆU</span>`;

      let tempHtml = `<div class="node-temp">— °C</div>`;
      if (n.sensor_ok === false) {
        tempHtml = `<div class="node-temp err-text">LỖI: ${n.sensor_error || "SENSOR"}</div>`;
      } else if (n.temp !== null && n.temp !== undefined) {
        tempHtml = `<div class="node-temp ${n.alarm ? "alarm-text" : ""}">${Number(n.temp).toFixed(1)} °C</div>`;
      }

      const extraBadges = [];
      if (n.alarm) extraBadges.push(`<span class="badge badge-alarm">ALARM</span>`);
      if (n.sensor_ok === false) extraBadges.push(`<span class="badge badge-err">DHT11 ERR</span>`);

      // Temperature progress bar relative to [low - 5 .. high + 5]
      let pct = 0;
      let barColor = n.color || "#38bdf8";
      if (n.temp !== null && n.temp_low_c !== null && n.temp_high_c !== null) {
        const minV = n.temp_low_c - 4;
        const maxV = n.temp_high_c + 4;
        pct = Math.max(4, Math.min(100, ((n.temp - minV) / (maxV - minV)) * 100));
        if (n.alarm) barColor = "#f59e0b";
        else barColor = "#22c55e";
      }

      card.innerHTML = `
        <div class="node-card-top">
          <div class="node-title">
            <span class="color-swatch" style="background:${n.color || "#38bdf8"}"></span>
            <span>${n.name}</span>
          </div>
          ${statusBadge}
        </div>
        <div class="node-role">${roleLabel(n.role)} · ID ${n.node_id} · ${n.hop ?? "—"} hop</div>
        <div class="node-temp-row">
          ${tempHtml}
          <div style="display:flex;gap:4px;flex-wrap:wrap;justify-content:flex-end;">${extraBadges.join("")}</div>
        </div>
        <div class="temp-bar-wrap">
          <div class="temp-bar"><div class="temp-bar-fill" style="width:${pct}%;background:${barColor}"></div></div>
          <div class="temp-range-label">
            <span>${alarmRuleText(n)}</span>
            <span>${fmtAgo(n.last_seen_epoch)}</span>
          </div>
          ${thresholdMismatch(n) ? `<div class="threshold-note">Ngưỡng trên mạch khác dashboard, cần nạp lại firmware ${n.name}</div>` : ""}
        </div>
        <div class="node-meta">
          <div>SEQ: <strong>${n.seq ?? "—"}</strong></div>
          <div>Relay: <strong>${n.relay_cnt ?? 0}</strong></div>
          <div>Pin: <strong>${n.vbat ? `${n.vbat} mV` : "—"}</strong></div>
          <div style="grid-column:1/-1">${rttHtml(n.node_id)}</div>
          <div style="grid-column:1/-1" title="Gateway đo ở chặng cuối N→GW; mọi gói đều vào gateway qua N">
            RSSI/LQI chặng cuối N→GW: <strong>${n.rssi ?? "—"}${n.rssi != null ? " dBm" : ""} / ${n.lqi ?? "—"}</strong>
          </div>
        </div>
      `;
      el.nodeCards.appendChild(card);
    }
  }

  function rttText(ms) {
    if (ms === null || ms === undefined) return "Chưa đo";
    return ms < 0 ? "Mất ACK" : `${ms} ms`;
  }

  function rttHtml(nodeId) {
    const r = state.pdr.find((x) => x.node_id === nodeId) || {};
    if (r.rtt_last === null || r.rtt_last === undefined) return `RTT: <strong>Chưa đo</strong>`;
    const avg = r.rtt_avg_ms === null ? "—" : `${r.rtt_avg_ms} ms`;
    return `RTT: <strong class="${r.rtt_last < 0 ? "err-text" : ""}">${rttText(r.rtt_last)}</strong>
      · TB: <strong>${avg}</strong> · Mất ACK: <strong>${r.ack_lost_pct}%</strong>`;
  }

  // ---------------- Interactive SVG Topology ----------------
  function triggerTopologyPulse(path) {
    state.activePulses.push({ path, startedAt: performance.now() });
    if (state.activePulses.length > 16) state.activePulses.shift();
  }

  function renderTopology() {
    const svg = el.topoSvg;
    if (!state.topology.length) return;

    const edges = [];
    const nodes = [];

    // Draw hop tier guidelines
    const tierGuides = [
      { y: 48, label: "Tầng 0 · Coordinator" },
      { y: 142, label: "Tầng 1 · 1 hop" },
      { y: 232, label: "Tầng 2 · 2 hop" },
      { y: 318, label: "Tầng 3 · 3 hop" },
    ];

    let html = `<defs>
      <filter id="glow"><feGaussianBlur stdDeviation="3.5" result="blur"/><feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    </defs>`;

    const dark = isDark();
    tierGuides.forEach((t) => {
      html += `<line x1="16" y1="${t.y}" x2="544" y2="${t.y}" stroke="${dark ? "rgba(148,163,184,0.10)" : "rgba(15,23,42,0.08)"}" stroke-dasharray="3 4"/>`;
      html += `<text x="16" y="${t.y - 6}" fill="${dark ? "#94a3b8" : "#64748b"}" font-size="10" font-weight="600">${t.label}</text>`;
    });

    // Edges
    for (const nd of state.topology) {
      if (nd.parent_id === null || nd.parent_id === undefined) continue;
      const p1 = TOPO_POS[nd.id];
      const p2 = TOPO_POS[nd.parent_id];
      if (!p1 || !p2) continue;

      const live = state.nodesById.get(nd.id);
      let cls = "topo-edge";
      if (live) {
        const status = shownStatus(live);
        if (status === "online") cls += " online";
        else if (status === "offline") cls += " offline";
      }
      const midY = (p1.y + p2.y) / 2;
      const d = `M ${p1.x} ${p1.y} C ${p1.x} ${midY}, ${p2.x} ${midY}, ${p2.x} ${p2.y}`;
      edges.push(`<path id="edge-${nd.id}-${nd.parent_id}" class="${cls}" d="${d}" />`);
    }

    // Nodes
    const gwActive = !linkLost();
    for (const nd of state.topology) {
      const pos = TOPO_POS[nd.id];
      if (!pos) continue;
      const isGw = nd.role === "coordinator";
      const live = state.nodesById.get(nd.id);
      const selected = state.selectedNodeId === nd.id;

      let stroke = dark ? "#475569" : "#94a3b8";
      let fill = dark ? "#162033" : "#ffffff";
      let subLabel = "Chờ dữ liệu";
      if (isGw) {
        stroke = gwActive ? uiPrefs.accent : stroke;
        fill = gwActive ? (dark ? "#0c2d48" : "#e0f2fe") : fill;
        subLabel = state.simulator.enabled
          ? "SIMULATOR"
          : state.serial.state === "connected"
          ? state.serial.port
          : "0x0000";
      } else if (live) {
        const status = shownStatus(live);
        if (status === "lost") {
          subLabel = "Mất kết nối";
        } else if (status === "offline") {
          stroke = dark ? "#ef4444" : "#dc2626";
          fill = dark ? "#2a1219" : "#fee2e2";
          subLabel = "OFFLINE";
        } else if (live.alarm || live.sensor_ok === false) {
          stroke = dark ? "#f59e0b" : "#d97706";
          fill = dark ? "#2c220f" : "#fef3c7";
          subLabel = live.sensor_ok === false
            ? live.sensor_error || "ERR"
            : live.temp !== null
            ? `${Number(live.temp).toFixed(1)}°C !`
            : "ALARM";
        } else if (status === "online") {
          stroke = dark ? "#22c55e" : "#16a34a";
          fill = dark ? "#112922" : "#dcfce7";
          subLabel = live.temp !== null ? `${Number(live.temp).toFixed(1)} °C` : "ONLINE";
        }
      }

      const r = isGw ? 30 : 27;
      const ring = selected
        ? `<circle cx="${pos.x}" cy="${pos.y}" r="${r + 6}" fill="none" stroke="${uiPrefs.accent}" stroke-width="2" stroke-dasharray="4 3"/>`
        : "";

      const nameColor = dark ? "#f8fafc" : "#0f172a";
      const subColor = dark ? "#cbd5e1" : "#334155";
      nodes.push(`
        <g class="topo-node" opacity="${!isGw && live && shownStatus(live) === "lost" ? 0.45 : 1}" data-node-id="${nd.id}">
          ${ring}
          <circle class="topo-circle" cx="${pos.x}" cy="${pos.y}" r="${r}" fill="${fill}" stroke="${stroke}" ${live && live.alarm ? 'filter="url(#glow)"' : ""}/>
          <text x="${pos.x}" y="${pos.y - 4}" text-anchor="middle" fill="${nameColor}" font-size="12" font-weight="700">${nd.name}</text>
          <text x="${pos.x}" y="${pos.y + 11}" text-anchor="middle" fill="${subColor}" font-size="10" font-weight="600">${subLabel}</text>
          <text x="${pos.x + r + 8}" y="${pos.y + 4}" fill="${dark ? "#94a3b8" : "#64748b"}" font-size="9.5" font-weight="600">${isGw ? "ZC" : nd.role === "router" ? "ZR" : "ED"}</text>
        </g>
      `);
    }

    html += edges.join("") + `<g id="pulseLayer"></g>` + nodes.join("");
    svg.innerHTML = html;

    svg.querySelectorAll(".topo-node").forEach((g) => {
      const nid = Number(g.getAttribute("data-node-id"));
      if (nid !== 0) {
        g.addEventListener("click", () => selectNodeFilter(nid));
      }
    });
  }

  // Smooth packet flow animation along topology edges
  function animatePulses(tsNow) {
    const layer = document.getElementById("pulseLayer");
    if (layer && state.activePulses.length) {
      const duration = 900;
      const alive = [];
      let circles = "";
      for (const p of state.activePulses) {
        const elapsed = tsNow - p.startedAt;
        if (elapsed > duration) continue;
        alive.push(p);
        const hops = p.path.length - 1;
        const progress = elapsed / duration;
        const scaled = progress * hops;
        const segIdx = Math.min(hops - 1, Math.floor(scaled));
        const t = scaled - segIdx;
        const a = TOPO_POS[p.path[segIdx]];
        const b = TOPO_POS[p.path[segIdx + 1]];
        if (!a || !b) continue;
        const midY = (a.y + b.y) / 2;
        // Cubic bezier interpolation matching SVG path
        const mt = 1 - t;
        const x = mt * mt * mt * a.x + 3 * mt * mt * t * a.x + 3 * mt * t * t * b.x + t * t * t * b.x;
        const y = mt * mt * mt * a.y + 3 * mt * mt * t * midY + 3 * mt * t * t * midY + t * t * t * b.y;
        const srcNode = state.nodesById.get(p.path[0]);
        const col = (srcNode && srcNode.color) || "#38bdf8";
        circles += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="5" fill="${col}" filter="url(#glow)"/>`;
      }
      state.activePulses = alive;
      layer.innerHTML = circles;
    } else if (layer && layer.innerHTML) {
      layer.innerHTML = "";
    }
    requestAnimationFrame(animatePulses);
  }

  // ---------------- PDR Table ----------------
  function renderPdrTable() {
    el.pdrTableBody.innerHTML = "";
    // Đang đo và có chọn node: chỉ hiện các node được chọn
    const picked = state.measure.active ? state.measure.active.node_ids : [];
    const rows = state.pdr.filter((r) => !picked.length || picked.includes(r.node_id));
    if (!rows.length) {
      el.pdrTableBody.innerHTML = `<tr><td colspan="16" style="text-align:center;color:#94a3b8;padding:18px">Chưa có dữ liệu thống kê</td></tr>`;
      return;
    }
    for (const r of rows) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><strong>${r.name}</strong></td>
        <td>${r.hop ?? "—"}</td>
        <td>${r.tx}</td>
        <td>${r.rx}</td>
        <td>${r.lost}</td>
        <td>${r.dup}</td>
        <td>${r.max_consecutive_loss}</td>
        <td><strong>${r.pdr_pct !== null ? `${r.pdr_pct.toFixed(2)}%` : "—"}</strong></td>
        <td>${r.pdr_target !== null ? `≥${r.pdr_target}%` : "—"}</td>
        <td>${rttCell(r.rtt_avg_ms, r.rtt_count, r.ack_lost)}</td>
        <td>${r.rtt_max_ms !== null ? `${r.rtt_max_ms} ms` : "—"}</td>
        <td>${r.rtt_target !== null ? `≤${r.rtt_target} ms` : "—"}</td>
        <td>${r.offline_count}</td>
        <td>${r.avg_detect_s !== null ? `${r.avg_detect_s}s` : "—"}</td>
        <td class="${verdictClass(r.verdict)}">${esc(r.verdict)}</td>
        <td class="cell-note">${esc(r.note || "")}</td>
      `;
      el.pdrTableBody.appendChild(tr);
    }
  }

  // ---------------- Events ----------------
  function renderEvents() {
    if (!state.events.length) {
      el.eventList.innerHTML = `<div class="event-empty">Chưa có sự kiện nào trong phiên này.</div>`;
      return;
    }
    el.eventList.innerHTML = state.events
      .slice(0, 60)
      .map(
        (ev) => `
      <div class="event-item level-${ev.level || "info"}">
        <div class="event-top">
          <strong>${ev.name || `Node ${ev.node_id}`} · ${(ev.kind || "").toUpperCase()}</strong>
          <span>${(ev.pc_time || "").slice(11, 19)}</span>
        </div>
        <div>${ev.message}</div>
      </div>`
      )
      .join("");
  }

  // ---------------- Custom Zero-Dependency Canvas Line Chart ----------------
  const chartGeom = { padL: 52, padR: 20, padT: 18, padB: 32, minT: 0, maxT: 1, minY: 0, maxY: 40, w: 0, h: 0 };

  function drawChart() {
    const canvas = el.tempChart;
    const wrap = canvas.parentElement;
    const dpr = window.devicePixelRatio || 1;
    const rect = wrap.getBoundingClientRect();
    const w = Math.max(300, Math.floor(rect.width));
    const h = Math.max(220, Math.floor(rect.height));

    if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const pts = state.historyPoints;
    const { padL, padR, padT, padB } = chartGeom;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    chartGeom.w = w;
    chartGeom.h = h;

    if (!pts.length) {
      ctx.fillStyle = "#64748b";
      ctx.font = "13px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Chưa có dữ liệu nhiệt độ trong khung thời gian này. Hãy kết nối cổng COM hoặc bật Giả lập.", w / 2, h / 2);
      el.chartLegend.innerHTML = "";
      return;
    }

    // Group by node_id
    const byNode = new Map();
    let minT = Infinity;
    let maxT = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;

    for (const p of pts) {
      if (p.temp === null || p.temp === undefined) continue;
      if (!byNode.has(p.node_id)) byNode.set(p.node_id, []);
      byNode.get(p.node_id).push(p);
      if (p.pc_epoch < minT) minT = p.pc_epoch;
      if (p.pc_epoch > maxT) maxT = p.pc_epoch;
      if (p.temp < minY) minY = p.temp;
      if (p.temp > maxY) maxY = p.temp;
    }

    // Include single-node thresholds in Y bounds
    const selectedNode = state.selectedNodeId !== null ? state.nodesById.get(state.selectedNodeId) : null;
    if (selectedNode && selectedNode.temp_low_c !== null && selectedNode.temp_high_c !== null) {
      if (hasLowLimit(selectedNode)) minY = Math.min(minY, selectedNode.temp_low_c);
      maxY = Math.max(maxY, selectedNode.temp_high_c);
    }

    if (minT === maxT) {
      minT -= 30;
      maxT += 30;
    }
    const yPad = Math.max(2, (maxY - minY) * 0.14);
    minY = Math.floor(minY - yPad);
    maxY = Math.ceil(maxY + yPad);
    if (maxY - minY < 4) {
      minY -= 2;
      maxY += 2;
    }

    chartGeom.minT = minT;
    chartGeom.maxT = maxT;
    chartGeom.minY = minY;
    chartGeom.maxY = maxY;

    const xOf = (t) => padL + ((t - minT) / (maxT - minT)) * plotW;
    const yOf = (y) => padT + plotH - ((y - minY) / (maxY - minY)) * plotH;

    // Safe threshold shaded band when filtering a single node
    if (selectedNode && selectedNode.temp_low_c !== null && selectedNode.temp_high_c !== null) {
      const yHigh = yOf(selectedNode.temp_high_c);
      const yLow = hasLowLimit(selectedNode) ? yOf(selectedNode.temp_low_c) : padT + plotH;
      ctx.fillStyle = "rgba(34, 197, 94, 0.10)";
      ctx.fillRect(padL, yHigh, plotW, Math.max(1, yLow - yHigh));

      ctx.strokeStyle = "rgba(34, 197, 94, 0.55)";
      ctx.setLineDash([5, 4]);
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(padL, yHigh);
      ctx.lineTo(padL + plotW, yHigh);
      if (hasLowLimit(selectedNode)) {
        ctx.moveTo(padL, yLow);
        ctx.lineTo(padL + plotW, yLow);
      }
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Horizontal grid & Y labels
    const dark = isDark();
    const yTicks = 5;
    ctx.font = "11px Segoe UI, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= yTicks; i++) {
      const val = minY + ((maxY - minY) * i) / yTicks;
      const y = yOf(val);
      ctx.strokeStyle = dark ? "rgba(148, 163, 184, 0.14)" : "#e2e8f0";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + plotW, y);
      ctx.stroke();

      ctx.fillStyle = dark ? "#94a3b8" : "#475569";
      ctx.fillText(`${val.toFixed(0)}°C`, padL - 8, y);
    }

    // Vertical grid & X labels
    const xTicks = 6;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let i = 0; i <= xTicks; i++) {
      const t = minT + ((maxT - minT) * i) / xTicks;
      const x = xOf(t);
      ctx.strokeStyle = dark ? "rgba(148, 163, 184, 0.08)" : "#f1f5f9";
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, padT + plotH);
      ctx.stroke();

      ctx.fillStyle = dark ? "#94a3b8" : "#475569";
      ctx.fillText(fmtTime(t), x, padT + plotH + 8);
    }

    // Series lines
    const legendItems = [];
    for (const [nid, series] of byNode.entries()) {
      const nd = state.nodesById.get(nid);
      const color = (nd && nd.color) || "#38bdf8";
      const name = (nd && nd.name) || series[0].name || `Node ${nid}`;
      legendItems.push(`<span class="legend-item"><i class="color-swatch" style="background:${color}"></i>${name} (${series.length})</span>`);

      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      series.forEach((pt, idx) => {
        const x = xOf(pt.pc_epoch);
        const y = yOf(pt.temp);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();

      // Highlight latest point and alarm points
      const last = series[series.length - 1];
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(xOf(last.pc_epoch), yOf(last.temp), 3.5, 0, Math.PI * 2);
      ctx.fill();

      for (const pt of series) {
        if (pt.alarm) {
          ctx.fillStyle = "#f59e0b";
          ctx.beginPath();
          ctx.arc(xOf(pt.pc_epoch), yOf(pt.temp), 3, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }
    el.chartLegend.innerHTML = legendItems.join("");

    // Hover crosshair
    if (state.hoverPoint) {
      const hx = xOf(state.hoverPoint.pc_epoch);
      const hy = yOf(state.hoverPoint.temp);
      ctx.strokeStyle = "rgba(2, 132, 199, 0.55)";
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(hx, padT);
      ctx.lineTo(hx, padT + plotH);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = "#0284c7";
      ctx.beginPath();
      ctx.arc(hx, hy, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.stroke();
    }
  }

  el.tempChart.addEventListener("mousemove", (e) => {
    const pts = state.historyPoints;
    if (!pts.length) return;
    const rect = el.tempChart.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const { padL, padR, padT, padB, minT, maxT, minY, maxY, w, h } = chartGeom;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    if (mx < padL || mx > padL + plotW || my < padT || my > padT + plotH) {
      state.hoverPoint = null;
      el.chartTooltip.classList.add("hidden");
      drawChart();
      return;
    }

    const xOf = (t) => padL + ((t - minT) / (maxT - minT)) * plotW;
    const yOf = (y) => padT + plotH - ((y - minY) / (maxY - minY)) * plotH;

    let best = null;
    let bestDist = 900; // 30px radius squared
    for (const p of pts) {
      if (p.temp === null || p.temp === undefined) continue;
      const dx = xOf(p.pc_epoch) - mx;
      const dy = yOf(p.temp) - my;
      const d2 = dx * dx + dy * dy;
      if (d2 < bestDist) {
        bestDist = d2;
        best = p;
      }
    }

    state.hoverPoint = best;
    if (best) {
      el.chartTooltip.innerHTML = `
        <div style="font-weight:700;margin-bottom:3px">${best.name} · ${Number(best.temp).toFixed(1)} °C ${best.alarm ? "⚠" : ""}</div>
        <div style="color:#64748b">Lúc: ${fmtTime(best.pc_epoch)}</div>
        <div style="color:#64748b">SEQ: ${best.seq ?? "—"} · Hop: ${best.hop ?? "—"}</div>
      `;
      el.chartTooltip.classList.remove("hidden");
      const tx = Math.min(w - 175, Math.max(8, mx + 12));
      const ty = Math.max(8, my - 62);
      el.chartTooltip.style.left = `${tx}px`;
      el.chartTooltip.style.top = `${ty}px`;
    } else {
      el.chartTooltip.classList.add("hidden");
    }
    drawChart();
  });

  el.tempChart.addEventListener("mouseleave", () => {
    state.hoverPoint = null;
    el.chartTooltip.classList.add("hidden");
    drawChart();
  });

  window.addEventListener("resize", () => drawChart());

  // Periodic refresh of "X giây trước" labels
  let lastTick = Date.now();
  setInterval(() => {
    // Hộp thoại confirm/alert làm trang đứng yên: đừng tính thời gian đó là mất server
    if (Date.now() - lastTick > 5000) state.lastMessageAt = Date.now();
    lastTick = Date.now();
    if (state.nodesById.size) renderNodeCards();
    // Server gửi nhịp mỗi 2 s. Im lặng quá 10 s (rút mạng LAN, treo máy) thì coi như mất server
    if (state.wsConnected && Date.now() - state.lastMessageAt > 10000) {
      const dead = state.ws;
      dead.onclose();
      state.ws = null;
      dead.close();
    }
  }, 2000);

  applyUiPrefs();
  connectWs();
  requestAnimationFrame(animatePulses);
})();
