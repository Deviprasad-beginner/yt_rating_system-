import { API_BASE } from "./extensionBridge";

async function apiJson(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data?.detail || `API returned status ${res.status}`);
  }
  return data;
}

export async function fetchRagStatus() {
  return apiJson("/api/rag/status");
}

export async function exportFolder(folderId, userId) {
  return apiJson(
    `/api/folders/${encodeURIComponent(folderId)}/export?user_id=${encodeURIComponent(
      userId || "anonymous"
    )}`,
    { method: "POST" }
  );
}

export async function fetchAnalyzedVideos(search = "", limit = 40) {
  const data = await apiJson(
    `/api/videos/analyzed?q=${encodeURIComponent(search)}&limit=${limit}`
  );
  return data.videos || [];
}

export async function fetchFolders(userId) {
  const data = await apiJson(
    `/api/folders?user_id=${encodeURIComponent(userId || "anonymous")}`
  );
  return data.folders || [];
}

export async function createFolder(userId, name) {
  const data = await apiJson("/api/folders", {
    method: "POST",
    body: JSON.stringify({ user_id: userId || "anonymous", name }),
  });
  return data.folder;
}

export async function deleteFolder(folderId, userId) {
  return apiJson(
    `/api/folders/${encodeURIComponent(folderId)}?user_id=${encodeURIComponent(
      userId || "anonymous"
    )}`,
    { method: "DELETE" }
  );
}

export async function addVideosToFolder(folderId, userId, videoIds) {
  const data = await apiJson(
    `/api/folders/${encodeURIComponent(folderId)}/videos`,
    {
      method: "POST",
      body: JSON.stringify({
        user_id: userId || "anonymous",
        video_ids: videoIds,
      }),
    }
  );
  return data.folder;
}

export async function removeVideoFromFolder(folderId, videoId, userId) {
  const data = await apiJson(
    `/api/folders/${encodeURIComponent(folderId)}/videos/${encodeURIComponent(
      videoId
    )}?user_id=${encodeURIComponent(userId || "anonymous")}`,
    { method: "DELETE" }
  );
  return data.folder;
}

export async function fetchFolderMessages(folderId, userId) {
  return apiJson(
    `/api/folders/${encodeURIComponent(
      folderId
    )}/messages?user_id=${encodeURIComponent(userId || "anonymous")}`
  );
}

export async function sendFolderChat(
  folderId,
  userId,
  message,
  action = null,
  provider = "auto",
  apiKey = ""
) {
  return apiJson(`/api/folders/${encodeURIComponent(folderId)}/chat`, {
    method: "POST",
    body: JSON.stringify({
      user_id: userId || "anonymous",
      message: message || "",
      action,
      provider,
      api_key: apiKey || null,
    }),
  });
}

export async function streamFolderChat(
  { folderId, userId, message = "", action = null, provider = "auto", apiKey = "" },
  handlers = {}
) {
  const res = await fetch(
    `${API_BASE}/api/folders/${encodeURIComponent(folderId)}/chat/stream`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: userId || "anonymous",
        message,
        action,
        provider,
        api_key: apiKey || null,
      }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err?.detail || `API returned status ${res.status}`);
  }
  if (!res.body) {
    throw new Error("Streaming response not supported by this browser.");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const handleFrame = (rawFrame) => {
    const lines = rawFrame.split(/\r?\n/);
    let eventName = "message";
    const dataLines = [];
    for (const line of lines) {
      if (!line || line.startsWith(":")) continue;
      if (line.startsWith("event:")) eventName = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
    }
    if (dataLines.length === 0) return;
    let parsed;
    try {
      parsed = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    if (eventName === "user_message") handlers.onUserMessage?.(parsed.user_message);
    else if (eventName === "status") handlers.onStatus?.(parsed.message);
    else if (eventName === "token") handlers.onToken?.(parsed.token);
    else if (eventName === "done") handlers.onDone?.(parsed);
    else if (eventName === "error") {
      throw new Error(parsed?.message || "Chat stream error.");
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split(/\r?\n\r?\n/);
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      if (frame.trim()) handleFrame(frame);
    }
  }
  if (buffer.trim()) handleFrame(buffer);
}
