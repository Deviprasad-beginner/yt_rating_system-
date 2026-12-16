// content.js - The Invisible Bridge
// Injected into the React Web App to pass messages to the background worker securely.

window.addEventListener("message", (event) => {
  // Only accept messages from our own Web App
  if (event.source !== window || event.data?.source !== "WEB_APP") return;

  if (event.data.action === "PING_EXTENSION") {
    window.postMessage(
      {
        source: "EXTENSION_BRIDGE",
        action: "PONG_EXTENSION",
        messageId: event.data.messageId,
        version: chrome.runtime.getManifest().version,
      },
      "*"
    );
    return;
  }

  if (event.data.action === "SEARCH_AND_SCRAPE") {
    chrome.runtime.sendMessage(
      {
        action: "SEARCH_AND_SCRAPE",
        query: event.data.query,
        excludeIds: Array.isArray(event.data.excludeIds) ? event.data.excludeIds : [],
        limit: typeof event.data.limit === "number" ? event.data.limit : 12,
      },
      (response) => {
        if (chrome.runtime.lastError) {
          window.postMessage(
            {
              source: "EXTENSION_BRIDGE",
              messageId: event.data.messageId,
              response: {
                status: "error",
                message: chrome.runtime.lastError.message,
              },
            },
            "*"
          );
          return;
        }

        window.postMessage(
          {
            source: "EXTENSION_BRIDGE",
            messageId: event.data.messageId,
            response: response,
          },
          "*"
        );
      }
    );
  }
});
