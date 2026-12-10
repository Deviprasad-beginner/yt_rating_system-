document.getElementById("scoreBtn").addEventListener("click", async () => {
  const statusDiv = document.getElementById("status");
  const resultsDiv = document.getElementById("results");

  statusDiv.innerText = "Extracting transcript...";
  resultsDiv.style.display = "none";

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

  if (!tab || !tab.url || !tab.url.includes("youtube.com/watch")) {
    statusDiv.innerText = "Please navigate to a YouTube video page.";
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

      statusDiv.innerText = "Scoring transcript with local model...";

      try {
        const apiRes = await fetch("http://localhost:8000/score", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: response.text }),
        });

        if (!apiRes.ok) {
          throw new Error(`Server returned status ${apiRes.status}`);
        }

        const scores = await apiRes.json();

        document.getElementById("authenticityVal").innerText = `${scores.domain_authenticity_score}/10`;
        document.getElementById("depthVal").innerText = `${scores.conceptual_depth_score}/10`;
        document.getElementById("actionabilityVal").innerText = `${scores.practical_actionability_score}/10`;
        document.getElementById("densityVal").innerText = `${scores.content_density_score}/10`;

        resultsDiv.style.display = "flex";
        statusDiv.innerText = "Analysis Complete";
      } catch (err) {
        statusDiv.innerText = "Error contacting FastAPI server at localhost:8000.";
        console.error(err);
      }
    }
  );
});
