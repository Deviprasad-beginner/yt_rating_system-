import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import joblib
import numpy as np
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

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
MAX_CHUNKS_PER_VIDEO = 60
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

print("[+] Loading embedder and calibrated LightGBM models...")
embedder = SentenceTransformer("all-MiniLM-L6-v2")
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

        aggregated.append(
            {
                "scores": scores,
                "chunks_evaluated": n_chunks,
                "relevance_score": rel_score,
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


@app.get("/health")
async def health_check():
    return {"status": "healthy", "models_loaded": len(trained_models)}
