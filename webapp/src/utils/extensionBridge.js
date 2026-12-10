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

export function fetchTranscriptsFromExtension(query) {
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
        messageId,
      },
      "*"
    );
  });
}
