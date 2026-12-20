import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Award,
  BookOpen,
  Check,
  CheckCircle2,
  Clock,
  Database,
  Download,
  ExternalLink,
  FolderPlus,
  LogOut,
  PlusCircle,
  Search,
  Sparkles,
} from "lucide-react";
import { onAuthStateChanged, signOut } from "firebase/auth";
import "./index.css";
import { auth } from "./firebase";
import LoginPage from "./components/LoginPage";
import NotebookWorkspace from "./components/NotebookWorkspace";
import {
  EXTENSION_ZIP_URL,
  fetchTranscriptsFromExtension,
  pingExtension,
  streamSearchEvaluate,
} from "./utils/extensionBridge";
import {
  addVideosToFolder,
  createFolder,
  fetchAnalyzedVideos,
  fetchFolders,
} from "./utils/notebookApi";

function decodeHtml(str) {
  if (!str) return "";
  return str
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&#(\d+);/g, (_, dec) => String.fromCharCode(Number(dec)));
}

function formatDuration(seconds) {
  const sec = Number(seconds) || 0;
  if (sec <= 0) return null;
  const hrs = Math.floor(sec / 3600);
  const mins = Math.floor((sec % 3600) / 60);
  const rem = sec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(rem)}` : `${mins}:${pad(rem)}`;
}

const MOOD_FILTERS = [
  {
    id: "all",
    label: "All Moods",
    scoreFn: (v, sortMode) => getCombinedScore(v, sortMode),
  },
  {
    id: "deep_study",
    label: "Deep Study",
    scoreFn: (v) =>
      0.55 * (v.scores?.conceptual_depth_score ?? 0) +
      0.45 * (v.scores?.domain_authenticity_score ?? 0),
  },
  {
    id: "quick_practical",
    label: "Quick & Practical",
    scoreFn: (v) =>
      0.55 * (v.scores?.practical_actionability_score ?? 0) +
      0.45 * (v.scores?.content_density_score ?? 0) +
      (v.duration_sec > 0 && v.duration_sec <= 2100 ? 0.6 : 0),
  },
  {
    id: "high_signal",
    label: "High Signal",
    scoreFn: (v) =>
      0.65 * (v.scores?.content_density_score ?? 0) +
      0.35 * (v.scores?.conceptual_depth_score ?? 0),
  },
  {
    id: "light_explore",
    label: "Light Explore",
    scoreFn: (v) =>
      0.6 * (v.scores?.practical_actionability_score ?? 0) +
      0.4 * (v.scores?.domain_authenticity_score ?? 0) +
      (v.duration_sec > 0 && v.duration_sec <= 1500 ? 1.2 : 0),
  },
];

function getScoreColor(score) {
  if (score >= 8.0) return "var(--score-excellent)";
  if (score >= 5.0) return "var(--score-good)";
  return "var(--score-poor)";
}

/**
 * Minimal two-color percentage ring displaying a 0-10 score inside a circle.
 */
function ScoreCircle({ score, size = 46, strokeWidth = 4 }) {
  const numeric = Number(score) || 0;
  const clamped = Math.max(0, Math.min(10, numeric));
  const pct = Math.round(clamped * 10);
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const filled = (pct / 100) * circumference;
  const center = size / 2;
  const tone = getScoreColor(clamped);

  return (
    <div
      className="score-circle"
      style={{ width: size, height: size }}
      title={`${clamped.toFixed(1)}/10 (${pct}%)`}
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle
          cx={center}
          cy={center}
          r={radius}
          fill="none"
          stroke="rgba(255, 255, 255, 0.14)"
          strokeWidth={strokeWidth}
        />
        <circle
          cx={center}
          cy={center}
          r={radius}
          fill="none"
          stroke={tone}
          strokeWidth={strokeWidth}
          strokeDasharray={`${filled.toFixed(1)} ${circumference.toFixed(1)}`}
          strokeLinecap="round"
          transform={`rotate(-90 ${center} ${center})`}
        />
      </svg>
      <span className="score-circle-value">{clamped.toFixed(1)}</span>
    </div>
  );
}

function getCombinedScore(video, sortMode) {
  const quality =
    video.quality_score ??
    video.quality_avg ??
    (video.scores.conceptual_depth_score +
      video.scores.content_density_score +
      video.scores.domain_authenticity_score +
      video.scores.practical_actionability_score) /
      4;

  if (sortMode === "quality") return quality;
  const relevance = video.relevance_score ?? quality;
  return 0.65 * quality + 0.35 * relevance;
}

function mergeCuratedPicksAcrossSession(allVideos, backendPicks) {
  if (!allVideos || allVideos.length === 0) return backendPicks || [];
  if (allVideos.length <= 10 && backendPicks && backendPicks.length > 0) {
    return backendPicks;
  }

  const specs = [
    {
      category: "Top Overall",
      keyFn: (v) => getCombinedScore(v, "balanced"),
      reasonFn: (v) =>
        `Best overall balance of quality (${v.quality_score}/10) and topic match (${v.relevance_score}/10).`,
    },
    {
      category: "Deepest Conceptual Dive",
      keyFn: (v) => v.scores?.conceptual_depth_score ?? 0,
      reasonFn: (v) =>
        `Highest conceptual depth (${v.scores?.conceptual_depth_score ?? 0}/10) with ${v.chunks_evaluated || 0} chunks analyzed.`,
    },
    {
      category: "Most Actionable",
      keyFn: (v) => v.scores?.practical_actionability_score ?? 0,
      reasonFn: (v) =>
        `Strongest practical actionability (${v.scores?.practical_actionability_score ?? 0}/10) for hands-on learning.`,
    },
    {
      category: "Highest Signal Density",
      keyFn: (v) => v.scores?.content_density_score ?? 0,
      reasonFn: (v) =>
        `Densest information-to-filler ratio (${v.scores?.content_density_score ?? 0}/10).`,
    },
  ];

  const chosen = new Set();
  const picks = [];

  for (const spec of specs) {
    const pool = allVideos.filter((v) => !chosen.has(v.video_id));
    if (pool.length === 0) break;
    const winner = pool.reduce((best, cur) =>
      spec.keyFn(cur) > spec.keyFn(best) ? cur : best
    );
    chosen.add(winner.video_id);
    picks.push({
      category: spec.category,
      reason: spec.reasonFn(winner),
      video_id: winner.video_id,
      title: winner.title,
      channel_name: winner.channel_name,
      duration_sec: winner.duration_sec || 0,
      thumbnail_url: winner.thumbnail_url,
      quality_score: winner.quality_score,
      relevance_score: winner.relevance_score,
      combined_score: getCombinedScore(winner, "balanced"),
      scores: winner.scores,
    });
  }

  return picks;
}

function App() {
  const [user, setUser] = useState(null);
  const [isCheckingAuth, setIsCheckingAuth] = useState(true);
  const [extensionStatus, setExtensionStatus] = useState({
    connected: false,
    version: null,
  });

  const [query, setQuery] = useState("");
  const [activeQuery, setActiveQuery] = useState("");
  const [status, setStatus] = useState("");
  const [results, setResults] = useState([]);
  const [curatedPicks, setCuratedPicks] = useState([]);
  const [sortMode, setSortMode] = useState("balanced");
  const [moodFilter, setMoodFilter] = useState("all");
  const [isSearching, setIsSearching] = useState(false);

  const [sessionId, setSessionId] = useState(null);
  const [iteration, setIteration] = useState(0);
  const [seenVideoIds, setSeenVideoIds] = useState([]);
  const [sessionSummary, setSessionSummary] = useState(null);
  const [noMoreResults, setNoMoreResults] = useState(false);

  const [activeTab, setActiveTab] = useState("discover");
  const [folders, setFolders] = useState([]);
  const [activeFolderId, setActiveFolderId] = useState(null);
  const [selectedVideoIds, setSelectedVideoIds] = useState([]);
  const [targetFolderId, setTargetFolderId] = useState("__new__");
  const [newFolderName, setNewFolderName] = useState("");
  const [isSavingToFolder, setIsSavingToFolder] = useState(false);
  const [showExtGuide, setShowExtGuide] = useState(false);

  const abortControllerRef = useRef(null);

  const checkExtension = async () => {
    const res = await pingExtension();
    setExtensionStatus(res);
  };

  useEffect(() => {
    let cancelled = false;
    pingExtension().then((res) => {
      if (!cancelled) setExtensionStatus(res);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const unsubscribe = onAuthStateChanged(auth, (firebaseUser) => {
      setUser(firebaseUser);
      setIsCheckingAuth(false);
    });
    return () => unsubscribe();
  }, []);

  useEffect(() => {
    if (!user) {
      return;
    }
    const uid = user.uid || user.email || "anonymous";
    fetchFolders(uid)
      .then((loaded) => {
        setFolders(loaded);
        if (loaded.length > 0) {
          setActiveFolderId((prev) => prev || loaded[0].folder_id);
          setTargetFolderId((prev) =>
            prev === "__new__" ? loaded[0].folder_id : prev
          );
        }
      })
      .catch((err) => console.warn("Failed to load folders:", err));

    fetchAnalyzedVideos("", 12)
      .then((recent) => {
        if (recent.length > 0) {
          setResults((prev) =>
            prev.length === 0
              ? recent.map((v) => ({ ...v, cache_hit: true }))
              : prev
          );
        }
      })
      .catch((err) => console.warn("Failed to load recent videos:", err));
  }, [user]);

  const toggleSelectVideo = (videoId, e) => {
    e.preventDefault();
    e.stopPropagation();
    setSelectedVideoIds((prev) =>
      prev.includes(videoId)
        ? prev.filter((id) => id !== videoId)
        : [...prev, videoId]
    );
  };

  const handleSaveSelectedToFolder = async (e) => {
    e.preventDefault();
    if (selectedVideoIds.length === 0 || isSavingToFolder) return;
    const uid = user?.uid || user?.email || "anonymous";

    setIsSavingToFolder(true);
    try {
      let folderId = targetFolderId;
      if (folderId === "__new__" || !folderId) {
        const name =
          newFolderName.trim() ||
          (activeQuery ? `${activeQuery} Notes` : "My Video Notebook");
        const created = await createFolder(uid, name);
        folderId = created.folder_id;
        setNewFolderName("");
      }

      const updatedFolder = await addVideosToFolder(
        folderId,
        uid,
        selectedVideoIds
      );
      setFolders((prev) => {
        const exists = prev.some((f) => f.folder_id === updatedFolder.folder_id);
        return exists
          ? prev.map((f) =>
              f.folder_id === updatedFolder.folder_id ? updatedFolder : f
            )
          : [updatedFolder, ...prev];
      });
      setActiveFolderId(updatedFolder.folder_id);
      setTargetFolderId(updatedFolder.folder_id);
      setSelectedVideoIds([]);
      setActiveTab("notebooks");
    } catch (err) {
      setStatus("Error saving to notebook: " + err.message);
    } finally {
      setIsSavingToFolder(false);
    }
  };

  const handleLogout = async () => {
    abortControllerRef.current?.abort();
    await signOut(auth);
    setResults([]);
    setCuratedPicks([]);
    setFolders([]);
    setSelectedVideoIds([]);
    setActiveFolderId(null);
    setSessionId(null);
    setIteration(0);
    setSeenVideoIds([]);
    setSessionSummary(null);
    setStatus("");
  };

  const runSearchIteration = async (targetQuery, isNextIteration = false) => {
    const trimmed = targetQuery.trim();
    if (!trimmed) return;

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    const currentSessionId = isNextIteration ? sessionId : null;
    const currentSeen = isNextIteration ? seenVideoIds : [];
    let workingResults = isNextIteration ? [...results] : [];
    const workingSeen = new Set(currentSeen);

    if (!isNextIteration) {
      setResults([]);
      setCuratedPicks([]);
      setSessionId(null);
      setIteration(0);
      setSeenVideoIds([]);
      setSessionSummary(null);
      setNoMoreResults(false);
    }

    setActiveQuery(trimmed);
    setIsSearching(true);

    try {
      let extensionCandidates = null;
      if (extensionStatus.connected) {
        setStatus(
          isNextIteration
            ? `Asking Chrome Extension for unseen tutorials (Iteration ${iteration + 1})...`
            : "Discovering YouTube tutorials & transcripts via Extension..."
        );
        try {
          const scraped = await fetchTranscriptsFromExtension(trimmed, {
            excludeIds: currentSeen,
            limit: 12,
          });
          if (Array.isArray(scraped) && scraped.length > 0) {
            extensionCandidates = scraped;
          }
        } catch (extErr) {
          console.warn(
            "Extension scrape failed; falling back to backend yt-dlp:",
            extErr
          );
          setStatus(
            "Extension unavailable or blocked — switching to backend yt-dlp discovery..."
          );
        }
      } else {
        setStatus(
          isNextIteration
            ? `Discovering more unseen tutorials via backend yt-dlp (Iteration ${iteration + 1})...`
            : "Extension not detected — discovering tutorials via backend yt-dlp..."
        );
      }

      if (controller.signal.aborted) return;

      const payload = {
        session_id: currentSessionId,
        query: trimmed,
        user_id: user?.uid || user?.email || "anonymous",
        max_results: 10,
      };

      if (extensionCandidates && extensionCandidates.length > 0) {
        payload.candidate_video_ids = extensionCandidates.map((v) => v.id);
        payload.candidate_videos = extensionCandidates;
      }

      let latestBackendPicks = [];

      await streamSearchEvaluate(
        payload,
        {
          onSession: (data) => {
            if (data.session_id) setSessionId(data.session_id);
            if (typeof data.iteration === "number") setIteration(data.iteration);
          },
          onStatus: (data) => {
            if (data.message) setStatus(data.message);
          },
          onVideo: (video) => {
            if (!video?.video_id || workingSeen.has(video.video_id)) return;
            workingSeen.add(video.video_id);
            workingResults = [...workingResults, video];
            setResults(workingResults);
            setSeenVideoIds(Array.from(workingSeen));
          },
          onCuratedPicks: (data) => {
            latestBackendPicks = data?.picks || [];
            setCuratedPicks(
              mergeCuratedPicksAcrossSession(workingResults, latestBackendPicks)
            );
          },
          onDone: (summary) => {
            setSessionSummary(summary);
            if (summary?.session_id) setSessionId(summary.session_id);
            if (typeof summary?.iteration === "number") {
              setIteration(summary.iteration);
            }
            if ((summary?.new_videos_count ?? 0) === 0) {
              setNoMoreResults(true);
              setStatus(
                isNextIteration
                  ? "No additional unseen tutorials with English captions were found."
                  : "No videos with English captions found for this query."
              );
            } else {
              setStatus("");
            }
          },
          onError: (err) => {
            throw err;
          },
        },
        controller.signal
      );
    } catch (err) {
      if (err?.name === "AbortError") return;
      console.error(err);
      setStatus("Error: " + err.message);
    } finally {
      if (abortControllerRef.current === controller) {
        setIsSearching(false);
      }
    }
  };

  const handleSearch = (e) => {
    e.preventDefault();
    runSearchIteration(query, false);
  };

  const handleLoadMore = () => {
    if (isSearching || !activeQuery) return;
    runSearchIteration(activeQuery, true);
  };

  const sortedResults = useMemo(() => {
    const activeMood =
      MOOD_FILTERS.find((m) => m.id === moodFilter) || MOOD_FILTERS[0];
    return [...results].sort(
      (a, b) =>
        activeMood.scoreFn(b, sortMode) - activeMood.scoreFn(a, sortMode)
    );
  }, [results, sortMode, moodFilter]);

  if (isCheckingAuth) {
    return (
      <div className="auth-shell">
        <div className="status-message">
          <div className="spinner"></div>
          Verifying session...
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <LoginPage
        extensionStatus={extensionStatus}
        onRecheckExtension={checkExtension}
      />
    );
  }

  return (
    <div className="app-container">
      <header className="top-bar">
        <div className="top-bar-left">
          <div className="brand-lockup">
            <span className="brand-mark">YT</span>
            <span>YT Rating System</span>
          </div>
          {extensionStatus.connected && extensionStatus.version === "1.4" ? (
            <span className="ext-badge connected">
              <CheckCircle2 size={13} /> Extension v{extensionStatus.version}
            </span>
          ) : extensionStatus.connected ? (
            <a
              href={EXTENSION_ZIP_URL}
              download="nocturne-extension.zip"
              className="ext-badge disconnected ext-download-pill"
              title="Reload extension in chrome://extensions to get v1.4 iterative discovery support"
            >
              <Download size={13} /> Update Extension (v{extensionStatus.version} &rarr; v1.4)
            </a>
          ) : (
            <button
              type="button"
              onClick={() => setShowExtGuide(true)}
              className="ext-badge disconnected ext-download-pill"
              title="Install Chrome extension for fast client-side transcript extraction"
            >
              <Download size={13} /> Install Extension
            </button>
          )}
        </div>

        <div className="top-bar-right">
          <div className="nav-tabs">
            <button
              type="button"
              className={`nav-tab ${activeTab === "discover" ? "active" : ""}`}
              onClick={() => setActiveTab("discover")}
            >
              <Search size={14} /> Discover
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "notebooks" ? "active" : ""}`}
              onClick={() => setActiveTab("notebooks")}
            >
              <BookOpen size={14} /> Notebooks ({folders.length})
            </button>
          </div>
          <span className="user-pill">{user.displayName || user.email}</span>
          <button type="button" className="btn-logout" onClick={handleLogout}>
            <LogOut size={15} />
            Sign Out
          </button>
        </div>
      </header>

      {activeTab === "notebooks" ? (
        <NotebookWorkspace
          userId={user.uid || user.email || "anonymous"}
          folders={folders}
          setFolders={setFolders}
          activeFolderId={activeFolderId}
          setActiveFolderId={setActiveFolderId}
          onBackToSearch={() => setActiveTab("discover")}
        />
      ) : (
        <>

      <section className="search-workspace">
        <div className="search-workspace-top">
          <h1>Transcript-First Video Index</h1>
          <p>Ranked by spoken depth, information density, and practical utility.</p>
        </div>

        <form className="search-box" onSubmit={handleSearch}>
          <Search className="search-icon" />
          <input
            type="text"
            className="search-input"
            placeholder="Search a topic (e.g. Docker tutorial for beginners, Next.js App Router)"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" className="btn-search" disabled={isSearching}>
            {isSearching ? "Scanning..." : "Search"}
          </button>
        </form>

        {(results.length > 0 || sessionSummary) && (
          <>
            <div className="sort-bar">
              <span>Sort:</span>
              <button
                type="button"
                className={`sort-pill ${sortMode === "balanced" ? "active" : ""}`}
                onClick={() => {
                  setSortMode("balanced");
                  setMoodFilter("all");
                }}
              >
                Balanced (Quality + Relevance)
              </button>
              <button
                type="button"
                className={`sort-pill ${sortMode === "quality" ? "active" : ""}`}
                onClick={() => {
                  setSortMode("quality");
                  setMoodFilter("all");
                }}
              >
                Pure Transcript Quality
              </button>
              {iteration > 0 && (
                <span className="session-pill">
                  Iter #{iteration} &middot; {results.length} videos
                  {sessionSummary
                    ? ` (${sessionSummary.cache_hits} cached, ${sessionSummary.newly_scored} fresh)`
                    : ""}
                </span>
              )}
            </div>
            <div className="mood-bar">
              <span>Mood:</span>
              {MOOD_FILTERS.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  className={`mood-pill ${moodFilter === m.id ? "active" : ""}`}
                  onClick={() => setMoodFilter(m.id)}
                >
                  {m.label}
                </button>
              ))}
            </div>
          </>
        )}
      </section>

      {status && (
        <div className="status-message">
          {isSearching && <div className="spinner"></div>}
          <span>{status}</span>
        </div>
      )}

      {curatedPicks.length > 0 && (
        <section className="curated-section">
          <div className="curated-header">
            <Sparkles size={18} />
            <h2>Curated Picks</h2>
            <span className="curated-subtitle">
              Top standout tutorials selected from transcript quality metrics
            </span>
          </div>
          <div className="curated-grid">
            {curatedPicks.map((pick) => {
              const videoUrl = `https://www.youtube.com/watch?v=${pick.video_id}`;
              const durationText = formatDuration(pick.duration_sec);
              const isSelected = selectedVideoIds.includes(pick.video_id);
              return (
                <a
                  key={`pick-${pick.category}-${pick.video_id}`}
                  className={`curated-card ${isSelected ? "selected" : ""}`}
                  href={videoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <div className="curated-card-top">
                    <span className="curated-badge">
                      <Award size={13} /> {pick.category}
                    </span>
                    <ScoreCircle score={pick.quality_score} size={42} strokeWidth={3.5} />
                  </div>
                  <h3 className="curated-title">{decodeHtml(pick.title)}</h3>
                  <div className="curated-meta">
                    <span>{decodeHtml(pick.channel_name)}</span>
                    {durationText && (
                      <span className="inline-meta">
                        <Clock size={12} /> {durationText}
                      </span>
                    )}
                  </div>
                  <p className="curated-reason">{pick.reason}</p>
                  <button
                    type="button"
                    className={`card-select-btn ${isSelected ? "selected" : ""}`}
                    onClick={(e) => toggleSelectVideo(pick.video_id, e)}
                  >
                    {isSelected ? <Check size={14} /> : <FolderPlus size={14} />}
                    {isSelected ? "Selected for Notebook" : "Select for Notebook"}
                  </button>
                </a>
              );
            })}
          </div>
        </section>
      )}

      {sortedResults.length > 0 && (
        <>
          {!activeQuery && !isSearching && (
            <div className="curated-header">
              <h2>Recently Discovered</h2>
              <span className="curated-subtitle">
                Previously scored videos ready to explore or add to a Notebook
              </span>
            </div>
          )}
          <div className="results-grid">
            {sortedResults.map((video, index) => {
              const videoId = video.video_id || video.id;
              const videoUrl = `https://www.youtube.com/watch?v=${videoId}`;
              const overallScore = getCombinedScore(video, "quality").toFixed(1);
              const durationText = formatDuration(video.duration_sec);
              const channelLabel = video.channel_name || video.channel || "Unknown Channel";
              const isSelected = selectedVideoIds.includes(videoId);

              return (
                <a
                  className={`video-card ${isSelected ? "selected" : ""}`}
                  key={videoId}
                  href={videoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <div className="thumbnail-container">
                    <div className="rank-badge">#{index + 1}</div>
                    {durationText && (
                      <div className="duration-badge">{durationText}</div>
                    )}
                    <img
                      src={
                        video.thumbnail_url ||
                        `https://img.youtube.com/vi/${videoId}/hqdefault.jpg`
                      }
                      alt={video.title}
                      onError={(e) => {
                        e.target.src = `https://img.youtube.com/vi/${videoId}/hqdefault.jpg`;
                      }}
                    />
                  </div>
                  <div className="card-content">
                    <h3 className="video-title">{decodeHtml(video.title)}</h3>
                    <div className="channel-row">
                      <span className="channel-name">{decodeHtml(channelLabel)}</span>
                      <ExternalLink size={13} />
                    </div>

                    <div className="meta-row">
                      <span>
                        {video.chunks_evaluated > 0
                          ? `${video.chunks_evaluated} chunks`
                          : "Transcript scored"}
                        {video.relevance_score > 0
                          ? ` • Relevance ${video.relevance_score}/10`
                          : ""}
                      </span>
                      <span
                        className={`cache-pill ${
                          video.cache_hit ? "hit" : "fresh"
                        }`}
                      >
                        <Database size={11} />
                        {video.cache_hit ? "Cached" : "Fresh"}
                      </span>
                    </div>

                    <div className="rating-minimal-row">
                      <div className="rating-circle-wrap">
                        <ScoreCircle score={overallScore} size={46} strokeWidth={4} />
                        <div className="rating-circle-meta">
                          <span className="rating-circle-title">Quality</span>
                          <span className="rating-circle-pct">
                            {Math.round(Number(overallScore) * 10)}%
                          </span>
                        </div>
                      </div>
                      <div className="rating-subscores">
                        <div className="rating-subitem" title="Conceptual Depth">
                          <span>Depth</span>
                          <strong style={{ color: getScoreColor(video.scores.conceptual_depth_score) }}>
                            {video.scores.conceptual_depth_score}
                          </strong>
                        </div>
                        <div className="rating-subitem" title="Content Density">
                          <span>Dense</span>
                          <strong style={{ color: getScoreColor(video.scores.content_density_score) }}>
                            {video.scores.content_density_score}
                          </strong>
                        </div>
                        <div className="rating-subitem" title="Domain Authenticity">
                          <span>Auth</span>
                          <strong style={{ color: getScoreColor(video.scores.domain_authenticity_score) }}>
                            {video.scores.domain_authenticity_score}
                          </strong>
                        </div>
                        <div className="rating-subitem" title="Practical Actionability">
                          <span>Action</span>
                          <strong style={{ color: getScoreColor(video.scores.practical_actionability_score) }}>
                            {video.scores.practical_actionability_score}
                          </strong>
                        </div>
                      </div>
                    </div>

                    {Array.isArray(video.density_profile) &&
                      video.density_profile.length > 0 && (
                        <div className="density-strip">
                          <div className="density-strip-header">
                            <span className="density-signal-label">
                              {video.signal_pct ?? 0}% High-Signal
                            </span>
                            {video.peak_sec > 0 && (
                              <span
                                role="button"
                                tabIndex={0}
                                className="peak-jump-link"
                                onClick={(e) => {
                                  e.preventDefault();
                                  e.stopPropagation();
                                  window.open(
                                    `https://www.youtube.com/watch?v=${videoId}&t=${video.peak_sec}s`,
                                    "_blank",
                                    "noopener,noreferrer"
                                  );
                                }}
                                title="Open YouTube at the highest-density moment"
                              >
                                Peak @ {formatDuration(video.peak_sec)} &rarr;
                              </span>
                            )}
                          </div>
                          <div className="density-bars" aria-label="Transcript density timeline">
                            {video.density_profile.map((pt, bi) => {
                              const pctH = Math.max(20, Math.min(100, Math.round(pt.density_score * 10)));
                              return (
                                <span
                                  key={`${videoId}-bar-${bi}`}
                                  className="density-bar"
                                  style={{
                                    height: `${pctH}%`,
                                    background: getScoreColor(pt.density_score),
                                  }}
                                  title={`${formatDuration(pt.start_sec) || "0:00"} — Density ${pt.density_score}/10`}
                                  onClick={(e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    window.open(
                                      `https://www.youtube.com/watch?v=${videoId}&t=${pt.start_sec}s`,
                                      "_blank",
                                      "noopener,noreferrer"
                                    );
                                  }}
                                />
                              );
                            })}
                          </div>
                        </div>
                      )}

                    <button
                      type="button"
                      className={`card-select-btn ${isSelected ? "selected" : ""}`}
                      onClick={(e) => toggleSelectVideo(videoId, e)}
                    >
                      {isSelected ? <Check size={14} /> : <FolderPlus size={14} />}
                      {isSelected ? "Selected for Notebook" : "Select for Notebook"}
                    </button>
                  </div>
                </a>
              );
            })}
          </div>

          {!noMoreResults && sessionId && (
            <div className="load-more-wrap">
              <button
                type="button"
                className="btn-load-more"
                onClick={handleLoadMore}
                disabled={isSearching}
              >
                <PlusCircle size={18} />
                {isSearching
                  ? "Discovering next batch..."
                  : `Find More Unseen Tutorials (Iteration ${iteration + 1})`}
              </button>
            </div>
          )}
        </>
      )}

      {selectedVideoIds.length > 0 && (
        <form className="selection-bar" onSubmit={handleSaveSelectedToFolder}>
          <div className="selection-count">
            <strong>{selectedVideoIds.length}</strong> selected
          </div>
          <select
            className="selection-select"
            value={targetFolderId}
            onChange={(e) => setTargetFolderId(e.target.value)}
          >
            {folders.map((f) => (
              <option key={f.folder_id} value={f.folder_id}>
                {f.name} ({f.videos?.length || 0})
              </option>
            ))}
            <option value="__new__">+ New Folder...</option>
          </select>
          {targetFolderId === "__new__" && (
            <input
              type="text"
              className="selection-input"
              placeholder="Folder name..."
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              maxLength={80}
            />
          )}
          <button
            type="submit"
            className="btn-save-notebook"
            disabled={isSavingToFolder}
          >
            <BookOpen size={15} />
            {isSavingToFolder ? "Saving..." : "Save & Open Notebook"}
          </button>
          <button
            type="button"
            className="btn-clear-selection"
            onClick={() => setSelectedVideoIds([])}
          >
            Clear
          </button>
        </form>
      )}

      {showExtGuide && (
        <div className="modal-backdrop" onClick={() => setShowExtGuide(false)}>
          <div className="ext-modal" onClick={(e) => e.stopPropagation()}>
            <div className="ext-modal-header">
              <h3>Install Chrome Extension (Free)</h3>
              <button
                type="button"
                className="btn-clear-selection"
                onClick={() => setShowExtGuide(false)}
              >
                Close
              </button>
            </div>
            <p className="ext-modal-desc">
              Runs transcript extraction directly in your browser so YouTube
              doesn&apos;t rate-limit the shared server.
            </p>
            <ol className="ext-modal-steps">
              <li>
                Download and unzip{" "}
                <a
                  href={EXTENSION_ZIP_URL}
                  download="nocturne-extension.zip"
                  className="alt-ext-link"
                >
                  nocturne-extension.zip
                </a>
                .
              </li>
              <li>
                Open <code>chrome://extensions</code> in Chrome and enable{" "}
                <strong>Developer mode</strong> (top right).
              </li>
              <li>
                Click <strong>Load unpacked</strong> and select the extracted{" "}
                <code>nocturne-extension</code> folder.
              </li>
            </ol>
            <div className="ext-modal-actions">
              <a
                href={EXTENSION_ZIP_URL}
                download="nocturne-extension.zip"
                className="btn-save-notebook"
              >
                <Download size={14} /> Download .zip
              </a>
              <button
                type="button"
                className="btn-logout"
                onClick={async () => {
                  await checkExtension();
                }}
              >
                Verify Connection
              </button>
            </div>
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}

export default App;
