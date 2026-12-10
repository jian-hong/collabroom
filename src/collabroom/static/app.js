const SESSION_KEY = "collabroom.session.v1";

const state = {
  roomId: null,
  token: null,
  you: null,
  room: null,
  lifecycle: "open",
  ws: null,
  reconnectTimer: null,
  scratchpadTimer: null,
  seenMessageIds: new Set(),
  toolElements: new Map(),
};

const el = {
  lobbyView: document.getElementById("lobby-view"),
  workspaceView: document.getElementById("workspace-view"),
  lobbyError: document.getElementById("lobby-error"),
  createForm: document.getElementById("create-room-form"),
  createRoomName: document.getElementById("create-room-name"),
  createDisplayName: document.getElementById("create-display-name"),
  joinForm: document.getElementById("join-room-form"),
  joinInviteCode: document.getElementById("join-invite-code"),
  joinDisplayName: document.getElementById("join-display-name"),
  roomTitle: document.getElementById("room-title"),
  youBadge: document.getElementById("you-badge"),
  copyInviteBtn: document.getElementById("copy-invite-btn"),
  inviteCodeText: document.getElementById("invite-code-text"),
  roomStatePill: document.getElementById("room-state-pill"),
  llmModePill: document.getElementById("llm-mode-pill"),
  toggleLockBtn: document.getElementById("toggle-lock-btn"),
  leaveRoomBtn: document.getElementById("leave-room-btn"),
  exportMdLink: document.getElementById("export-md-link"),
  presenceCount: document.getElementById("presence-count"),
  presenceList: document.getElementById("presence-list"),
  wsStatus: document.getElementById("ws-status"),
  timeline: document.getElementById("timeline"),
  chatForm: document.getElementById("chat-form"),
  chatInput: document.getElementById("chat-input"),
  askAiBtn: document.getElementById("ask-ai-btn"),
  scratchpadMeta: document.getElementById("scratchpad-meta"),
  scratchpadInput: document.getElementById("scratchpad-input"),
  scratchpadSyncHint: document.getElementById("scratchpad-sync-hint"),
  saveScratchpadBtn: document.getElementById("save-scratchpad-btn"),
  uploadCapLabel: document.getElementById("upload-cap-label"),
  uploadForm: document.getElementById("upload-form"),
  fileInput: document.getElementById("file-input"),
  uploadFeedback: document.getElementById("upload-feedback"),
  fileList: document.getElementById("file-list"),
};

function formatBytes(bytes) {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatTime(isoString) {
  if (!isoString) {
    return "";
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function showLobbyError(message) {
  if (!message) {
    el.lobbyError.textContent = "";
    el.lobbyError.classList.add("hidden");
    return;
  }
  el.lobbyError.textContent = message;
  el.lobbyError.classList.remove("hidden");
}

function saveSession(roomId, token) {
  sessionStorage.setItem(SESSION_KEY, JSON.stringify({ roomId, token }));
}

function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}

function scrollTimelineToBottom() {
  el.timeline.scrollTop = el.timeline.scrollHeight;
}

function renderRoomState(roomState) {
  state.lifecycle = roomState.lifecycle || "open";
  const turn = roomState.turn_state || "idle";
  const activeTool = roomState.active_tool;
  let label = `${state.lifecycle} / ${turn}`;
  if (turn === "running_tool" && activeTool) {
    label = `running tool: ${activeTool}`;
  } else if (turn === "thinking") {
    label = "AI thinking...";
  }
  el.roomStatePill.textContent = label;
  el.roomStatePill.dataset.busy = turn !== "idle" ? "true" : "false";

  if (state.you && state.you.role === "host" && state.lifecycle !== "archived") {
    el.toggleLockBtn.classList.remove("hidden");
    el.toggleLockBtn.textContent = state.lifecycle === "locked" ? "Unlock Joins" : "Lock Joins";
  } else {
    el.toggleLockBtn.classList.add("hidden");
  }
}

function renderPresence(participants) {
  el.presenceList.replaceChildren();
  const onlineCount = participants.filter((p) => p.online).length;
  el.presenceCount.textContent = `${onlineCount} online / ${participants.length}`;

  for (const person of participants) {
    const item = document.createElement("li");
    item.className = "presence-item";

    const nameWrap = document.createElement("span");
    nameWrap.className = "presence-name";

    const dot = document.createElement("span");
    dot.className = person.online ? "dot online" : "dot";

    const label = document.createElement("span");
    const suffix = state.you && person.id === state.you.id ? " (you)" : "";
    label.textContent = `${person.display_name}${suffix}`;

    nameWrap.append(dot, label);

    const roleTag = document.createElement("span");
    roleTag.className = "role-tag";
    roleTag.textContent = person.role;

    item.append(nameWrap, roleTag);
    el.presenceList.appendChild(item);
  }
}

function appendMessageCard(msg) {
  if (state.seenMessageIds.has(msg.id)) {
    return;
  }
  state.seenMessageIds.add(msg.id);

  const card = document.createElement("article");
  card.className = `msg-card ${msg.sender_kind}`;

  if (msg.sender_kind === "system") {
    card.textContent = `${msg.content} (${formatTime(msg.created_at)})`;
  } else {
    const meta = document.createElement("div");
    meta.className = "msg-meta";

    const sender = document.createElement("span");
    sender.className = "msg-sender";
    sender.textContent = msg.sender_name;

    const ts = document.createElement("span");
    ts.textContent = formatTime(msg.created_at);

    meta.append(sender, ts);

    const body = document.createElement("div");
    body.className = "msg-body";
    body.textContent = msg.content;

    card.append(meta, body);
  }

  el.timeline.appendChild(card);
  scrollTimelineToBottom();
}

function upsertToolCard(tc) {
  let card = state.toolElements.get(tc.id);
  if (!card) {
    card = document.createElement("article");
    card.className = "tool-card";
    state.toolElements.set(tc.id, card);
    el.timeline.appendChild(card);
  }
  card.dataset.status = tc.status;
  card.replaceChildren();

  const header = document.createElement("div");
  header.className = "tool-header";

  const title = document.createElement("span");
  title.className = "tool-title";
  title.textContent = `tool: ${tc.tool_name} (by ${tc.triggered_by})`;

  const statusBadge = document.createElement("span");
  statusBadge.className = "tool-status";
  statusBadge.textContent =
    tc.status === "running" ? "RUNNING..." : `${tc.status.toUpperCase()} (${tc.duration_ms} ms)`;

  header.append(title, statusBadge);

  const ioBox = document.createElement("div");
  ioBox.className = "tool-io";
  const lines = [`args: ${tc.arguments_json}`];
  if (tc.output_text) {
    lines.push(`out:  ${tc.output_text}`);
  }
  ioBox.textContent = lines.join("\n");

  card.append(header, ioBox);
  scrollTimelineToBottom();
}

function renderScratchpad(pad) {
  el.scratchpadMeta.textContent = `Rev #${pad.revision} by ${pad.updated_by}`;
  if (document.activeElement !== el.scratchpadInput) {
    el.scratchpadInput.value = pad.content;
  } else if (el.scratchpadInput.value !== pad.content) {
    el.scratchpadInput.value = pad.content;
  }
  el.scratchpadSyncHint.textContent = `Synced rev #${pad.revision}`;
}

function renderFiles(files) {
  el.fileList.replaceChildren();
  for (const f of files) {
    appendFileItem(f);
  }
}

function appendFileItem(f) {
  const existing = document.getElementById(`file-row-${f.id}`);
  if (existing) {
    return;
  }
  const li = document.createElement("li");
  li.id = `file-row-${f.id}`;
  li.className = "file-item";

  const link = document.createElement("a");
  link.href = `/api/rooms/${encodeURIComponent(state.roomId)}/files/${encodeURIComponent(f.id)}?token=${encodeURIComponent(state.token)}`;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = f.filename;

  const meta = document.createElement("span");
  meta.className = "sub-meta";
  meta.textContent = `${formatBytes(f.size_bytes)} | ${f.uploader_name}`;

  li.append(link, meta);
  el.fileList.appendChild(li);
}

function renderInitialSnapshot(snapshot) {
  state.room = snapshot.room;
  state.you = snapshot.you || state.you;

  el.roomTitle.textContent = snapshot.room.name;
  if (state.you) {
    el.youBadge.textContent = `${state.you.display_name} (${state.you.role})`;
  }
  el.inviteCodeText.textContent = snapshot.room.invite_code;
  if (el.exportMdLink && state.roomId && state.token) {
    el.exportMdLink.href = `/api/rooms/${encodeURIComponent(state.roomId)}/export?format=md&token=${encodeURIComponent(state.token)}`;
  }

  if (snapshot.capabilities) {
    el.llmModePill.textContent = snapshot.capabilities.model;
    el.uploadCapLabel.textContent = `Max ${formatBytes(snapshot.capabilities.max_upload_bytes)}`;
  }

  renderRoomState(snapshot.state);
  renderPresence(snapshot.participants || []);
  renderScratchpad(snapshot.scratchpad);
  renderFiles(snapshot.files || []);

  el.timeline.replaceChildren();
  state.seenMessageIds.clear();
  state.toolElements.clear();

  const combined = [];
  for (const m of snapshot.messages || []) {
    combined.push({ kind: "msg", created_at: m.created_at, item: m });
  }
  for (const t of snapshot.tool_calls || []) {
    combined.push({ kind: "tool", created_at: t.created_at, item: t });
  }
  combined.sort((a, b) => a.created_at.localeCompare(b.created_at));

  for (const entry of combined) {
    if (entry.kind === "msg") {
      appendMessageCard(entry.item);
    } else {
      upsertToolCard(entry.item);
    }
  }
}

function connectWebSocket() {
  if (state.ws) {
    state.ws.close();
    state.ws = null;
  }
  clearTimeout(state.reconnectTimer);

  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${proto}//${window.location.host}/ws/rooms/${encodeURIComponent(state.roomId)}?token=${encodeURIComponent(state.token)}`;
  const ws = new WebSocket(url);
  state.ws = ws;
  el.wsStatus.textContent = "Connecting...";

  ws.addEventListener("open", () => {
    el.wsStatus.textContent = "Live";
  });

  ws.addEventListener("message", (evt) => {
    const payload = JSON.parse(evt.data);
    if (payload.type === "room.snapshot") {
      renderInitialSnapshot(payload);
    } else if (payload.type === "presence.updated") {
      renderPresence(payload.participants);
    } else if (payload.type === "room.state") {
      renderRoomState(payload.state);
    } else if (payload.type === "chat.message") {
      appendMessageCard(payload.message);
    } else if (payload.type === "tool.started" || payload.type === "tool.completed") {
      upsertToolCard(payload.tool_call);
    } else if (payload.type === "scratchpad.updated") {
      renderScratchpad(payload.scratchpad);
    } else if (payload.type === "file.uploaded") {
      appendFileItem(payload.file);
    } else if (payload.type === "error") {
      el.scratchpadSyncHint.textContent = payload.detail || "Workspace error";
    }
  });

  ws.addEventListener("close", (evt) => {
    if (!state.roomId) {
      return;
    }
    if (evt.code === 4401 || evt.code === 4403 || evt.code === 4404) {
      leaveWorkspace("Session expired or room unavailable.");
      return;
    }
    el.wsStatus.textContent = "Reconnecting...";
    state.reconnectTimer = setTimeout(connectWebSocket, 1500);
  });
}

function enterWorkspace(roomId, token, participant) {
  state.roomId = roomId;
  state.token = token;
  if (participant) {
    state.you = participant;
  }
  saveSession(roomId, token);
  showLobbyError("");
  el.lobbyView.classList.add("hidden");
  el.workspaceView.classList.remove("hidden");
  connectWebSocket();
}

function leaveWorkspace(errorMsg = "") {
  clearTimeout(state.reconnectTimer);
  state.roomId = null;
  state.token = null;
  state.you = null;
  clearSession();
  if (state.ws) {
    state.ws.close();
    state.ws = null;
  }
  el.workspaceView.classList.add("hidden");
  el.lobbyView.classList.remove("hidden");
  showLobbyError(errorMsg);
}

async function apiJson(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.token) {
    headers.Authorization = `Bearer ${state.token}`;
  }
  if (options.body && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(path, { ...options, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data;
}

function sendChatMessage(askAi) {
  const content = el.chatInput.value.trim();
  if (!content || !state.ws || state.ws.readyState !== WebSocket.OPEN) {
    return;
  }
  state.ws.send(JSON.stringify({ type: "chat.send", content, ask_ai: askAi }));
  el.chatInput.value = "";
  el.chatInput.focus();
}

function pushScratchpadUpdate() {
  if (!state.ws || state.ws.readyState !== WebSocket.OPEN) {
    return;
  }
  el.scratchpadSyncHint.textContent = "Saving...";
  state.ws.send(
    JSON.stringify({
      type: "scratchpad.update",
      content: el.scratchpadInput.value,
    }),
  );
}

el.createForm.addEventListener("submit", async (evt) => {
  evt.preventDefault();
  showLobbyError("");
  try {
    const res = await apiJson("/api/rooms", {
      method: "POST",
      body: JSON.stringify({
        name: el.createRoomName.value.trim(),
        display_name: el.createDisplayName.value.trim(),
      }),
    });
    enterWorkspace(res.room.id, res.token, res.participant);
  } catch (err) {
    showLobbyError(err.message);
  }
});

el.joinForm.addEventListener("submit", async (evt) => {
  evt.preventDefault();
  showLobbyError("");
  try {
    const res = await apiJson("/api/rooms/join", {
      method: "POST",
      body: JSON.stringify({
        invite_code: el.joinInviteCode.value.trim(),
        display_name: el.joinDisplayName.value.trim(),
      }),
    });
    enterWorkspace(res.room.id, res.token, res.participant);
  } catch (err) {
    showLobbyError(err.message);
  }
});

el.copyInviteBtn.addEventListener("click", async () => {
  if (!state.room) {
    return;
  }
  try {
    await navigator.clipboard.writeText(state.room.invite_code);
    el.inviteCodeText.textContent = "Copied!";
    setTimeout(() => {
      if (state.room) {
        el.inviteCodeText.textContent = state.room.invite_code;
      }
    }, 1200);
  } catch {
    // Clipboard API may be blocked in non-HTTPS contexts; invite code remains visible.
  }
});

el.toggleLockBtn.addEventListener("click", async () => {
  if (!state.roomId) {
    return;
  }
  const target = state.lifecycle === "locked" ? "open" : "locked";
  try {
    const res = await apiJson(`/api/rooms/${encodeURIComponent(state.roomId)}/lifecycle`, {
      method: "PATCH",
      body: JSON.stringify({ lifecycle: target }),
    });
    renderRoomState(res.state);
  } catch (err) {
    el.scratchpadSyncHint.textContent = err.message;
  }
});

el.leaveRoomBtn.addEventListener("click", () => {
  leaveWorkspace("");
});

el.chatForm.addEventListener("submit", (evt) => {
  evt.preventDefault();
  sendChatMessage(false);
});

el.askAiBtn.addEventListener("click", () => {
  sendChatMessage(true);
});

for (const chip of document.querySelectorAll(".chip[data-prompt]")) {
  chip.addEventListener("click", () => {
    el.chatInput.value = chip.dataset.prompt || "";
    el.chatInput.focus();
  });
}

el.scratchpadInput.addEventListener("input", () => {
  el.scratchpadSyncHint.textContent = "Editing...";
  clearTimeout(state.scratchpadTimer);
  state.scratchpadTimer = setTimeout(pushScratchpadUpdate, 450);
});

el.saveScratchpadBtn.addEventListener("click", () => {
  clearTimeout(state.scratchpadTimer);
  pushScratchpadUpdate();
});

el.uploadForm.addEventListener("submit", async (evt) => {
  evt.preventDefault();
  const chosen = el.fileInput.files && el.fileInput.files[0];
  if (!chosen || !state.roomId) {
    return;
  }
  const formData = new FormData();
  formData.append("file", chosen);
  el.uploadFeedback.textContent = "Uploading...";
  try {
    const res = await apiJson(`/api/rooms/${encodeURIComponent(state.roomId)}/files`, {
      method: "POST",
      body: formData,
    });
    appendFileItem(res.file);
    el.fileInput.value = "";
    el.uploadFeedback.textContent = `Uploaded ${res.file.filename}`;
  } catch (err) {
    el.uploadFeedback.textContent = err.message;
  }
});

const savedRaw = sessionStorage.getItem(SESSION_KEY);
if (savedRaw) {
  try {
    const saved = JSON.parse(savedRaw);
    if (saved.roomId && saved.token) {
      enterWorkspace(saved.roomId, saved.token, null);
    }
  } catch {
    clearSession();
  }
}
