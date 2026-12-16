import React, { useEffect, useRef, useState } from "react";
import {
  BookOpen,
  CheckSquare,
  ExternalLink,
  FolderPlus,
  GitCompare,
  KeyRound,
  MessageSquare,
  Send,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import {
  addVideosToFolder,
  createFolder,
  deleteFolder,
  fetchAnalyzedVideos,
  fetchFolderMessages,
  fetchRagStatus,
  removeVideoFromFolder,
  streamFolderChat,
} from "../utils/notebookApi";

function formatDuration(seconds) {
  const sec = Number(seconds) || 0;
  if (sec <= 0) return null;
  const hrs = Math.floor(sec / 3600);
  const mins = Math.floor((sec % 3600) / 60);
  const rem = sec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(rem)}` : `${mins}:${pad(rem)}`;
}

export default function NotebookWorkspace({
  userId,
  folders,
  setFolders,
  activeFolderId,
  setActiveFolderId,
  onBackToSearch,
}) {
  const [newFolderName, setNewFolderName] = useState("");
  const [messages, setMessages] = useState([]);
  const [chatInput, setChatInput] = useState("");
  const [isLoadingChat, setIsLoadingChat] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState("");

  const [showPicker, setShowPicker] = useState(false);
  const [pickerSearch, setPickerSearch] = useState("");
  const [analyzedVideos, setAnalyzedVideos] = useState([]);
  const [pickerSelectedIds, setPickerSelectedIds] = useState([]);
  const [customUrlInput, setCustomUrlInput] = useState("");
  const [isAddingSources, setIsAddingSources] = useState(false);
  const [ragStatus, setRagStatus] = useState(null);
  const [provider, setProvider] = useState(
    () => localStorage.getItem("yt_rag_provider") || "auto"
  );
  const [apiKeys, setApiKeys] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("yt_rag_api_keys") || "{}") || {};
    } catch {
      return {};
    }
  });
  const [showKeyBar, setShowKeyBar] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [streamingStatus, setStreamingStatus] = useState("");

  const messagesEndRef = useRef(null);

  const activeFolder =
    folders.find((f) => f.folder_id === activeFolderId) || folders[0] || null;

  useEffect(() => {
    if (!activeFolderId && folders.length > 0) {
      setActiveFolderId(folders[0].folder_id);
    }
  }, [activeFolderId, folders, setActiveFolderId]);

  useEffect(() => {
    let cancelled = false;
    fetchRagStatus()
      .then((s) => {
        if (!cancelled) setRagStatus(s);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!activeFolder?.folder_id) {
      return;
    }
    let cancelled = false;
    fetchFolderMessages(activeFolder.folder_id, userId)
      .then((data) => {
        if (cancelled) return;
        setError("");
        setMessages(data.messages || []);
      })
      .catch((err) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setIsLoadingChat(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeFolder?.folder_id, userId]);

  const openVideoPicker = async () => {
    setShowPicker((prev) => !prev);
    setPickerSelectedIds([]);
    try {
      const vids = await fetchAnalyzedVideos(pickerSearch, 40);
      setAnalyzedVideos(vids);
    } catch (err) {
      setError(err.message);
    }
  };

  const handlePickerSearch = async (val) => {
    setPickerSearch(val);
    try {
      const vids = await fetchAnalyzedVideos(val, 40);
      setAnalyzedVideos(vids);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleAddPickedVideos = async () => {
    if (!activeFolder || pickerSelectedIds.length === 0 || isAddingSources) return;
    setIsAddingSources(true);
    setError("");
    try {
      const updated = await addVideosToFolder(
        activeFolder.folder_id,
        userId,
        pickerSelectedIds
      );
      setFolders((prev) =>
        prev.map((f) =>
          f.folder_id === activeFolder.folder_id ? updated : f
        )
      );
      setPickerSelectedIds([]);
      setShowPicker(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setIsAddingSources(false);
    }
  };

  const handleAddCustomUrl = async (e) => {
    e.preventDefault();
    const val = customUrlInput.trim();
    if (!activeFolder || !val || isAddingSources) return;
    setIsAddingSources(true);
    setError("");
    try {
      const updated = await addVideosToFolder(activeFolder.folder_id, userId, [
        val,
      ]);
      setFolders((prev) =>
        prev.map((f) =>
          f.folder_id === activeFolder.folder_id ? updated : f
        )
      );
      setCustomUrlInput("");
    } catch (err) {
      setError(err.message);
    } finally {
      setIsAddingSources(false);
    }
  };

  const displayedMessages = activeFolder?.folder_id ? messages : [];

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isSending]);

  const handleCreateFolder = async (e) => {
    e.preventDefault();
    const name = newFolderName.trim();
    if (!name) return;
    setError("");
    try {
      const created = await createFolder(userId, name);
      setFolders((prev) => [created, ...prev]);
      setActiveFolderId(created.folder_id);
      setNewFolderName("");
    } catch (err) {
      setError(err.message);
    }
  };

  const handleDeleteFolder = async (folderId, e) => {
    e.stopPropagation();
    setError("");
    try {
      await deleteFolder(folderId, userId);
      setFolders((prev) => {
        const remaining = prev.filter((f) => f.folder_id !== folderId);
        if (activeFolderId === folderId) {
          setActiveFolderId(remaining[0]?.folder_id || null);
        }
        return remaining;
      });
    } catch (err) {
      setError(err.message);
    }
  };

  const handleRemoveVideo = async (videoId) => {
    if (!activeFolder) return;
    setError("");
    try {
      const updated = await removeVideoFromFolder(
        activeFolder.folder_id,
        videoId,
        userId
      );
      setFolders((prev) =>
        prev.map((f) =>
          f.folder_id === activeFolder.folder_id ? updated : f
        )
      );
    } catch (err) {
      setError(err.message);
    }
  };

  const handleSend = async (text, action = null) => {
    if (!activeFolder || isSending) return;
    const cleanText = (text || "").trim();
    if (!cleanText && !action) return;

    setError("");
    setIsSending(true);
    setStreamingText("");
    setStreamingStatus("Searching folder chunks...");
    if (!action) setChatInput("");

    let streamedBuf = "";
    try {
      await streamFolderChat(
        {
          folderId: activeFolder.folder_id,
          userId,
          message: cleanText,
          action,
          provider,
          apiKey: apiKeys[provider] || apiKeys.auto || "",
        },
        {
          onUserMessage: (uMsg) => {
            if (uMsg) setMessages((prev) => [...prev, uMsg]);
          },
          onStatus: (msg) => {
            if (msg) setStreamingStatus(msg);
          },
          onToken: (tok) => {
            streamedBuf += tok || "";
            setStreamingText(streamedBuf);
          },
          onDone: (payload) => {
            if (payload?.assistant_message) {
              setMessages((prev) => [...prev, payload.assistant_message]);
            }
            setStreamingText("");
            setStreamingStatus("");
          },
        }
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setIsSending(false);
      setStreamingText("");
      setStreamingStatus("");
    }
  };

  return (
    <div className="notebook-shell">
      <aside className="notebook-sidebar">
        <div className="notebook-sidebar-header">
          <div>
            <h2>Video Notebooks</h2>
            <p>Isolated RAG folders grounded in your vetted transcripts</p>
          </div>
        </div>

        <form className="folder-create-form" onSubmit={handleCreateFolder}>
          <input
            type="text"
            placeholder="New folder name..."
            value={newFolderName}
            onChange={(e) => setNewFolderName(e.target.value)}
            maxLength={80}
          />
          <button type="submit" title="Create folder">
            <FolderPlus size={16} />
          </button>
        </form>

        <div className="folder-list">
          {folders.length === 0 ? (
            <div className="empty-hint">
              Create a folder or select videos from Search to start a Notebook.
            </div>
          ) : (
            folders.map((folder) => {
              const isActive = activeFolder?.folder_id === folder.folder_id;
              return (
                <div
                  key={folder.folder_id}
                  className={`folder-item ${isActive ? "active" : ""}`}
                  onClick={() => setActiveFolderId(folder.folder_id)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") setActiveFolderId(folder.folder_id);
                  }}
                >
                  <div className="folder-item-info">
                    <span className="folder-item-name">{folder.name}</span>
                    <span className="folder-item-count">
                      {folder.videos?.length || 0} videos
                    </span>
                  </div>
                  <button
                    type="button"
                    className="folder-delete-btn"
                    onClick={(e) => handleDeleteFolder(folder.folder_id, e)}
                    title="Delete folder"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              );
            })
          )}
        </div>

        {activeFolder && (
          <div className="folder-sources">
            <div className="folder-sources-header">
              <span>Sources in "{activeFolder.name}"</span>
              <button
                type="button"
                className="link-add-more"
                onClick={openVideoPicker}
              >
                {showPicker ? "Close Picker" : "+ Add Videos"}
              </button>
            </div>

            {showPicker && (
              <div className="source-picker">
                <form className="picker-url-form" onSubmit={handleAddCustomUrl}>
                  <input
                    type="text"
                    placeholder="Paste YouTube URL or ID..."
                    value={customUrlInput}
                    onChange={(e) => setCustomUrlInput(e.target.value)}
                  />
                  <button type="submit" disabled={isAddingSources || !customUrlInput.trim()}>
                    {isAddingSources ? "..." : "Add URL"}
                  </button>
                </form>

                <input
                  type="text"
                  className="picker-search-input"
                  placeholder="Filter analyzed videos..."
                  value={pickerSearch}
                  onChange={(e) => handlePickerSearch(e.target.value)}
                />

                <div className="picker-list">
                  {analyzedVideos
                    .filter(
                      (av) =>
                        !(activeFolder.videos || []).some(
                          (fv) => fv.video_id === av.video_id
                        )
                    )
                    .map((av) => {
                      const checked = pickerSelectedIds.includes(av.video_id);
                      return (
                        <label key={av.video_id} className="picker-item">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              setPickerSelectedIds((prev) =>
                                checked
                                  ? prev.filter((id) => id !== av.video_id)
                                  : [...prev, av.video_id]
                              )
                            }
                          />
                          <span className="picker-item-title">{av.title}</span>
                          <span className="picker-item-score">
                            {Number(av.quality_score).toFixed(1)}
                          </span>
                        </label>
                      );
                    })}
                  {analyzedVideos.length === 0 && (
                    <div className="empty-hint">
                      No analyzed videos yet. Search in Discover or paste a URL
                      above.
                    </div>
                  )}
                </div>

                {pickerSelectedIds.length > 0 && (
                  <button
                    type="button"
                    className="btn-add-picked"
                    disabled={isAddingSources}
                    onClick={handleAddPickedVideos}
                  >
                    {isAddingSources
                      ? "Indexing & Adding..."
                      : `Add ${pickerSelectedIds.length} Selected Video(s)`}
                  </button>
                )}
              </div>
            )}
            {activeFolder.videos?.length === 0 ? (
              <div className="empty-hint">
                No videos added yet. Go to Discover and check videos to add
                them here.
              </div>
            ) : (
              <div className="source-list">
                {activeFolder.videos.map((v) => {
                  const dur = formatDuration(v.duration_sec);
                  return (
                    <div key={v.video_id} className="source-item">
                      <img
                        src={v.thumbnail_url}
                        alt={v.title}
                        className="source-thumb"
                      />
                      <div className="source-meta">
                        <a
                          href={`https://www.youtube.com/watch?v=${v.video_id}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="source-title"
                        >
                          {v.title}
                        </a>
                        <div className="source-sub">
                          <span>{Number(v.quality_score).toFixed(1)}/10</span>
                          {dur && <span>&middot; {dur}</span>}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="source-remove-btn"
                        onClick={() => handleRemoveVideo(v.video_id)}
                        title="Remove from folder"
                      >
                        <X size={14} />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </aside>

      <section className="notebook-chat-pane">
        {!activeFolder ? (
          <div className="chat-empty-state">
            <Sparkles size={28} />
            <h3>Select or create a Video Notebook</h3>
            <p>
              Group analyzed tutorials into a dedicated folder and ask questions
              grounded strictly in those transcripts with timestamped citations.
            </p>
            <button
              type="button"
              className="btn-load-more"
              onClick={onBackToSearch}
            >
              Discover Videos
            </button>
          </div>
        ) : (
          <>
            <div className="chat-header">
              <div>
                <h3>{activeFolder.name}</h3>
                <span>
                  {activeFolder.videos?.length || 0} grounded source
                  {(activeFolder.videos?.length || 0) === 1 ? "" : "s"} &middot;
                  Quality-weighted RAG
                  {ragStatus?.model
                    ? ` · ${
                        ragStatus.provider === "ollama"
                          ? `Local Ollama (${ragStatus.model})`
                          : ragStatus.model
                      }`
                    : ""}
                </span>
              </div>

              <div className="study-actions">
                <select
                  className="provider-select"
                  value={provider}
                  onChange={(e) => {
                    const next = e.target.value;
                    setProvider(next);
                    localStorage.setItem("yt_rag_provider", next);
                  }}
                  title="Choose AI provider for RAG chat"
                >
                  <option value="auto">Auto (Fast Cloud first)</option>
                  <option value="gemini">Gemini (2.5 Flash)</option>
                  <option value="openai">OpenAI (gpt-4o-mini)</option>
                  <option value="groq">Groq (Llama 3.3 70B)</option>
                  <option value="ollama">Local Ollama</option>
                </select>
                <button
                  type="button"
                  className={`study-pill ${apiKeys[provider] ? "has-key" : ""}`}
                  onClick={() => setShowKeyBar((v) => !v)}
                  title="Use your own AI API key (stored locally in browser)"
                >
                  <KeyRound size={13} />
                  {apiKeys[provider] ? "Key Set" : "API Key"}
                </button>
                <button
                  type="button"
                  className="study-pill"
                  disabled={
                    isSending || (activeFolder.videos?.length || 0) === 0
                  }
                  onClick={() => handleSend("", "study_guide")}
                >
                  <BookOpen size={14} /> Study Guide
                </button>
                <button
                  type="button"
                  className="study-pill"
                  disabled={
                    isSending || (activeFolder.videos?.length || 0) === 0
                  }
                  onClick={() => handleSend("", "compare")}
                >
                  <GitCompare size={14} /> Compare Videos
                </button>
                <button
                  type="button"
                  className="study-pill"
                  disabled={
                    isSending || (activeFolder.videos?.length || 0) === 0
                  }
                  onClick={() => handleSend("", "checklist")}
                >
                  <CheckSquare size={14} /> Action Checklist
                </button>
              </div>
            </div>

            {showKeyBar && (
              <div className="byok-bar">
                <span className="byok-label">
                  {provider === "ollama"
                    ? "Ollama runs locally (no key needed)"
                    : `Your ${provider.toUpperCase()} API Key (saved in browser only):`}
                </span>
                {provider !== "ollama" && (
                  <>
                    <input
                      type="password"
                      className="byok-input"
                      placeholder={`Paste ${provider} API key...`}
                      value={apiKeys[provider] || ""}
                      onChange={(e) => {
                        const updated = { ...apiKeys, [provider]: e.target.value };
                        setApiKeys(updated);
                        localStorage.setItem("yt_rag_api_keys", JSON.stringify(updated));
                      }}
                    />
                    {apiKeys[provider] && (
                      <button
                        type="button"
                        className="study-pill"
                        onClick={() => {
                          const updated = { ...apiKeys };
                          delete updated[provider];
                          setApiKeys(updated);
                          localStorage.setItem("yt_rag_api_keys", JSON.stringify(updated));
                        }}
                      >
                        Clear
                      </button>
                    )}
                  </>
                )}
              </div>
            )}

            {error && <div className="auth-error chat-error">{error}</div>}

            <div className="chat-messages">
              {isLoadingChat ? (
                <div className="status-message">
                  <div className="spinner"></div>
                  Loading notebook history...
                </div>
              ) : displayedMessages.length === 0 ? (
                <div className="chat-empty-state">
                  <MessageSquare size={26} />
                  <h4>Ready to chat with "{activeFolder.name}"</h4>
                  <p>
                    Ask a specific question below or click{" "}
                    <strong>Study Guide</strong>, <strong>Compare Videos</strong>
                    , or <strong>Action Checklist</strong> above.
                  </p>
                </div>
              ) : (
                displayedMessages.map((msg, idx) => (
                  <div
                    key={msg.id || idx}
                    className={`chat-bubble ${
                      msg.role === "user" ? "user" : "assistant"
                    }`}
                  >
                    <div className="chat-role">
                      {msg.role === "user" ? "You" : "Notebook Assistant"}
                    </div>
                    <div className="chat-content">{msg.content}</div>
                    {msg.citations && msg.citations.length > 0 && (
                      <div className="citations-bar">
                        {msg.citations.map((cit) => (
                          <a
                            key={`${cit.source_num}-${cit.video_id}-${cit.chunk_index}`}
                            href={cit.youtube_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="citation-chip"
                            title={cit.snippet}
                          >
                            <span>
                              [Source {cit.source_num}] {cit.title} @{" "}
                              {cit.timestamp_label}
                            </span>
                            <ExternalLink size={11} />
                          </a>
                        ))}
                      </div>
                    )}
                  </div>
                ))
              )}

              {isSending && (
                <div className="chat-bubble assistant">
                  <div className="chat-role">Notebook Assistant</div>
                  {streamingText ? (
                    <div className="chat-content">{streamingText}</div>
                  ) : (
                    <div className="chat-typing">
                      <div className="spinner"></div>
                      {streamingStatus || "Searching chunks and generating answer..."}
                    </div>
                  )}
                </div>
              )}
              <div ref={messagesEndRef} />
            </div>

            <form
              className="chat-input-form"
              onSubmit={(e) => {
                e.preventDefault();
                handleSend(chatInput, null);
              }}
            >
              <input
                type="text"
                placeholder={
                  (activeFolder.videos?.length || 0) === 0
                    ? "Add videos to this folder first..."
                    : `Ask a question across ${activeFolder.videos.length} video(s)...`
                }
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                disabled={
                  isSending || (activeFolder.videos?.length || 0) === 0
                }
              />
              <button
                type="submit"
                disabled={
                  isSending ||
                  !chatInput.trim() ||
                  (activeFolder.videos?.length || 0) === 0
                }
              >
                <Send size={16} />
              </button>
            </form>
          </>
        )}
      </section>
    </div>
  );
}
