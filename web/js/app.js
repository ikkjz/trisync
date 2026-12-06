const $ = (id) => document.getElementById(id);

function escape(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

async function api(path, options) {
  const response = await fetch(path, options);
  return response.json();
}

function jsonHeaders() {
  return { "Content-Type": "application/json" };
}

async function loadConfig() {
  const data = await api("/api/config");
  $("localMeta").textContent = `${data.local.device_name} · ${data.local.os} · 密钥指纹 ${data.local.psk_hash}`;
  $("deviceName").value = data.config.device_name;
  $("psk").value = data.config.psk;
  $("allowShell").checked = !!data.config.allow_shell;
  $("allowFile").checked = !!data.config.allow_file;
  $("allowScreen").checked = !!data.config.allow_screen;
  $("allowClipboard").checked = !!data.config.allow_clipboard;
  $("allowPower").checked = !!data.config.allow_power;
  $("allowInput").checked = !!data.config.allow_input;
  $("ports").textContent = `TCP ${data.local.tcp_port} · UDP ${data.local.udp_port} · 控制面板 ${data.local.http_port}`;
}

async function refreshPeers() {
  const data = await api("/api/peers");
  const list = $("peerList");
  list.innerHTML = "";
  data.peers.forEach((peer) => {
    const match = peer.psk_hash === data.local.psk_hash;
    const item = document.createElement("li");
    item.className = "peer";
    item.innerHTML = `
      <div class="peer-main">
        <strong>${escape(peer.device_name)}</strong>
        <span>${escape(peer.os)} · ${escape(peer.ip)}:${peer.tcp_port}</span>
      </div>
      <span class="badge ${match ? "ok" : "warn"}">${match ? "密钥一致" : "密钥不一致"}</span>
      <button class="btn small" data-host="${escape(peer.ip)}" data-port="${peer.tcp_port}">连接</button>`;
    item.querySelector("button").onclick = () => connect(peer.ip, peer.tcp_port);
    list.appendChild(item);
  });
}

async function refreshSessions() {
  const data = await api("/api/sessions");
  const select = $("sessionSelect");
  select.innerHTML = "";
  const list = $("sessionList");
  list.innerHTML = "";

  data.sessions.forEach((session) => {
    const option = document.createElement("option");
    option.value = session.session_id;
    option.textContent = `${session.info.device_name} (${session.addr})`;
    select.appendChild(option);

    const item = document.createElement("li");
    item.className = "session";
    item.innerHTML = `
      <div>
        <strong>${escape(session.info.device_name)}</strong>
        <span>${escape(session.addr)} · ${escape(session.info.os || "")}</span>
      </div>
      <button class="btn small" data-id="${session.session_id}">断开</button>`;
    item.querySelector("button").onclick = () => disconnect(session.session_id);
    list.appendChild(item);
  });
}

async function connect(host, port) {
  const body = JSON.stringify({ host, port });
  const result = await api("/api/connect", { method: "POST", headers: jsonHeaders(), body });
  if (result.error) {
    alert(result.error);
    return;
  }
  await refreshSessions();
}

async function disconnect(sessionId) {
  await api("/api/disconnect", {
    method: "POST", headers: jsonHeaders(), body: JSON.stringify({ session_id: sessionId }),
  });
  await refreshSessions();
}

function showResult(result) {
  const payload = result.result || result;
  const copy = JSON.parse(JSON.stringify(payload ?? null));
  if (copy && typeof copy === "object" && copy.content) delete copy.content;
  $("commandResult").textContent = JSON.stringify(copy, null, 2);
}

async function postCommand(command, args = {}) {
  const sessionId = $("sessionSelect").value;
  if (!sessionId) {
    alert("请先建立一个会话");
    return;
  }
  const result = await api("/api/command", {
    method: "POST", headers: jsonHeaders(),
    body: JSON.stringify({ session_id: sessionId, command, args }),
  });
  showResult(result);
}

async function runCommand() {
  const text = $("commandInput").value.trim();
  if (!text) return;
  if (text === "status") {
    await postCommand("status");
  } else {
    await postCommand("shell.exec", { command: text });
  }
}

$("saveSettings").onclick = async () => {
  const body = {
    device_name: $("deviceName").value.trim(),
    psk: $("psk").value.trim(),
    allow_shell: $("allowShell").checked,
    allow_file: $("allowFile").checked,
    allow_screen: $("allowScreen").checked,
    allow_clipboard: $("allowClipboard").checked,
    allow_power: $("allowPower").checked,
    allow_input: $("allowInput").checked,
  };
  const result = await api("/api/config", { method: "POST", headers: jsonHeaders(), body: JSON.stringify(body) });
  if (result.error) {
    alert(result.error);
    return;
  }
  await refreshPeers();
};

$("manualConnect").onclick = () => {
  connect($("manualHost").value.trim(), Number($("manualPort").value || 52200));
};

$("runCommand").onclick = runCommand;
$("commandInput").addEventListener("keydown", (event) => {
  if (event.key === "Enter") runCommand();
});

document.querySelectorAll(".quick-actions button").forEach((button) => {
  button.onclick = () => postCommand(button.dataset.command);
});

(async function init() {
  await loadConfig();
  await refreshPeers();
  await refreshSessions();
  setInterval(refreshPeers, 3000);
  setInterval(refreshSessions, 3000);
})();
