const DEFAULT_API_BASE = "http://localhost:8000";
const STORAGE_KEY = "yt_rating_api_base";

function getApiBase() {
  const saved = localStorage.getItem(STORAGE_KEY) || "";
  return saved.trim().replace(/\/+$/, "") || DEFAULT_API_BASE;
}

function getTone(score) {
  if (score >= 8.0) return "#10b981";
  if (score >= 5.0) return "#f59e0b";
  return "#ef4444";
}

function renderScoreCircle(container, score) {
  const clamped = Math.max(0, Math.min(10, Number(score) || 0));
  const pct = Math.round(clamped * 10);
  const size = 48;
  const stroke = 4;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const filled = (pct / 100) * c;
  const cx = size / 2;
  const tone = getTone(clamped);

  container.innerHTML = `
    <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
      <circle cx="${cx}" cy="${cx}" r="${r}" fill="none" stroke="rgba(255,255,255,0.14)" stroke-width="${stroke}"></circle>
      <circle cx="${cx}" cy="${cx}" r="${r}" fill="none" stroke="${tone}" stroke-width="${stroke}"
        stroke-dasharray="${filled.toFixed(1)} ${c.toFixed(1)}" stroke-linecap="round"
        transform="rotate(-90 ${cx} ${cx})"></circle>
    </svg>
    <span>${clamped.toFixed(1)}</span>
  `;
}

const settingsBtn = document.getElementById("settingsBtn");
const settingsPanel = document.getElementById("settingsPanel");
const apiUrlInput = document.getElementById("apiUrlInput");
const saveApiBtn = document.getElementById("saveApiBtn");
const statusDiv = document.getElementById("status");
const resultsDiv = document.getElementById("results");

apiUrlInput.value = getApiBase();

settingsBtn.addEventListener("click", () => {
  settingsPanel.hidden = !settingsPanel.hidden;
});

saveApiBtn.addEventListener("click", () => {
  const val = apiUrlInput.value.trim().replace(/\/+$/, "");
  if (val) {
    localStorage.setItem(STORAGE_KEY, val);
    statusDiv.innerText = `Saved API: ${val}`;
  } else {
    localStorage.removeItem(STORAGE_KEY);
    apiUrlInput.value = DEFAULT_API_BASE;
    statusDiv.innerText = "Reset to localhost:8000";
  }
  settingsPanel.hidden = true;
});

document.getElementById("scoreBtn").addEventListener("click", async () => {
  statusDiv.innerText = "Extracting transcript...";
  resultsDiv.hidden = true;

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.url || !tab.url.includes("youtube.com/watch")) {
    statusDiv.innerText = "Navigate to a YouTube video page first.";
    return;
  }

  let videoId = null;
  try {
    videoId = new URL(tab.url).searchParams.get("v");
  } catch {
    videoId = null;
  }

  if (!videoId) {
    statusDiv.innerText = "Could not detect a video ID in this URL.";
    return;
  }

  chrome.runtime.sendMessage(
    { action: "EXTRACT_SINGLE_TRANSCRIPT", videoId, tabId: tab.id },
    async (response) => {
      if (chrome.runtime.lastError || !response || response.status === "error") {
        statusDiv.innerText =
          response?.message ||
          chrome.runtime.lastError?.message ||
          "Failed to extract transcript.";
        return;
      }

      const apiBase = getApiBase();
      statusDiv.innerText = "Scoring transcript...";

      try {
        const apiRes = await fetch(`${apiBase}/score`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: response.text }),
        });

        if (!apiRes.ok) {
          throw new Error(`API returned status ${apiRes.status}`);
        }

        const scores = await apiRes.json();
        const avg =
          (Number(scores.domain_authenticity_score) +
            Number(scores.conceptual_depth_score) +
            Number(scores.practical_actionability_score) +
            Number(scores.content_density_score)) /
          4;

        renderScoreCircle(document.getElementById("scoreCircle"), avg);
        document.getElementById("overallPct").innerText = `${Math.round(avg * 10)}%`;

        document.getElementById("authenticityVal").innerText = `${scores.domain_authenticity_score}/10`;
        document.getElementById("depthVal").innerText = `${scores.conceptual_depth_score}/10`;
        document.getElementById("actionabilityVal").innerText = `${scores.practical_actionability_score}/10`;
        document.getElementById("densityVal").innerText = `${scores.content_density_score}/10`;

        resultsDiv.hidden = false;
        statusDiv.innerText = "Analysis complete";
      } catch (err) {
        statusDiv.innerText = `Error: ${err.message}`;
      }
    }
  );
});
