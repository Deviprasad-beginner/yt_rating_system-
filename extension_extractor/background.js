// background.js - Service Worker
// Client-side YouTube transcript extractor using youtubei/v1/player inside a youtube.com tab context.

chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (request.action === "SEARCH_AND_SCRAPE") {
    handleSearchAndScrape(request.query, request.excludeIds || [], request.limit || 12)
      .then((results) => sendResponse({ status: "success", data: results }))
      .catch((err) => sendResponse({ status: "error", message: err.message }));
    return true;
  }

  if (request.action === "EXTRACT_SINGLE_TRANSCRIPT") {
    handleSingleVideoExtract(request.videoId, request.tabId)
      .then((transcript) => sendResponse({ status: "success", text: transcript }))
      .catch((err) => sendResponse({ status: "error", message: err.message }));
    return true;
  }
});

function decodeHtmlEntities(str) {
  if (!str) return "";
  return str
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&#(\d+);/g, (_, dec) => String.fromCharCode(Number(dec)))
    .replace(/\\u0026/g, "&");
}

function waitForTabComplete(tabId, timeoutMs = 8000) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      chrome.tabs.onUpdated.removeListener(onUpdated);
      clearTimeout(timer);
      resolve();
    };

    const onUpdated = (updatedId, changeInfo) => {
      if (updatedId === tabId && changeInfo.status === "complete") {
        finish();
      }
    };

    const timer = setTimeout(finish, timeoutMs);
    chrome.tabs.onUpdated.addListener(onUpdated);

    chrome.tabs.get(tabId, (tab) => {
      if (chrome.runtime.lastError || (tab && tab.status === "complete")) {
        finish();
      }
    });
  });
}

async function fetchVideoMetadata(videoId) {
  const watchRes = await fetch(`https://www.youtube.com/watch?v=${videoId}`);
  const watchHtml = await watchRes.text();

  // Skip YouTube Shorts, ultra-short clips (< 90s), and unlisted videos (most YouTube ads are unlisted)
  if (
    watchHtml.includes(`/shorts/${videoId}`) ||
    watchHtml.includes('"isUnlisted":true')
  ) {
    return null;
  }
  const lenMatch = watchHtml.match(/"lengthSeconds":"(\d+)"/);
  const durationSec = lenMatch ? Number(lenMatch[1]) : 0;
  if (durationSec > 0 && durationSec < 90) {
    return null;
  }

  const titleMatch = watchHtml.match(/<title>(.*?) - YouTube<\/title>/);
  const title = titleMatch ? decodeHtmlEntities(titleMatch[1]) : `Video ${videoId}`;

  const channelMatch = watchHtml.match(/"ownerChannelName":"([^"]+)"/);
  const channel = channelMatch ? decodeHtmlEntities(channelMatch[1]) : "Unknown Channel";

  const apiMatch = watchHtml.match(/"INNERTUBE_API_KEY":"([^"]+)"/);
  const apiKey = apiMatch ? apiMatch[1] : null;
  if (!apiKey) return null;

  return {
    id: videoId,
    title,
    channel,
    durationSec,
    thumbnailUrl: `https://img.youtube.com/vi/${videoId}/hqdefault.jpg`,
    apiKey,
  };
}

function isSponsoredVideoRenderer(vr) {
  if (!vr || !vr.videoId) return true;
  const url =
    vr.navigationEndpoint?.commandMetadata?.webCommandMetadata?.url || "";
  if (
    url.startsWith("/shorts/") ||
    url.includes("googleadservices") ||
    url.includes("/aclk")
  ) {
    return true;
  }
  const badgeText = JSON.stringify(vr.badges || []).toLowerCase();
  if (badgeText.includes("sponsored") || badgeText.includes("style_type_ad")) {
    return true;
  }
  const ownerBadgeText = JSON.stringify(vr.ownerBadges || []).toLowerCase();
  if (ownerBadgeText.includes("sponsored")) {
    return true;
  }
  return false;
}

/**
 * Keep YouTube's top 3 organic picks and spread remaining slots evenly across
 * the deeper pool so hidden gems compete alongside mainstream results.
 */
function stratifiedSampleIds(pool, limit) {
  if (pool.length <= limit) return pool;
  const topKeep = Math.min(3, limit);
  const picked = pool.slice(0, topKeep);
  const rest = pool.slice(topKeep);
  const remaining = limit - topKeep;
  if (remaining <= 0 || rest.length === 0) return picked;

  if (rest.length <= remaining) {
    return picked.concat(rest);
  }
  for (let i = 0; i < remaining; i++) {
    const idx = Math.floor((i * (rest.length - 1)) / Math.max(1, remaining - 1));
    picked.push(rest[idx]);
  }
  return picked;
}

function extractOrganicSearchVideoIds(searchHtml, limit = 15, excludeSet = new Set()) {
  const pool = [];
  const seen = new Set();
  const maxPool = Math.max(limit * 3, 35);

  // Extract ytInitialData JSON so we only pick organic videoRenderer results (skipping ads & Shorts)
  const dataMatch = searchHtml.match(/(?:var\s+)?ytInitialData\s*=\s*(\{.*?\});<\/script>/);
  if (dataMatch) {
    try {
      const ytData = JSON.parse(dataMatch[1]);
      const sections =
        ytData?.contents?.twoColumnSearchResultsRenderer?.primaryContents
          ?.sectionListRenderer?.contents || [];

      for (const section of sections) {
        const items = section?.itemSectionRenderer?.contents || [];
        for (const item of items) {
          // Skip adSlotRenderer, promotedSparklesWebRenderer, searchPyvRenderer, reelShelfRenderer, etc.
          if (item?.adSlotRenderer || item?.promotedSparklesWebRenderer || item?.searchPyvRenderer) {
            continue;
          }
          const vr = item?.videoRenderer;
          if (isSponsoredVideoRenderer(vr)) continue;
          if (!seen.has(vr.videoId) && !excludeSet.has(vr.videoId)) {
            seen.add(vr.videoId);
            pool.push(vr.videoId);
            if (pool.length >= maxPool) break;
          }
        }
        if (pool.length >= maxPool) break;
      }
    } catch {
      // Fallback below if YouTube changes ytInitialData wrapper
    }
  }

  if (pool.length === 0) {
    const videoIdMatches = [
      ...searchHtml.matchAll(/"videoRenderer":\{"videoId":"([a-zA-Z0-9_-]{11})"/g),
    ];
    for (const m of videoIdMatches) {
      const prefix = searchHtml.slice(Math.max(0, m.index - 250), m.index);
      if (
        prefix.includes("adSlotRenderer") ||
        prefix.includes("promotedSparkles") ||
        prefix.includes("searchPyvRenderer")
      ) {
        continue;
      }
      if (!seen.has(m[1]) && !excludeSet.has(m[1])) {
        seen.add(m[1]);
        pool.push(m[1]);
        if (pool.length >= maxPool) break;
      }
    }
  }

  return stratifiedSampleIds(pool, limit);
}

async function extractTranscriptsInTab(tabId, candidates) {
  const results = await chrome.scripting.executeScript({
    target: { tabId },
    func: async (videosData) => {
      const promises = videosData.map(async (meta) => {
        try {
          const payload = {
            context: {
              client: { clientName: "ANDROID", clientVersion: "20.10.38" },
            },
            videoId: meta.id,
          };

          const res = await fetch(
            `https://www.youtube.com/youtubei/v1/player?key=${meta.apiKey}`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(payload),
            }
          );
          if (!res.ok) return null;

          const data = await res.json();
          const captions =
            data.captions?.playerCaptionsTracklistRenderer?.captionTracks;
          if (!Array.isArray(captions) || captions.length === 0) return null;

          const engTrack =
            captions.find((c) => c.languageCode === "en") ||
            captions.find((c) => c.languageCode?.startsWith("en")) ||
            captions.find((c) => {
              const label =
                c.name?.simpleText ||
                c.name?.runs?.map((r) => r.text).join("") ||
                "";
              return label.toLowerCase().includes("english");
            });

          if (!engTrack?.baseUrl) return null;

          const subUrl =
            engTrack.baseUrl.replace(/&fmt=[^&]+/g, "") + "&fmt=json3";
          const subRes = await fetch(subUrl);
          if (!subRes.ok) return null;

          const subText = await subRes.text();
          if (!subText || subText.length < 10) return null;

          const subData = JSON.parse(subText);
          let transcript = "";
          const segments = [];
          if (Array.isArray(subData.events)) {
            for (const e of subData.events) {
              if (!e.segs) continue;
              const segText = e.segs
                .map((s) => s.utf8)
                .join("")
                .replace(/\s+/g, " ")
                .trim();
              if (!segText) continue;
              segments.push({
                start_sec: Math.max(0, Math.floor((e.tStartMs || 0) / 1000)),
                text: segText,
              });
            }
            transcript = segments.map((s) => s.text).join(" ").trim();
          }

          if (transcript.length < 50) return null;
          return {
            id: meta.id,
            title: meta.title,
            channel: meta.channel,
            duration_sec: meta.durationSec || 0,
            thumbnail_url: meta.thumbnailUrl,
            transcript,
            segments,
          };
        } catch {
          return null;
        }
      });

      return await Promise.all(promises);
    },
    args: [candidates],
  });

  return (results?.[0]?.result || []).filter((item) => item !== null);
}

async function handleSingleVideoExtract(videoId, preferredTabId) {
  if (!videoId) {
    throw new Error("Missing YouTube video ID.");
  }
  const meta = await fetchVideoMetadata(videoId);
  if (!meta) {
    throw new Error("Could not extract YouTube player metadata for this video.");
  }

  let targetTabId = preferredTabId;
  let createdTab = false;
  if (!targetTabId) {
    const tab = await chrome.tabs.create({
      url: `https://www.youtube.com/watch?v=${videoId}`,
      active: false,
    });
    targetTabId = tab.id;
    createdTab = true;
    await waitForTabComplete(targetTabId);
  }

  try {
    const extracted = await extractTranscriptsInTab(targetTabId, [meta]);
    if (extracted.length === 0) {
      throw new Error("No English transcript available for this video.");
    }
    return extracted[0].transcript;
  } finally {
    if (createdTab && targetTabId) {
      chrome.tabs.remove(targetTabId).catch(() => {});
    }
  }
}

async function handleSearchAndScrape(query, excludeIds = [], limit = 12) {
  const excludeSet = new Set(Array.isArray(excludeIds) ? excludeIds : []);
  const encodedQuery = encodeURIComponent(query);
  // Always combine default Videos-only results with a deeper discovery pass
  // so stratified sampling mixes YouTube top picks with buried/classic gems.
  const searchPasses = [
    `https://www.youtube.com/results?search_query=${encodedQuery}&sp=EgIQAQ%253D%253D`,
    `https://www.youtube.com/results?search_query=${encodeURIComponent(query + " explained tutorial")}&sp=EgIQAQ%253D%253D`,
  ];
  if (excludeSet.size > 0) {
    searchPasses.push(
      `https://www.youtube.com/results?search_query=${encodedQuery}&sp=EgIYAw%253D%253D`,
      `https://www.youtube.com/results?search_query=${encodedQuery}&sp=CAM%253D`
    );
  }

  let sawConsentBlock = false;
  const pooledIds = [];
  const poolSeen = new Set(excludeSet);

  const htmlPages = await Promise.all(
    searchPasses.map((url) =>
      fetch(url)
        .then((r) => r.text())
        .catch(() => "")
    )
  );

  for (const searchHtml of htmlPages) {
    if (!searchHtml) continue;
    if (searchHtml.includes("consent.youtube.com")) {
      sawConsentBlock = true;
    }
    const foundIds = extractOrganicSearchVideoIds(searchHtml, 30, poolSeen);
    for (const id of foundIds) {
      if (!poolSeen.has(id)) {
        poolSeen.add(id);
        pooledIds.push(id);
      }
    }
  }

  const collectedIds = stratifiedSampleIds(pooledIds, limit);

  if (collectedIds.length === 0) {
    if (sawConsentBlock) {
      throw new Error(
        "YouTube blocked with Cookie Consent. Open YouTube in a tab and accept cookies first."
      );
    }
    if (excludeIds.length > 0) {
      return [];
    }
    throw new Error("Could not find any video IDs on the search page.");
  }

  const metadataResults = await Promise.all(
    collectedIds.map((id) => fetchVideoMetadata(id).catch(() => null))
  );
  const candidates = metadataResults.filter((r) => r !== null);

  if (candidates.length === 0) {
    if (excludeIds.length > 0) return [];
    throw new Error(
      `Scanned ${collectedIds.length} videos, none were accessible.`
    );
  }

  let ytTab = null;
  let createdTab = false;
  try {
    const tabs = await chrome.tabs.query({ url: "*://*.youtube.com/*" });
    if (tabs.length > 0) {
      ytTab = tabs[0];
    } else {
      ytTab = await chrome.tabs.create({
        url: "https://www.youtube.com/",
        active: false,
      });
      createdTab = true;
      await waitForTabComplete(ytTab.id);
    }

    const extracted = await extractTranscriptsInTab(ytTab.id, candidates);
    if (extracted.length === 0) {
      if (excludeIds.length > 0) return [];
      throw new Error(
        `Execution fetched 0 transcripts successfully out of ${candidates.length} attempts.`
      );
    }

    return extracted;
  } finally {
    if (createdTab && ytTab) {
      chrome.tabs.remove(ytTab.id).catch(() => {});
    }
  }
}
