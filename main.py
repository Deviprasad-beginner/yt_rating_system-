import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import joblib
import numpy as np
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

try:
    from fastembed import TextEmbedding as _FastEmbedTextEmbedding
except ImportError:
    _FastEmbedTextEmbedding = None

try:
    from sentence_transformers import SentenceTransformer as _SentenceTransformer
except ImportError:
    _SentenceTransformer = None

from db import CacheDatabase
from storage import (
    get_presigned_url,
    get_storage_status,
    is_storage_configured,
    upload_object,
)
from rag_engine import (
    ACTION_PROMPTS,
    build_timestamped_chunks,
    generate_grounded_answer,
    get_rag_backend_status,
    retrieve_diverse_quality_chunks,
    select_direct_transcript_slices,
    stream_grounded_answer,
)
from youtube_discovery import (
    build_thumbnail_url,
    discover_videos_ytdlp,
    fetch_transcript_and_metadata_sync,
    normalize_video_id,
)

app = FastAPI(title="Nocturne VDO — Transcript Quality Scoring API", version="2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"
EXTENSION_DIR = BASE_DIR / "extension_extractor"
DB_PATH = BASE_DIR / "users.db"
SECRET_PATH = BASE_DIR / ".auth_secret"

TARGET_COLS = [
    "domain_authenticity_score",
    "conceptual_depth_score",
    "practical_actionability_score",
    "content_density_score",
]

# Empirical min-max bounds matching the trained regressor output distribution
BOUNDS = {
    "domain_authenticity_score": {"min": 3.0, "max": 6.0},
    "conceptual_depth_score": {"min": 2.0, "max": 5.5},
    "practical_actionability_score": {"min": 2.5, "max": 5.0},
    "content_density_score": {"min": 2.5, "max": 5.5},
}

CHUNK_SIZE_CHARS = 1000
CHUNK_OVERLAP_CHARS = 200
MAX_CHUNKS_PER_VIDEO = int(os.environ.get("MAX_CHUNKS_PER_VIDEO", "25"))
TOKEN_TTL_SECONDS = 7 * 24 * 3600


def _load_or_create_auth_secret() -> str:
    env_secret = os.environ.get("NOCTURNE_AUTH_SECRET")
    if env_secret:
        return env_secret
    if SECRET_PATH.exists():
        return SECRET_PATH.read_text(encoding="utf-8").strip()
    secret = secrets.token_hex(32)
    SECRET_PATH.write_text(secret, encoding="utf-8")
    return secret


AUTH_SECRET = _load_or_create_auth_secret()


def _init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        conn.commit()


_init_db()
cache_db = CacheDatabase(sqlite_path=DB_PATH)
cache_db.init_tables()

class _OnnxEmbedderAdapter:
    """Thin adapter giving fastembed ONNX the same .encode(...) signature as SentenceTransformer."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2") -> None:
        self._model = _FastEmbedTextEmbedding(model_name=model_name)

    def encode(
        self,
        sentences: List[str],
        batch_size: int = 64,
        normalize_embeddings: bool = True,
        convert_to_numpy: bool = True,
    ) -> np.ndarray:
        embs = np.vstack(list(self._model.embed(sentences, batch_size=batch_size))).astype(np.float32)
        if normalize_embeddings:
            norms = np.linalg.norm(embs, axis=1, keepdims=True)
            norms = np.where(norms == 0, 1.0, norms)
            embs = embs / norms
        return embs


print("[+] Loading embedder and calibrated LightGBM models...")
if _FastEmbedTextEmbedding is not None:
    embedder = _OnnxEmbedderAdapter("sentence-transformers/all-MiniLM-L6-v2")
    print("[+] Using lightweight ONNX embedder (fastembed)")
elif _SentenceTransformer is not None:
    embedder = _SentenceTransformer("all-MiniLM-L6-v2")
    print("[+] Using PyTorch embedder (sentence-transformers)")
else:
    raise RuntimeError("Install either 'fastembed' (recommended) or 'sentence-transformers'.")
trained_models = {
    target: joblib.load(MODELS_DIR / f"dense_lgbm_{target}.pkl")
    for target in TARGET_COLS
}


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"{salt.hex()}:{digest.hex()}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, digest_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return hmac.compare_digest(candidate, expected)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _create_token(user_id: int, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(AUTH_SECRET.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def _decode_token(token: str) -> Dict[str, Any]:
    try:
        payload_b64, sig_b64 = token.split(".", 1)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid authentication token.") from exc

    expected_sig = hmac.new(
        AUTH_SECRET.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(_b64url_encode(expected_sig), sig_b64):
        raise HTTPException(status_code=401, detail="Invalid authentication signature.")

    try:
        payload = json.loads(_b64url_decode(payload_b64))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed authentication token.") from exc

    if payload.get("exp", 0) < int(time.time()):
        raise HTTPException(status_code=401, detail="Session expired. Please sign in again.")
    return payload


def get_current_user(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token.")
    token = authorization.split(" ", 1)[1].strip()
    payload = _decode_token(token)

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT id, name, email, created_at FROM users WHERE id = ?",
            (payload["sub"],),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="User no longer exists.")
    return dict(row)


def chunk_transcript(
    text: str,
    chunk_size: int = CHUNK_SIZE_CHARS,
    overlap: int = CHUNK_OVERLAP_CHARS,
    max_chunks: int = MAX_CHUNKS_PER_VIDEO,
) -> List[str]:
    """Split a full transcript into training-aligned ~1000-char overlapping chunks."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    step = max(1, chunk_size - overlap)
    chunks: List[str] = []
    start = 0
    text_len = len(cleaned)

    while start < text_len:
        end = min(text_len, start + chunk_size)
        # Prefer ending on a whitespace boundary so words aren't cut mid-token
        if end < text_len:
            ws = cleaned.rfind(" ", start + chunk_size // 2, end)
            if ws > start:
                end = ws
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= text_len:
            break
        start = max(start + 1, end - overlap)

    if len(chunks) > max_chunks:
        indices = np.linspace(0, len(chunks) - 1, max_chunks, dtype=int)
        chunks = [chunks[i] for i in indices]

    return chunks


def _calibrate_score(target: str, raw_val: float) -> float:
    b_min = BOUNDS[target]["min"]
    b_max = BOUNDS[target]["max"]
    scaled_val = 1.0 + 9.0 * ((raw_val - b_min) / (b_max - b_min))
    return round(float(np.clip(scaled_val, 1.0, 10.0)), 2)


def _score_texts_sync(texts: List[str], query: Optional[str] = None) -> List[Dict[str, Any]]:
    """Chunk transcripts, batch-embed, predict in vectorized LightGBM calls, and aggregate."""
    all_chunks: List[str] = []
    video_slices: List[tuple[int, int]] = []

    for text in texts:
        chunks = chunk_transcript(text)
        start_idx = len(all_chunks)
        all_chunks.extend(chunks)
        video_slices.append((start_idx, len(all_chunks)))

    if not all_chunks:
        return [
            {
                "scores": {t: 1.0 for t in TARGET_COLS},
                "chunks_evaluated": 0,
                "relevance_score": 0.0,
            }
            for _ in texts
        ]

    all_embs = embedder.encode(
        all_chunks,
        batch_size=64,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )

    raw_preds = {
        target: trained_models[target].predict(all_embs)
        for target in TARGET_COLS
    }

    query_sims = None
    if query and query.strip():
        query_emb = embedder.encode(
            [query.strip()],
            normalize_embeddings=True,
            convert_to_numpy=True,
        )[0]
        query_sims = all_embs @ query_emb

    aggregated: List[Dict[str, Any]] = []
    for start_idx, end_idx in video_slices:
        n_chunks = end_idx - start_idx
        if n_chunks == 0:
            aggregated.append(
                {
                    "scores": {t: 1.0 for t in TARGET_COLS},
                    "chunks_evaluated": 0,
                    "relevance_score": 0.0,
                }
            )
            continue

        scores = {}
        for target in TARGET_COLS:
            chunk_vals = np.sort(raw_preds[target][start_idx:end_idx])
            if len(chunk_vals) >= 4:
                # Focus on the substantive core of long videos rather than letting intro/outro transitions drag down the score
                top_half = chunk_vals[len(chunk_vals) // 2 :]
                agg_raw = 0.4 * float(np.mean(chunk_vals)) + 0.6 * float(np.mean(top_half))
            else:
                agg_raw = float(np.mean(chunk_vals))

            calibrated = _calibrate_score(target, agg_raw)
            # Mild confidence dampening for ultra-short 1-chunk clips so they don't dominate full tutorials
            if n_chunks == 1:
                calibrated = round(1.0 + (calibrated - 1.0) * 0.85, 2)
            scores[target] = calibrated

        rel_score = 0.0
        if query_sims is not None:
            # Blend mean and peak chunk cosine similarity, scaled to [0, 10]
            vid_sims = query_sims[start_idx:end_idx]
            blended_cos = 0.5 * float(np.max(vid_sims)) + 0.5 * float(np.mean(vid_sims))
            rel_score = round(float(np.clip(blended_cos * 10.0, 0.0, 10.0)), 2)

        ordered_density = [
            _calibrate_score("content_density_score", float(v))
            for v in raw_preds["content_density_score"][start_idx:end_idx]
        ]

        aggregated.append(
            {
                "scores": scores,
                "chunks_evaluated": n_chunks,
                "relevance_score": rel_score,
                "chunk_densities": ordered_density,
            }
        )

    return aggregated


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)


class LoginRequest(BaseModel):
    email: str
    password: str


class TranscriptRequest(BaseModel):
    text: str


class VideoTranscript(BaseModel):
    id: str
    title: str
    channel: str
    transcript: str


class BatchScoreRequest(BaseModel):
    videos: List[VideoTranscript]
    query: Optional[str] = None


class ScoreResponse(BaseModel):
    domain_authenticity_score: float
    conceptual_depth_score: float
    practical_actionability_score: float
    content_density_score: float


@app.post("/auth/register")
async def register(request: RegisterRequest):
    email = request.email.strip().lower()
    name = request.name.strip()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    pw_hash = _hash_password(request.password)
    created_at = int(time.time())

    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.execute(
                "INSERT INTO users (name, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (name, email, pw_hash, created_at),
            )
            user_id = cursor.lastrowid
            conn.commit()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="An account with this email already exists.") from exc

    token = _create_token(user_id, email)
    return {
        "token": token,
        "user": {"id": user_id, "name": name, "email": email},
    }


@app.post("/auth/login")
async def login(request: LoginRequest):
    email = request.email.strip().lower()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT id, name, email, password_hash FROM users WHERE email = ?",
            (email,),
        ).fetchone()

    if row is None or not _verify_password(request.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    token = _create_token(row["id"], row["email"])
    return {
        "token": token,
        "user": {"id": row["id"], "name": row["name"], "email": row["email"]},
    }


@app.get("/auth/me")
async def auth_me(current_user: Dict[str, Any] = Depends(get_current_user)):
    return {"user": current_user}


@app.get("/extension/download")
async def download_extension():
    if not EXTENSION_DIR.exists():
        raise HTTPException(status_code=404, detail="Extension directory not found.")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(EXTENSION_DIR.iterdir()):
            if file_path.is_file() and not file_path.name.endswith(".code-workspace"):
                zf.write(file_path, arcname=f"nocturne-extension/{file_path.name}")
    buffer.seek(0)

    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="nocturne-extension.zip"'},
    )


@app.post("/score", response_model=ScoreResponse)
async def score_transcript(request: TranscriptRequest):
    if not request.text or not request.text.strip():
        raise HTTPException(status_code=400, detail="Text chunk cannot be empty.")

    try:
        scored = await asyncio.to_thread(_score_texts_sync, [request.text])
        return scored[0]["scores"]
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/score_batch")
async def score_batch(request: BatchScoreRequest):
    if not request.videos:
        raise HTTPException(status_code=400, detail="No videos provided.")

    try:
        texts = [v.transcript for v in request.videos]
        scored_list = await asyncio.to_thread(_score_texts_sync, texts, request.query)

        results = []
        for video, item in zip(request.videos, scored_list):
            scores = item["scores"]
            quality_avg = round(sum(scores.values()) / len(TARGET_COLS), 2)
            results.append(
                {
                    "id": video.id,
                    "title": video.title,
                    "channel": video.channel,
                    "scores": scores,
                    "quality_avg": quality_avg,
                    "relevance_score": item["relevance_score"],
                    "chunks_evaluated": item["chunks_evaluated"],
                }
            )

        return {"results": results}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


class CandidateVideoInput(BaseModel):
    id: str
    title: Optional[str] = None
    channel: Optional[str] = None
    duration_sec: Optional[int] = 0
    thumbnail_url: Optional[str] = None
    transcript: Optional[str] = None
    segments: Optional[List[Dict[str, Any]]] = None


class SearchEvaluateRequest(BaseModel):
    session_id: Optional[str] = None
    query: str = Field(..., min_length=1, max_length=300)
    user_id: Optional[str] = "anonymous"
    candidate_video_ids: Optional[List[str]] = None
    candidate_videos: Optional[List[CandidateVideoInput]] = None
    max_results: int = Field(default=10, ge=1, le=20)


def _format_sse(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _compute_combined_score(quality_score: float, relevance_score: float) -> float:
    return round(0.65 * quality_score + 0.35 * relevance_score, 2)


_STOP_WORDS = {
    "the", "and", "for", "with", "how", "what", "why", "who", "you", "your",
    "this", "that", "from", "into", "about", "tutorial", "guide", "course", "video",
}


def _is_off_topic_result(title: str, channel_name: str, query: str, relevance_score: float) -> bool:
    """Filter out unrelated sponsored/ad videos that have zero query overlap and very low relevance."""
    if relevance_score >= 1.5:
        return False
    tokens = [
        t for t in re.findall(r"[a-z0-9]+", (query or "").lower())
        if len(t) >= 3 and t not in _STOP_WORDS
    ]
    if not tokens:
        return False
    haystack = f"{title} {channel_name}".lower()
    for tok in tokens:
        stem = tok[:5] if len(tok) >= 5 else tok
        if stem in haystack:
            return False
    return True


def _score_metadata_relevance(title: str, channel_name: str, query: str) -> float:
    text = f"{title} {channel_name}".strip()
    if not text or not query.strip():
        return 0.0
    embs = embedder.encode(
        [text, query.strip()],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    cos = float(embs[0] @ embs[1])
    return round(float(np.clip(cos * 10.0, 0.0, 10.0)), 2)


def _build_curated_picks(videos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not videos:
        return []

    criteria = [
        (
            "Top Overall",
            lambda v: v.get("combined_score", 0.0),
            lambda v: (
                f"Best overall balance of quality ({v['quality_score']}/10) "
                f"and topic match ({v['relevance_score']}/10)."
            ),
        ),
        (
            "Deepest Conceptual Dive",
            lambda v: (v.get("scores") or {}).get("conceptual_depth_score", 0.0),
            lambda v: (
                f"Highest conceptual depth ({(v.get('scores') or {}).get('conceptual_depth_score', 0)}/10) "
                f"with {v.get('chunks_evaluated', 0)} chunks analyzed."
            ),
        ),
        (
            "Most Actionable",
            lambda v: (v.get("scores") or {}).get("practical_actionability_score", 0.0),
            lambda v: (
                f"Strongest practical actionability "
                f"({(v.get('scores') or {}).get('practical_actionability_score', 0)}/10) for hands-on learning."
            ),
        ),
        (
            "Highest Signal Density",
            lambda v: (v.get("scores") or {}).get("content_density_score", 0.0),
            lambda v: (
                f"Densest information-to-filler ratio "
                f"({(v.get('scores') or {}).get('content_density_score', 0)}/10)."
            ),
        ),
    ]

    picks: List[Dict[str, Any]] = []
    chosen_ids: Set[str] = set()

    for category, key_fn, reason_fn in criteria:
        pool = [v for v in videos if v["video_id"] not in chosen_ids]
        if not pool:
            break
        winner = max(pool, key=key_fn)
        chosen_ids.add(winner["video_id"])
        picks.append(
            {
                "category": category,
                "reason": reason_fn(winner),
                "video_id": winner["video_id"],
                "title": winner["title"],
                "channel_name": winner["channel_name"],
                "duration_sec": winner.get("duration_sec", 0),
                "thumbnail_url": winner["thumbnail_url"],
                "quality_score": winner["quality_score"],
                "relevance_score": winner["relevance_score"],
                "combined_score": winner["combined_score"],
                "scores": winner["scores"],
            }
        )

    return picks


def _merge_extension_candidates(
    candidate_video_ids: Optional[List[str]],
    candidate_videos: Optional[List[CandidateVideoInput]],
    seen_set: Set[str],
) -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    ordered_ids: List[str] = []

    for item in candidate_videos or []:
        vid = normalize_video_id(item.id)
        if not vid or vid in seen_set:
            continue
        if vid not in merged:
            ordered_ids.append(vid)
        merged[vid] = {
            "video_id": vid,
            "title": (item.title or "").strip() or f"Video {vid}",
            "channel_name": (item.channel or "").strip() or "Unknown Channel",
            "duration_sec": int(item.duration_sec or 0),
            "thumbnail_url": item.thumbnail_url or build_thumbnail_url(vid),
            "transcript": (item.transcript or "").strip() or None,
            "segments": item.segments,
        }

    for raw_id in candidate_video_ids or []:
        vid = normalize_video_id(raw_id)
        if not vid or vid in seen_set:
            continue
        if vid not in merged:
            ordered_ids.append(vid)
            merged[vid] = {
                "video_id": vid,
                "title": f"Video {vid}",
                "channel_name": "Unknown Channel",
                "duration_sec": 0,
                "thumbnail_url": build_thumbnail_url(vid),
                "transcript": None,
            }

    return [merged[vid] for vid in ordered_ids]


def _index_video_chunks_sync(
    video_id: str,
    transcript: str,
    segments: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """Build timestamped chunks, score density/quality, embed, and store in video_chunks."""
    chunks = build_timestamped_chunks(
        transcript, segments=segments, max_chunks=MAX_CHUNKS_PER_VIDEO
    )
    if not chunks:
        return 0

    texts = [c["chunk_text"] for c in chunks]
    embs = embedder.encode(
        texts,
        batch_size=16,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    raw_density = trained_models["content_density_score"].predict(embs)
    raw_depth = trained_models["conceptual_depth_score"].predict(embs)

    records: List[Dict[str, Any]] = []
    for i, chunk in enumerate(chunks):
        d_cal = _calibrate_score("content_density_score", float(raw_density[i]))
        c_cal = _calibrate_score("conceptual_depth_score", float(raw_depth[i]))
        records.append(
            {
                "chunk_index": chunk["chunk_index"],
                "start_sec": chunk["start_sec"],
                "chunk_text": chunk["chunk_text"],
                "density_score": d_cal,
                "chunk_quality": round(0.5 * (d_cal + c_cal), 2),
                "embedding": [round(float(x), 5) for x in embs[i]],
            }
        )
    cache_db.replace_video_chunks(video_id, records)
    return len(records)


async def _evaluate_uncached_candidate(
    candidate: Dict[str, Any],
    query: str,
    semaphore: asyncio.Semaphore,
) -> Dict[str, Any]:
    vid = candidate["video_id"]
    async with semaphore:
        enriched = dict(candidate)
        if not enriched.get("transcript"):
            fetched = await asyncio.to_thread(
                fetch_transcript_and_metadata_sync,
                vid,
                enriched,
            )
            if not fetched:
                return {"status": "skipped", "video_id": vid}
            enriched = fetched

        transcript = (enriched.get("transcript") or "").strip()
        if len(transcript) < 50:
            return {"status": "skipped", "video_id": vid}

        scored = await asyncio.to_thread(_score_texts_sync, [transcript], query)
        item = scored[0]
        scores = item["scores"]
        quality_score = round(sum(scores.values()) / len(TARGET_COLS), 2)
        relevance_score = float(item["relevance_score"])
        combined_score = _compute_combined_score(quality_score, relevance_score)

        duration_sec = int(enriched.get("duration_sec") or 0)
        chunk_densities = item.get("chunk_densities") or []
        density_meta: Dict[str, Any] = {}
        if chunk_densities:
            n_cd = len(chunk_densities)
            pts = [
                {
                    "start_sec": int(duration_sec * (idx / max(1, n_cd))) if duration_sec > 0 else 0,
                    "density_score": round(float(d), 1),
                }
                for idx, d in enumerate(chunk_densities)
            ]
            peak = max(pts, key=lambda p: p["density_score"])
            high_count = sum(1 for p in pts if p["density_score"] >= 6.0)
            step = max(1, len(pts) // 24)
            density_meta = {
                "density_profile": pts[::step][:24],
                "peak_sec": peak["start_sec"],
                "peak_score": peak["density_score"],
                "signal_pct": round(100.0 * high_count / len(pts)),
            }

        record = {
            "video_id": vid,
            "title": enriched["title"],
            "channel_name": enriched["channel_name"],
            "duration_sec": duration_sec,
            "thumbnail_url": enriched.get("thumbnail_url") or build_thumbnail_url(vid),
            "quality_score": quality_score,
            "relevance_score": relevance_score,
            "combined_score": combined_score,
            "scores": scores,
            "chunks_evaluated": int(item["chunks_evaluated"]),
            "cache_hit": False,
            **density_meta,
        }
        await asyncio.to_thread(cache_db.upsert_analyzed_video, record)
        # Index timestamped chunks in background so the scored card streams immediately.
        asyncio.create_task(
            asyncio.to_thread(
                _index_video_chunks_sync,
                vid,
                transcript,
                enriched.get("segments"),
            )
        )
        return {"status": "ok", "video_id": vid, "video": record}


@app.post("/api/search/evaluate")
async def search_evaluate_stream(request: SearchEvaluateRequest):
    query = request.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Search query cannot be empty.")

    user_id = (request.user_id or "anonymous").strip() or "anonymous"

    existing_session = None
    if request.session_id:
        existing_session = await asyncio.to_thread(cache_db.get_search_session, request.session_id)

    if existing_session and existing_session["query"].strip().lower() == query.lower():
        session_id = existing_session["session_id"]
        seen_ids = list(existing_session["seen_video_ids"])
        iteration = existing_session["iteration"] + 1
    else:
        try:
            session_id = str(uuid.UUID(request.session_id)) if request.session_id else str(uuid.uuid4())
        except (ValueError, TypeError):
            session_id = str(uuid.uuid4())
        seen_ids = []
        iteration = 1

    seen_set: Set[str] = set(seen_ids)

    async def event_generator():
        nonlocal seen_ids
        try:
            candidates = _merge_extension_candidates(
                request.candidate_video_ids,
                request.candidate_videos,
                seen_set,
            )
            discovery_source = "extension" if candidates else "yt-dlp"

            yield _format_sse(
                "session",
                {
                    "session_id": session_id,
                    "query": query,
                    "iteration": iteration,
                    "previously_seen_count": len(seen_ids),
                    "discovery_source": discovery_source,
                },
            )

            if not candidates:
                yield _format_sse(
                    "status",
                    {
                        "stage": "discovering",
                        "message": f"Discovering unseen tutorials for '{query}' via yt-dlp...",
                    },
                )
                candidates = await asyncio.to_thread(
                    discover_videos_ytdlp,
                    query,
                    seen_set,
                    request.max_results,
                )

            if not candidates:
                yield _format_sse("curated_picks", {"picks": []})
                yield _format_sse(
                    "done",
                    {
                        "session_id": session_id,
                        "query": query,
                        "iteration": iteration,
                        "discovery_source": discovery_source,
                        "new_videos_count": 0,
                        "total_seen_count": len(seen_ids),
                        "cache_hits": 0,
                        "newly_scored": 0,
                    },
                )
                return

            candidate_ids = [c["video_id"] for c in candidates]
            cached_map = await asyncio.to_thread(cache_db.get_cached_videos, candidate_ids)

            cached_candidates = [c for c in candidates if c["video_id"] in cached_map]
            uncached_candidates = [c for c in candidates if c["video_id"] not in cached_map]

            yield _format_sse(
                "status",
                {
                    "stage": "evaluating",
                    "message": (
                        f"Evaluating up to {min(request.max_results, len(candidates))} unseen tutorials "
                        f"({len(cached_candidates)} cached, {len(uncached_candidates)} fresh)..."
                    ),
                    "total_candidates": len(candidates),
                    "cached_candidates": len(cached_candidates),
                    "discovery_source": discovery_source,
                },
            )

            emitted_videos: List[Dict[str, Any]] = []
            attempted_ids: List[str] = []
            cache_hits = 0
            newly_scored = 0

            # 1. Stream cached hits immediately without re-scoring.
            cached_density_map = await asyncio.to_thread(
                cache_db.get_density_summaries_for_videos,
                [c["video_id"] for c in cached_candidates],
            )
            for cand in cached_candidates:
                if len(emitted_videos) >= request.max_results:
                    break
                vid = cand["video_id"]
                cached = cached_map[vid]
                relevance_score = await asyncio.to_thread(
                    _score_metadata_relevance,
                    cached["title"],
                    cached["channel_name"],
                    query,
                )
                if _is_off_topic_result(cached["title"], cached["channel_name"], query, relevance_score):
                    attempted_ids.append(vid)
                    continue
                density_meta = cached_density_map.get(vid) or {}
                video_payload = {
                    "video_id": vid,
                    "title": cached["title"],
                    "channel_name": cached["channel_name"],
                    "duration_sec": cached["duration_sec"] or cand.get("duration_sec", 0),
                    "thumbnail_url": cached["thumbnail_url"] or cand["thumbnail_url"],
                    "quality_score": cached["quality_score"],
                    "relevance_score": relevance_score,
                    "combined_score": _compute_combined_score(cached["quality_score"], relevance_score),
                    "scores": cached["scores"],
                    "chunks_evaluated": cached["chunks_evaluated"],
                    "cache_hit": True,
                    "iteration": iteration,
                    **density_meta,
                }
                emitted_videos.append(video_payload)
                attempted_ids.append(vid)
                cache_hits += 1
                yield _format_sse("video", video_payload)

            # 2. Fetch transcripts and score uncached candidates (bounded for low-RAM CPUs).
            concurrency = max(1, int(os.environ.get("EVAL_CONCURRENCY", "1")))
            semaphore = asyncio.Semaphore(concurrency)
            idx = 0
            while len(emitted_videos) < request.max_results and idx < len(uncached_candidates):
                needed = request.max_results - len(emitted_videos)
                wave = uncached_candidates[idx : idx + needed]
                idx += len(wave)

                tasks = [
                    asyncio.create_task(_evaluate_uncached_candidate(cand, query, semaphore))
                    for cand in wave
                ]
                for task in asyncio.as_completed(tasks):
                    outcome = await task
                    attempted_ids.append(outcome["video_id"])
                    if outcome["status"] != "ok":
                        continue
                    video_payload = dict(outcome["video"])
                    if _is_off_topic_result(
                        video_payload.get("title", ""),
                        video_payload.get("channel_name", ""),
                        query,
                        float(video_payload.get("relevance_score") or 0.0),
                    ):
                        continue
                    video_payload["iteration"] = iteration
                    emitted_videos.append(video_payload)
                    newly_scored += 1
                    yield _format_sse("video", video_payload)

            updated_seen = list(dict.fromkeys(seen_ids + attempted_ids))
            await asyncio.to_thread(
                cache_db.save_search_session,
                session_id,
                user_id,
                query,
                updated_seen,
                iteration,
            )

            curated = _build_curated_picks(emitted_videos)
            yield _format_sse("curated_picks", {"picks": curated})
            yield _format_sse(
                "done",
                {
                    "session_id": session_id,
                    "query": query,
                    "iteration": iteration,
                    "discovery_source": discovery_source,
                    "new_videos_count": len(emitted_videos),
                    "total_seen_count": len(updated_seen),
                    "cache_hits": cache_hits,
                    "newly_scored": newly_scored,
                },
            )
        except Exception as exc:
            yield _format_sse("error", {"message": str(exc)})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/sessions/{session_id}")
async def get_session_state(session_id: str):
    session = await asyncio.to_thread(cache_db.get_search_session, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Search session not found.")
    return session


# ------------------------------------------------------------------
# NotebookLM-style RAG Folder & Grounded Chat Endpoints
# ------------------------------------------------------------------


class CreateFolderRequest(BaseModel):
    user_id: str = Field(default="anonymous", min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=80)


class AddFolderVideosRequest(BaseModel):
    user_id: str = Field(default="anonymous", min_length=1, max_length=128)
    video_ids: List[str] = Field(..., min_length=1)


class FolderChatRequest(BaseModel):
    user_id: str = Field(default="anonymous", min_length=1, max_length=128)
    message: str = Field(default="", max_length=2000)
    action: Optional[str] = Field(default=None)
    provider: Optional[str] = Field(default=None)
    api_key: Optional[str] = Field(default=None, max_length=512)


ACTION_DISPLAY_LABELS = {
    "study_guide": "Generate a comprehensive Study Guide across these videos.",
    "compare": "Compare approaches, depth, and trade-offs across these videos.",
    "checklist": "Extract a practical step-by-step Action Checklist from these videos.",
}


@app.get("/api/rag/status")
async def rag_status_endpoint():
    return await get_rag_backend_status()


@app.get("/api/videos/analyzed")
async def list_analyzed_videos_endpoint(q: str = "", limit: int = 40):
    videos = await asyncio.to_thread(cache_db.list_analyzed_videos, q, limit)
    vids = [v["video_id"] for v in videos]
    density_map = await asyncio.to_thread(cache_db.get_density_summaries_for_videos, vids)
    enriched = [{**v, **(density_map.get(v["video_id"]) or {})} for v in videos]
    return {"videos": enriched}


@app.get("/api/folders")
async def list_user_folders(user_id: str = "anonymous"):
    folders = await asyncio.to_thread(cache_db.list_folders, user_id.strip() or "anonymous")
    return {"folders": folders}


@app.post("/api/folders")
async def create_user_folder(request: CreateFolderRequest):
    folder = await asyncio.to_thread(
        cache_db.create_folder,
        request.user_id.strip() or "anonymous",
        request.name.strip(),
    )
    return {"folder": folder}


@app.delete("/api/folders/{folder_id}")
async def delete_user_folder(folder_id: str, user_id: str = "anonymous"):
    deleted = await asyncio.to_thread(
        cache_db.delete_folder,
        folder_id,
        user_id.strip() or "anonymous",
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Folder not found.")
    return {"deleted": True, "folder_id": folder_id}


async def _ensure_video_indexed_for_rag(video_id: str) -> None:
    """Ensure video metadata and timestamped chunks exist in DB before folder chat."""
    has_chunks = await asyncio.to_thread(cache_db.has_video_chunks, video_id)
    cached = await asyncio.to_thread(cache_db.get_cached_videos, [video_id])
    if has_chunks and video_id in cached:
        return

    fetched = await asyncio.to_thread(fetch_transcript_and_metadata_sync, video_id)
    if not fetched:
        if video_id not in cached:
            raise HTTPException(
                status_code=400,
                detail=f"Could not fetch English transcript for video {video_id}.",
            )
        return

    transcript = fetched["transcript"]
    if video_id not in cached:
        scored = await asyncio.to_thread(_score_texts_sync, [transcript], None)
        scores = scored[0]["scores"]
        record = {
            "video_id": video_id,
            "title": fetched["title"],
            "channel_name": fetched["channel_name"],
            "duration_sec": int(fetched.get("duration_sec") or 0),
            "thumbnail_url": fetched["thumbnail_url"],
            "quality_score": round(sum(scores.values()) / len(TARGET_COLS), 2),
            "relevance_score": 0.0,
            "scores": scores,
            "chunks_evaluated": int(scored[0]["chunks_evaluated"]),
        }
        await asyncio.to_thread(cache_db.upsert_analyzed_video, record)

    if not has_chunks:
        await asyncio.to_thread(
            _index_video_chunks_sync,
            video_id,
            transcript,
            fetched.get("segments"),
        )


@app.post("/api/folders/{folder_id}/videos")
async def add_videos_to_user_folder(folder_id: str, request: AddFolderVideosRequest):
    uid = request.user_id.strip() or "anonymous"
    folder = await asyncio.to_thread(cache_db.get_folder, folder_id, uid)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")

    clean_ids: List[str] = []
    for raw in request.video_ids:
        vid = normalize_video_id(raw)
        if vid and vid not in clean_ids:
            clean_ids.append(vid)

    if not clean_ids:
        raise HTTPException(status_code=400, detail="No valid YouTube video IDs provided.")

    await asyncio.gather(*[_ensure_video_indexed_for_rag(vid) for vid in clean_ids])
    await asyncio.to_thread(cache_db.add_videos_to_folder, folder_id, clean_ids)
    updated = await asyncio.to_thread(cache_db.get_folder, folder_id, uid)
    return {"folder": updated}


@app.delete("/api/folders/{folder_id}/videos/{video_id}")
async def remove_video_from_user_folder(folder_id: str, video_id: str, user_id: str = "anonymous"):
    uid = user_id.strip() or "anonymous"
    folder = await asyncio.to_thread(cache_db.get_folder, folder_id, uid)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")
    await asyncio.to_thread(cache_db.remove_video_from_folder, folder_id, video_id)
    updated = await asyncio.to_thread(cache_db.get_folder, folder_id, uid)
    return {"folder": updated}


@app.get("/api/folders/{folder_id}/messages")
async def get_folder_chat_messages(folder_id: str, user_id: str = "anonymous"):
    uid = user_id.strip() or "anonymous"
    folder = await asyncio.to_thread(cache_db.get_folder, folder_id, uid)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")
    messages = await asyncio.to_thread(cache_db.get_rag_messages, folder_id)
    return {"folder": folder, "messages": messages}


@app.post("/api/folders/{folder_id}/chat")
async def chat_with_folder(folder_id: str, request: FolderChatRequest):
    uid = request.user_id.strip() or "anonymous"
    folder = await asyncio.to_thread(cache_db.get_folder, folder_id, uid)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")
    if not folder["videos"]:
        raise HTTPException(status_code=400, detail="Add at least one video to this folder before chatting.")

    action = request.action if request.action in ACTION_PROMPTS else None
    user_text = request.message.strip()
    if not user_text:
        if action:
            user_text = ACTION_DISPLAY_LABELS[action]
        else:
            raise HTTPException(status_code=400, detail="Message cannot be empty.")

    history = await asyncio.to_thread(cache_db.get_rag_messages, folder_id)
    user_msg = await asyncio.to_thread(
        cache_db.append_rag_message,
        folder_id,
        "user",
        user_text,
        [],
        action,
    )

    videos_by_id = {v["video_id"]: v for v in folder["videos"]}
    video_ids = list(videos_by_id.keys())
    all_chunks = await asyncio.to_thread(cache_db.get_chunks_for_videos, video_ids, False)

    max_chars = 2400 if (request.provider or "auto").lower() == "ollama" else 28000
    selected_chunks = select_direct_transcript_slices(
        all_chunks, video_ids, max_chars=max_chars, query=user_text
    )

    rag_result = await generate_grounded_answer(
        user_query=user_text,
        action=action,
        folder_name=folder["name"],
        videos_by_id=videos_by_id,
        selected_chunks=selected_chunks,
        history=history,
        preferred_provider=request.provider,
        preferred_api_key=request.api_key,
    )

    assistant_msg = await asyncio.to_thread(
        cache_db.append_rag_message,
        folder_id,
        "assistant",
        rag_result["answer"],
        rag_result["citations"],
        action,
    )

    return {
        "user_message": user_msg,
        "assistant_message": assistant_msg,
    }


@app.post("/api/folders/{folder_id}/chat/stream")
async def chat_with_folder_stream(folder_id: str, request: FolderChatRequest):
    uid = request.user_id.strip() or "anonymous"
    folder = await asyncio.to_thread(cache_db.get_folder, folder_id, uid)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")
    if not folder["videos"]:
        raise HTTPException(status_code=400, detail="Add at least one video to this folder before chatting.")

    action = request.action if request.action in ACTION_PROMPTS else None
    user_text = request.message.strip()
    if not user_text:
        if action:
            user_text = ACTION_DISPLAY_LABELS[action]
        else:
            raise HTTPException(status_code=400, detail="Message cannot be empty.")

    history = await asyncio.to_thread(cache_db.get_rag_messages, folder_id)
    user_msg = await asyncio.to_thread(
        cache_db.append_rag_message,
        folder_id,
        "user",
        user_text,
        [],
        action,
    )

    videos_by_id = {v["video_id"]: v for v in folder["videos"]}
    video_ids = list(videos_by_id.keys())
    all_chunks = await asyncio.to_thread(cache_db.get_chunks_for_videos, video_ids, False)

    max_chars = 2400 if (request.provider or "auto").lower() == "ollama" else 28000
    selected_chunks = select_direct_transcript_slices(
        all_chunks, video_ids, max_chars=max_chars, query=user_text
    )

    async def event_stream():
        try:
            yield _format_sse("user_message", {"user_message": user_msg})
            yield _format_sse(
                "status",
                {
                    "message": f"Loaded transcripts for {len(video_ids)} video(s) — streaming answer..."
                },
            )

            final_payload = None
            async for kind, payload in stream_grounded_answer(
                user_query=user_text,
                action=action,
                folder_name=folder["name"],
                videos_by_id=videos_by_id,
                selected_chunks=selected_chunks,
                history=history,
                preferred_provider=request.provider,
                preferred_api_key=request.api_key,
            ):
                if kind == "token":
                    yield _format_sse("token", {"token": payload})
                elif kind == "done":
                    final_payload = payload

            final_payload = final_payload or {"answer": "", "citations": [], "model_used": None}
            assistant_msg = await asyncio.to_thread(
                cache_db.append_rag_message,
                folder_id,
                "assistant",
                final_payload["answer"],
                final_payload["citations"],
                action,
            )
            yield _format_sse(
                "done",
                {
                    "assistant_message": assistant_msg,
                    "model_used": final_payload.get("model_used"),
                },
            )
        except Exception as exc:
            yield _format_sse("error", {"message": str(exc)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/storage/status")
async def storage_status_endpoint():
    return get_storage_status()


@app.get("/api/realtime/status")
async def realtime_status_endpoint():
    rt_url = os.environ.get("NEON_REALTIME_URL", "").strip()
    has_secret = bool(os.environ.get("NEON_REALTIME_SECRET", "").strip())
    return {
        "configured": bool(rt_url and has_secret),
        "url": rt_url or None,
    }


@app.post("/api/folders/{folder_id}/export")
async def export_folder_to_storage(folder_id: str, user_id: str = "anonymous"):
    if not is_storage_configured():
        raise HTTPException(status_code=503, detail="Neon Object Storage is not configured.")
    uid = user_id.strip() or "anonymous"
    folder = await asyncio.to_thread(cache_db.get_folder, folder_id, uid)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")
    messages = await asyncio.to_thread(cache_db.get_rag_messages, folder_id)

    lines = [
        f"# {folder['name']}",
        "",
        f"Exported from YT Rating System ({len(folder['videos'])} videos, {len(messages)} messages).",
        "",
        "## Videos",
    ]
    for v in folder["videos"]:
        lines.append(
            f"- [{v['title']}](https://www.youtube.com/watch?v={v['video_id']}) — "
            f"{v.get('channel_name', '')} (Quality: {v.get('quality_score', 0)}/10)"
        )
    if messages:
        lines.extend(["", "## Chat History", ""])
        for m in messages:
            role_label = "You" if m["role"] == "user" else "Assistant"
            lines.append(f"### {role_label}")
            lines.append(m["content"])
            lines.append("")

    content = "\n".join(lines).encode("utf-8")
    key = f"exports/{folder_id}/notebook-{int(time.time())}.md"
    meta = await asyncio.to_thread(
        upload_object,
        key,
        content,
        "text/markdown; charset=utf-8",
    )
    url = await asyncio.to_thread(get_presigned_url, key, 3600)
    return {**meta, "url": url}


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "models_loaded": len(trained_models),
        "db_backend": cache_db.backend,
        "storage_configured": is_storage_configured(),
        "realtime_configured": bool(
            os.environ.get("NEON_REALTIME_URL", "").strip()
            and os.environ.get("NEON_REALTIME_SECRET", "").strip()
        ),
    }
