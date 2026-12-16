export const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";
export const EXTENSION_ZIP_URL = "/nocturne-extension.zip";
export const EXTENSION_API_DOWNLOAD_URL = `${API_BASE}/extension/download`;

export function pingExtension(timeoutMs = 700) {
  return new Promise((resolve) => {
    const messageId = "ping_" + Math.random().toString(36).slice(2, 10);
    let settled = false;

    const cleanup = () => {
      window.removeEventListener("message", listener);
    };

    const listener = (event) => {
      if (
        event.source !== window ||
        event.data?.source !== "EXTENSION_BRIDGE" ||
        event.data?.action !== "PONG_EXTENSION" ||
        event.data?.messageId !== messageId
      ) {
        return;
      }
      if (settled) return;
      settled = true;
      cleanup();
      resolve({ connected: true, version: event.data.version || "1.x" });
    };

    window.addEventListener("message", listener);
    window.postMessage(
      { source: "WEB_APP", action: "PING_EXTENSION", messageId },
      "*"
    );

    setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve({ connected: false, version: null });
    }, timeoutMs);
  });
}

export function fetchTranscriptsFromExtension(
  query,
  { excludeIds = [], limit = 12 } = {}
) {
  return new Promise((resolve, reject) => {
    const messageId = "req_" + Math.random().toString(36).slice(2, 11);

    const timer = setTimeout(() => {
      window.removeEventListener("message", listener);
      reject(new Error("Timeout: The extension bridge took too long to respond."));
    }, 120000);

    const listener = (event) => {
      if (event.source !== window || event.data?.source !== "EXTENSION_BRIDGE") {
        return;
      }
      if (event.data.messageId !== messageId) return;

      clearTimeout(timer);
      window.removeEventListener("message", listener);

      const { response } = event.data;
      if (response && response.status === "success") {
        resolve(response.data);
      } else {
        reject(
          new Error(
            response?.message ||
              "Failed to extract transcripts. Make sure the Nocturne extension is installed and refreshed."
          )
        );
      }
    };

    window.addEventListener("message", listener);

    window.postMessage(
      {
        source: "WEB_APP",
        action: "SEARCH_AND_SCRAPE",
        query,
        excludeIds,
        limit,
        messageId,
      },
      "*"
    );
  });
}

function dispatchSseFrame(rawFrame, handlers) {
  const lines = rawFrame.split(/\r?\n/);
  let eventName = "message";
  const dataLines = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) return;
  let parsed;
  try {
    parsed = JSON.parse(dataLines.join("\n"));
  } catch {
    return;
  }

  switch (eventName) {
    case "session":
      handlers.onSession?.(parsed);
      break;
    case "status":
      handlers.onStatus?.(parsed);
      break;
    case "video":
      handlers.onVideo?.(parsed);
      break;
    case "curated_picks":
      handlers.onCuratedPicks?.(parsed);
      break;
    case "done":
      handlers.onDone?.(parsed);
      break;
    case "error":
      handlers.onError?.(new Error(parsed?.message || "Stream error occurred."));
      break;
    default:
      break;
  }
}

export async function streamSearchEvaluate(payload, handlers = {}, signal) {
  const response = await fetch(`${API_BASE}/api/search/evaluate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });

  if (!response.ok) {
    throw new Error(`Python API returned status ${response.status}`);
  }
  if (!response.body) {
    throw new Error("Streaming response is not supported by this browser.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const frames = buffer.split(/\r?\n\r?\n/);
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      if (frame.trim()) {
        dispatchSseFrame(frame, handlers);
      }
    }
  }

  if (buffer.trim()) {
    dispatchSseFrame(buffer, handlers);
  }
}
