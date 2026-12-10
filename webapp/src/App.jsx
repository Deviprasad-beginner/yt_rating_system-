import React, { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Download,
  ExternalLink,
  LogOut,
  Search,
} from "lucide-react";
import { onAuthStateChanged, signOut } from "firebase/auth";
import "./index.css";
import { auth } from "./firebase";
import LoginPage from "./components/LoginPage";
import {
  API_BASE,
  EXTENSION_ZIP_URL,
  fetchTranscriptsFromExtension,
  pingExtension,
} from "./utils/extensionBridge";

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

function getScoreColor(score) {
  if (score >= 8.0) return "var(--score-excellent)";
  if (score >= 5.0) return "var(--score-good)";
  return "var(--score-poor)";
}

function getCombinedScore(video, sortMode) {
  const quality =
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

function App() {
  const [user, setUser] = useState(null);
  const [isCheckingAuth, setIsCheckingAuth] = useState(true);
  const [extensionStatus, setExtensionStatus] = useState({
    connected: false,
    version: null,
  });

  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [results, setResults] = useState([]);
  const [sortMode, setSortMode] = useState("balanced");
  const [isSearching, setIsSearching] = useState(false);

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

  const handleLogout = async () => {
    await signOut(auth);
    setResults([]);
    setStatus("");
  };

  const handleSearch = async (e) => {
    e.preventDefault();
    if (!query.trim()) return;

    setIsSearching(true);
    setStatus("Signaling Extension to scrape top YouTube results...");

    try {
      const rawVideos = await fetchTranscriptsFromExtension(query);

      if (!rawVideos || rawVideos.length === 0) {
        setStatus("No videos with English captions found for this query.");
        setIsSearching(false);
        return;
      }

      setStatus(
        `Scoring ${rawVideos.length} full transcripts through Nocturne ML API...`
      );

      const apiRes = await fetch(`${API_BASE}/score_batch`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ videos: rawVideos, query: query.trim() }),
      });

      if (!apiRes.ok) {
        throw new Error(`Python API returned status ${apiRes.status}`);
      }

      const scoredData = await apiRes.json();
      setResults(scoredData.results || []);
      setStatus("");
    } catch (err) {
      console.error(err);
      setStatus("Error: " + err.message);
    } finally {
      setIsSearching(false);
    }
  };

  const sortedResults = useMemo(() => {
    return [...results].sort(
      (a, b) => getCombinedScore(b, sortMode) - getCombinedScore(a, sortMode)
    );
  }, [results, sortMode]);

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
          <span className="brand-mark">YT Rating System</span>
          {extensionStatus.connected && extensionStatus.version === "1.3" ? (
            <span className="ext-badge connected">
              <CheckCircle2 size={13} /> Extension v{extensionStatus.version}
            </span>
          ) : extensionStatus.connected ? (
            <a
              href={EXTENSION_ZIP_URL}
              download="nocturne-extension.zip"
              className="ext-badge disconnected ext-download-pill"
              title="Reload extension in chrome://extensions to get v1.3 ad/Shorts filters"
            >
              <Download size={13} /> Reload/Update Extension (v{extensionStatus.version} &rarr; v1.3)
            </a>
          ) : (
            <a
              href={EXTENSION_ZIP_URL}
              download="nocturne-extension.zip"
              className="ext-badge disconnected ext-download-pill"
            >
              <Download size={13} /> Install Extension
            </a>
          )}
        </div>

        <div className="top-bar-right">
          <span className="user-pill">{user.displayName || user.email}</span>
          <button type="button" className="btn-logout" onClick={handleLogout}>
            <LogOut size={15} />
            Sign Out
          </button>
        </div>
      </header>

      <div className={`hero ${results.length > 0 ? "searched" : ""}`}>
        <h1>YT Rating System</h1>
        <p>Quality-First YouTube Search — Ranked by Spoken Transcript Depth.</p>

        <form className="search-box" onSubmit={handleSearch}>
          <Search className="search-icon" />
          <input
            type="text"
            className="search-input"
            placeholder="Search for a topic (e.g. Next.js Routing, Python Machine Learning)"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" className="btn-search" disabled={isSearching}>
            Search
          </button>
        </form>

        {results.length > 0 && (
          <div className="sort-bar">
            <span>Sort by:</span>
            <button
              type="button"
              className={`sort-pill ${sortMode === "balanced" ? "active" : ""}`}
              onClick={() => setSortMode("balanced")}
            >
              Balanced (Quality + Relevance)
            </button>
            <button
              type="button"
              className={`sort-pill ${sortMode === "quality" ? "active" : ""}`}
              onClick={() => setSortMode("quality")}
            >
              Pure Transcript Quality
            </button>
          </div>
        )}
      </div>

      {status && (
        <div className="status-message">
          <div className="spinner"></div>
          {status}
        </div>
      )}

      {sortedResults.length > 0 && (
        <div className="results-grid">
          {sortedResults.map((video, index) => {
            const videoUrl = `https://www.youtube.com/watch?v=${video.id}`;
            const overallScore = getCombinedScore(video, "quality").toFixed(1);

            return (
              <a
                className="video-card"
                key={video.id}
                href={videoUrl}
                target="_blank"
                rel="noopener noreferrer"
              >
                <div className="thumbnail-container">
                  <div className="rank-badge">#{index + 1}</div>
                  <div className="overall-badge">{overallScore}/10</div>
                  <img
                    src={`https://img.youtube.com/vi/${video.id}/maxresdefault.jpg`}
                    alt={video.title}
                    onError={(e) => {
                      e.target.src = `https://img.youtube.com/vi/${video.id}/hqdefault.jpg`;
                    }}
                  />
                </div>
                <div className="card-content">
                  <h3 className="video-title">{decodeHtml(video.title)}</h3>
                  <div className="channel-row">
                    <span className="channel-name">{decodeHtml(video.channel)}</span>
                    <span className="watch-link">
                      Watch <ExternalLink size={13} />
                    </span>
                  </div>

                  {video.chunks_evaluated > 0 && (
                    <div className="meta-row">
                      <span>{video.chunks_evaluated} transcript chunks analyzed</span>
                      {video.relevance_score > 0 && (
                        <span>Relevance {video.relevance_score}/10</span>
                      )}
                    </div>
                  )}

                  <div className="scores-grid">
                    <div className="score-item">
                      <span className="score-label">Depth</span>
                      <span
                        className="score-value"
                        style={{
                          color: getScoreColor(
                            video.scores.conceptual_depth_score
                          ),
                        }}
                      >
                        {video.scores.conceptual_depth_score}
                      </span>
                    </div>
                    <div className="score-item">
                      <span className="score-label">Density</span>
                      <span
                        className="score-value"
                        style={{
                          color: getScoreColor(
                            video.scores.content_density_score
                          ),
                        }}
                      >
                        {video.scores.content_density_score}
                      </span>
                    </div>
                    <div className="score-item">
                      <span className="score-label">Authenticity</span>
                      <span
                        className="score-value"
                        style={{
                          color: getScoreColor(
                            video.scores.domain_authenticity_score
                          ),
                        }}
                      >
                        {video.scores.domain_authenticity_score}
                      </span>
                    </div>
                    <div className="score-item">
                      <span className="score-label">Actionability</span>
                      <span
                        className="score-value"
                        style={{
                          color: getScoreColor(
                            video.scores.practical_actionability_score
                          ),
                        }}
                      >
                        {video.scores.practical_actionability_score}
                      </span>
                    </div>
                  </div>
                </div>
              </a>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default App;
