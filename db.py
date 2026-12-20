"""Database persistence layer for global video cache and iterative search sessions.

Uses PostgreSQL when DATABASE_URL is configured (with psycopg v3) and falls back
to local SQLite automatically when DATABASE_URL is unset so local runs work out of
the box without requiring a separate Postgres server.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SQLITE_PATH = BASE_DIR / "users.db"


def _load_env_file() -> None:
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file()

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class CacheDatabase:
    """Unified repository supporting PostgreSQL (primary) and SQLite (fallback)."""

    def __init__(
        self,
        database_url: Optional[str] = None,
        sqlite_path: Path = DEFAULT_SQLITE_PATH,
    ) -> None:
        raw_url = (database_url if database_url is not None else os.environ.get("DATABASE_URL", "")).strip()
        self.database_url = raw_url
        self.direct_database_url = os.environ.get("DATABASE_URL_UNPOOLED", "").strip() or raw_url
        self.sqlite_path = Path(sqlite_path)
        self.backend = "postgres" if raw_url.startswith(("postgres://", "postgresql://")) else "sqlite"

        if self.backend == "postgres" and psycopg is None:
            raise RuntimeError(
                "DATABASE_URL points to PostgreSQL, but 'psycopg' is not installed. "
                "Install it with: pip install 'psycopg[binary]'"
            )

    def _pg_conn(self, direct: bool = False):
        url = self.direct_database_url if direct else self.database_url
        return psycopg.connect(url, row_factory=dict_row)

    @contextmanager
    def _sqlite_conn(self):
        conn = sqlite3.connect(self.sqlite_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def init_tables(self) -> None:
        if self.backend == "postgres":
            with self._pg_conn(direct=True) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS analyzed_videos (
                            video_id TEXT PRIMARY KEY,
                            title TEXT NOT NULL,
                            channel_name TEXT NOT NULL,
                            duration_sec INTEGER NOT NULL DEFAULT 0,
                            thumbnail_url TEXT NOT NULL,
                            quality_score DOUBLE PRECISION NOT NULL,
                            relevance_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                            scores_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                            chunks_evaluated INTEGER NOT NULL DEFAULT 0,
                            teaching_style TEXT,
                            tone TEXT,
                            leaning TEXT,
                            one_line_verdict TEXT,
                            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS search_sessions (
                            session_id UUID PRIMARY KEY,
                            user_id TEXT NOT NULL,
                            query TEXT NOT NULL,
                            seen_video_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
                            iteration INTEGER NOT NULL DEFAULT 1,
                            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                    cur.execute(
                        """
                        CREATE INDEX IF NOT EXISTS idx_search_sessions_user_id
                        ON search_sessions (user_id);
                        """
                    )
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS video_chunks (
                            id SERIAL PRIMARY KEY,
                            video_id TEXT NOT NULL,
                            chunk_index INTEGER NOT NULL,
                            start_sec INTEGER NOT NULL DEFAULT 0,
                            chunk_text TEXT NOT NULL,
                            chunk_quality DOUBLE PRECISION NOT NULL DEFAULT 5.0,
                            density_score DOUBLE PRECISION NOT NULL DEFAULT 5.0,
                            embedding_json JSONB NOT NULL,
                            UNIQUE (video_id, chunk_index)
                        );
                        """
                    )
                    cur.execute(
                        """
                        CREATE INDEX IF NOT EXISTS idx_video_chunks_video_id
                        ON video_chunks (video_id);
                        """
                    )
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS rag_folders (
                            folder_id UUID PRIMARY KEY,
                            user_id TEXT NOT NULL,
                            name TEXT NOT NULL,
                            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                    cur.execute(
                        """
                        CREATE INDEX IF NOT EXISTS idx_rag_folders_user_id
                        ON rag_folders (user_id);
                        """
                    )
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS rag_folder_videos (
                            folder_id UUID NOT NULL,
                            video_id TEXT NOT NULL,
                            added_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                            PRIMARY KEY (folder_id, video_id)
                        );
                        """
                    )
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS rag_messages (
                            id SERIAL PRIMARY KEY,
                            folder_id UUID NOT NULL,
                            role TEXT NOT NULL,
                            content TEXT NOT NULL,
                            citations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                            action_type TEXT,
                            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                    cur.execute(
                        """
                        CREATE INDEX IF NOT EXISTS idx_rag_messages_folder_id
                        ON rag_messages (folder_id);
                        """
                    )
                conn.commit()
            return

        with self._sqlite_conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS analyzed_videos (
                    video_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    channel_name TEXT NOT NULL,
                    duration_sec INTEGER NOT NULL DEFAULT 0,
                    thumbnail_url TEXT NOT NULL,
                    quality_score REAL NOT NULL,
                    relevance_score REAL NOT NULL DEFAULT 0.0,
                    scores_json TEXT NOT NULL DEFAULT '{}',
                    chunks_evaluated INTEGER NOT NULL DEFAULT 0,
                    teaching_style TEXT,
                    tone TEXT,
                    leaning TEXT,
                    one_line_verdict TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS search_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    query TEXT NOT NULL,
                    seen_video_ids TEXT NOT NULL DEFAULT '[]',
                    iteration INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_search_sessions_user_id
                ON search_sessions (user_id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS video_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    video_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    start_sec INTEGER NOT NULL DEFAULT 0,
                    chunk_text TEXT NOT NULL,
                    chunk_quality REAL NOT NULL DEFAULT 5.0,
                    density_score REAL NOT NULL DEFAULT 5.0,
                    embedding_json TEXT NOT NULL,
                    UNIQUE (video_id, chunk_index)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_video_chunks_video_id
                ON video_chunks (video_id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_folders (
                    folder_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_rag_folders_user_id
                ON rag_folders (user_id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_folder_videos (
                    folder_id TEXT NOT NULL,
                    video_id TEXT NOT NULL,
                    added_at TEXT NOT NULL,
                    PRIMARY KEY (folder_id, video_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    folder_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    action_type TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_rag_messages_folder_id
                ON rag_messages (folder_id)
                """
            )
            conn.commit()

    @staticmethod
    def _deserialize_video_row(row: Dict[str, Any]) -> Dict[str, Any]:
        scores = row.get("scores_json") or {}
        if isinstance(scores, str):
            try:
                scores = json.loads(scores)
            except json.JSONDecodeError:
                scores = {}
        created_at = row.get("created_at")
        if isinstance(created_at, datetime):
            created_at = created_at.isoformat()
        return {
            "video_id": row["video_id"],
            "title": row["title"],
            "channel_name": row["channel_name"],
            "duration_sec": int(row.get("duration_sec") or 0),
            "thumbnail_url": row["thumbnail_url"],
            "quality_score": float(row["quality_score"]),
            "relevance_score": float(row.get("relevance_score") or 0.0),
            "scores": scores,
            "chunks_evaluated": int(row.get("chunks_evaluated") or 0),
            "created_at": created_at,
        }

    @staticmethod
    def _deserialize_session_row(row: Dict[str, Any]) -> Dict[str, Any]:
        seen = row.get("seen_video_ids") or []
        if isinstance(seen, str):
            try:
                seen = json.loads(seen)
            except json.JSONDecodeError:
                seen = []
        updated_at = row.get("updated_at")
        if isinstance(updated_at, datetime):
            updated_at = updated_at.isoformat()
        return {
            "session_id": str(row["session_id"]),
            "user_id": row["user_id"],
            "query": row["query"],
            "seen_video_ids": list(seen),
            "iteration": int(row.get("iteration") or 1),
            "updated_at": updated_at,
        }

    def get_cached_videos(self, video_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not video_ids:
            return {}
        unique_ids = list(dict.fromkeys(video_ids))

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT video_id, title, channel_name, duration_sec, thumbnail_url,
                               quality_score, relevance_score, scores_json, chunks_evaluated, created_at
                        FROM analyzed_videos
                        WHERE video_id = ANY(%s)
                        """,
                        (unique_ids,),
                    )
                    rows = cur.fetchall()
            return {r["video_id"]: self._deserialize_video_row(r) for r in rows}

        placeholders = ",".join("?" for _ in unique_ids)
        with self._sqlite_conn() as conn:
            rows = conn.execute(
                f"""
                SELECT video_id, title, channel_name, duration_sec, thumbnail_url,
                       quality_score, relevance_score, scores_json, chunks_evaluated, created_at
                FROM analyzed_videos
                WHERE video_id IN ({placeholders})
                """,
                unique_ids,
            ).fetchall()
        return {r["video_id"]: self._deserialize_video_row(dict(r)) for r in rows}

    def list_analyzed_videos(self, search: str = "", limit: int = 40) -> List[Dict[str, Any]]:
        clean_search = (search or "").strip().lower()
        safe_limit = max(1, min(100, int(limit)))

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    if clean_search:
                        like_pat = f"%{clean_search}%"
                        cur.execute(
                            """
                            SELECT video_id, title, channel_name, duration_sec, thumbnail_url,
                                   quality_score, relevance_score, scores_json, chunks_evaluated, created_at
                            FROM analyzed_videos
                            WHERE LOWER(title) LIKE %s OR LOWER(channel_name) LIKE %s
                            ORDER BY created_at DESC
                            LIMIT %s
                            """,
                            (like_pat, like_pat, safe_limit),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT video_id, title, channel_name, duration_sec, thumbnail_url,
                                   quality_score, relevance_score, scores_json, chunks_evaluated, created_at
                            FROM analyzed_videos
                            ORDER BY created_at DESC
                            LIMIT %s
                            """,
                            (safe_limit,),
                        )
                    rows = cur.fetchall()
            return [self._deserialize_video_row(r) for r in rows]

        with self._sqlite_conn() as conn:
            if clean_search:
                like_pat = f"%{clean_search}%"
                rows = conn.execute(
                    """
                    SELECT video_id, title, channel_name, duration_sec, thumbnail_url,
                           quality_score, relevance_score, scores_json, chunks_evaluated, created_at
                    FROM analyzed_videos
                    WHERE LOWER(title) LIKE ? OR LOWER(channel_name) LIKE ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (like_pat, like_pat, safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT video_id, title, channel_name, duration_sec, thumbnail_url,
                           quality_score, relevance_score, scores_json, chunks_evaluated, created_at
                    FROM analyzed_videos
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (safe_limit,),
                ).fetchall()
        return [self._deserialize_video_row(dict(r)) for r in rows]

    def upsert_analyzed_video(self, record: Dict[str, Any]) -> None:
        scores_payload = json.dumps(record.get("scores") or {})
        now_iso = _utc_now_iso()

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO analyzed_videos (
                            video_id, title, channel_name, duration_sec, thumbnail_url,
                            quality_score, relevance_score, scores_json, chunks_evaluated, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, CAST(%s AS JSONB), %s, CURRENT_TIMESTAMP)
                        ON CONFLICT (video_id) DO UPDATE SET
                            title = EXCLUDED.title,
                            channel_name = EXCLUDED.channel_name,
                            duration_sec = EXCLUDED.duration_sec,
                            thumbnail_url = EXCLUDED.thumbnail_url,
                            quality_score = EXCLUDED.quality_score,
                            relevance_score = EXCLUDED.relevance_score,
                            scores_json = EXCLUDED.scores_json,
                            chunks_evaluated = EXCLUDED.chunks_evaluated
                        """,
                        (
                            record["video_id"],
                            record["title"],
                            record["channel_name"],
                            int(record.get("duration_sec") or 0),
                            record["thumbnail_url"],
                            float(record["quality_score"]),
                            float(record.get("relevance_score") or 0.0),
                            scores_payload,
                            int(record.get("chunks_evaluated") or 0),
                        ),
                    )
                conn.commit()
            return

        with self._sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO analyzed_videos (
                    video_id, title, channel_name, duration_sec, thumbnail_url,
                    quality_score, relevance_score, scores_json, chunks_evaluated, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_id) DO UPDATE SET
                    title = excluded.title,
                    channel_name = excluded.channel_name,
                    duration_sec = excluded.duration_sec,
                    thumbnail_url = excluded.thumbnail_url,
                    quality_score = excluded.quality_score,
                    relevance_score = excluded.relevance_score,
                    scores_json = excluded.scores_json,
                    chunks_evaluated = excluded.chunks_evaluated
                """,
                (
                    record["video_id"],
                    record["title"],
                    record["channel_name"],
                    int(record.get("duration_sec") or 0),
                    record["thumbnail_url"],
                    float(record["quality_score"]),
                    float(record.get("relevance_score") or 0.0),
                    scores_payload,
                    int(record.get("chunks_evaluated") or 0),
                    now_iso,
                ),
            )
            conn.commit()

    def get_search_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            normalized_id = str(uuid.UUID(session_id))
        except (ValueError, TypeError):
            return None

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT session_id, user_id, query, seen_video_ids, iteration, updated_at
                        FROM search_sessions
                        WHERE session_id = CAST(%s AS UUID)
                        """,
                        (normalized_id,),
                    )
                    row = cur.fetchone()
            return self._deserialize_session_row(row) if row else None

        with self._sqlite_conn() as conn:
            row = conn.execute(
                """
                SELECT session_id, user_id, query, seen_video_ids, iteration, updated_at
                FROM search_sessions
                WHERE session_id = ?
                """,
                (normalized_id,),
            ).fetchone()
        return self._deserialize_session_row(dict(row)) if row else None

    def save_search_session(
        self,
        session_id: str,
        user_id: str,
        query: str,
        seen_video_ids: List[str],
        iteration: int,
    ) -> Dict[str, Any]:
        normalized_id = str(uuid.UUID(session_id))
        deduped_seen = list(dict.fromkeys(seen_video_ids))
        seen_json = json.dumps(deduped_seen)
        now_iso = _utc_now_iso()

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO search_sessions (
                            session_id, user_id, query, seen_video_ids, iteration, updated_at
                        )
                        VALUES (CAST(%s AS UUID), %s, %s, CAST(%s AS JSONB), %s, CURRENT_TIMESTAMP)
                        ON CONFLICT (session_id) DO UPDATE SET
                            user_id = EXCLUDED.user_id,
                            query = EXCLUDED.query,
                            seen_video_ids = EXCLUDED.seen_video_ids,
                            iteration = EXCLUDED.iteration,
                            updated_at = CURRENT_TIMESTAMP
                        """,
                        (normalized_id, user_id, query, seen_json, iteration),
                    )
                conn.commit()
            return {
                "session_id": normalized_id,
                "user_id": user_id,
                "query": query,
                "seen_video_ids": deduped_seen,
                "iteration": iteration,
                "updated_at": now_iso,
            }

        with self._sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO search_sessions (
                    session_id, user_id, query, seen_video_ids, iteration, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    query = excluded.query,
                    seen_video_ids = excluded.seen_video_ids,
                    iteration = excluded.iteration,
                    updated_at = excluded.updated_at
                """,
                (normalized_id, user_id, query, seen_json, iteration, now_iso),
            )
            conn.commit()
        return {
            "session_id": normalized_id,
            "user_id": user_id,
            "query": query,
            "seen_video_ids": deduped_seen,
            "iteration": iteration,
            "updated_at": now_iso,
        }

    # ------------------------------------------------------------------
    # RAG Video Chunks
    # ------------------------------------------------------------------

    def has_video_chunks(self, video_id: str) -> bool:
        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT 1 FROM video_chunks WHERE video_id = %s LIMIT 1",
                        (video_id,),
                    )
                    return cur.fetchone() is not None

        with self._sqlite_conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM video_chunks WHERE video_id = ? LIMIT 1",
                (video_id,),
            ).fetchone()
            return row is not None

    def replace_video_chunks(self, video_id: str, chunks: List[Dict[str, Any]]) -> None:
        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM video_chunks WHERE video_id = %s", (video_id,))
                    for c in chunks:
                        emb_json = json.dumps(c["embedding"])
                        cur.execute(
                            """
                            INSERT INTO video_chunks (
                                video_id, chunk_index, start_sec, chunk_text,
                                chunk_quality, density_score, embedding_json
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, CAST(%s AS JSONB))
                            """,
                            (
                                video_id,
                                int(c["chunk_index"]),
                                int(c.get("start_sec") or 0),
                                c["chunk_text"],
                                float(c.get("chunk_quality") or 5.0),
                                float(c.get("density_score") or 5.0),
                                emb_json,
                            ),
                        )
                conn.commit()
            return

        with self._sqlite_conn() as conn:
            conn.execute("DELETE FROM video_chunks WHERE video_id = ?", (video_id,))
            conn.executemany(
                """
                INSERT INTO video_chunks (
                    video_id, chunk_index, start_sec, chunk_text,
                    chunk_quality, density_score, embedding_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        video_id,
                        int(c["chunk_index"]),
                        int(c.get("start_sec") or 0),
                        c["chunk_text"],
                        float(c.get("chunk_quality") or 5.0),
                        float(c.get("density_score") or 5.0),
                        json.dumps(c["embedding"]),
                    )
                    for c in chunks
                ],
            )
            conn.commit()

    def get_density_summaries_for_videos(self, video_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        """Return lightweight per-chunk density sparkbar data, peak timestamp, and high-signal %."""
        if not video_ids:
            return {}
        unique_ids = list(dict.fromkeys(video_ids))
        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT video_id, chunk_index, start_sec, density_score
                        FROM video_chunks
                        WHERE video_id = ANY(%s)
                        ORDER BY video_id, chunk_index
                        """,
                        (unique_ids,),
                    )
                    rows = cur.fetchall()
        else:
            placeholders = ",".join("?" for _ in unique_ids)
            with self._sqlite_conn() as conn:
                raw_rows = conn.execute(
                    f"""
                    SELECT video_id, chunk_index, start_sec, density_score
                    FROM video_chunks
                    WHERE video_id IN ({placeholders})
                    ORDER BY video_id, chunk_index
                    """,
                    unique_ids,
                ).fetchall()
                rows = [dict(r) for r in raw_rows]

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            grouped.setdefault(r["video_id"], []).append(
                {
                    "start_sec": int(r.get("start_sec") or 0),
                    "density_score": round(float(r.get("density_score") or 5.0), 1),
                }
            )

        summaries: Dict[str, Dict[str, Any]] = {}
        for vid, pts in grouped.items():
            if not pts:
                continue
            peak = max(pts, key=lambda p: p["density_score"])
            high_count = sum(1 for p in pts if p["density_score"] >= 6.0)
            signal_pct = round(100.0 * high_count / len(pts))
            # Downsample sparkbar to at most 24 clean bars
            step = max(1, len(pts) // 24)
            bars = pts[::step][:24]
            summaries[vid] = {
                "density_profile": bars,
                "peak_sec": peak["start_sec"],
                "peak_score": peak["density_score"],
                "signal_pct": signal_pct,
            }
        return summaries

    def get_chunks_for_videos(
        self, video_ids: List[str], include_embeddings: bool = True
    ) -> List[Dict[str, Any]]:
        if not video_ids:
            return []
        unique_ids = list(dict.fromkeys(video_ids))
        cols = (
            "video_id, chunk_index, start_sec, chunk_text, chunk_quality, density_score, embedding_json"
            if include_embeddings
            else "video_id, chunk_index, start_sec, chunk_text, chunk_quality, density_score"
        )

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        SELECT {cols}
                        FROM video_chunks
                        WHERE video_id = ANY(%s)
                        ORDER BY video_id, chunk_index
                        """,
                        (unique_ids,),
                    )
                    rows = cur.fetchall()
        else:
            placeholders = ",".join("?" for _ in unique_ids)
            with self._sqlite_conn() as conn:
                raw_rows = conn.execute(
                    f"""
                    SELECT {cols}
                    FROM video_chunks
                    WHERE video_id IN ({placeholders})
                    ORDER BY video_id, chunk_index
                    """,
                    unique_ids,
                ).fetchall()
                rows = [dict(r) for r in raw_rows]

        results: List[Dict[str, Any]] = []
        for r in rows:
            emb = r.get("embedding_json") if include_embeddings else None
            if include_embeddings and isinstance(emb, str):
                emb = json.loads(emb)
            results.append(
                {
                    "video_id": r["video_id"],
                    "chunk_index": int(r["chunk_index"]),
                    "start_sec": int(r.get("start_sec") or 0),
                    "chunk_text": r["chunk_text"],
                    "chunk_quality": float(r.get("chunk_quality") or 5.0),
                    "density_score": float(r.get("density_score") or 5.0),
                    "embedding": emb,
                }
            )
        return results

    # ------------------------------------------------------------------
    # RAG Personalized Folders & Chat
    # ------------------------------------------------------------------

    def create_folder(self, user_id: str, name: str) -> Dict[str, Any]:
        folder_id = str(uuid.uuid4())
        clean_name = name.strip()
        now_iso = _utc_now_iso()

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO rag_folders (folder_id, user_id, name, created_at)
                        VALUES (CAST(%s AS UUID), %s, %s, CURRENT_TIMESTAMP)
                        """,
                        (folder_id, user_id, clean_name),
                    )
                conn.commit()
        else:
            with self._sqlite_conn() as conn:
                conn.execute(
                    """
                    INSERT INTO rag_folders (folder_id, user_id, name, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (folder_id, user_id, clean_name, now_iso),
                )
                conn.commit()

        return {
            "folder_id": folder_id,
            "user_id": user_id,
            "name": clean_name,
            "created_at": now_iso,
            "videos": [],
        }

    def list_folders(self, user_id: str) -> List[Dict[str, Any]]:
        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT folder_id, user_id, name, created_at
                        FROM rag_folders
                        WHERE user_id = %s
                        ORDER BY created_at DESC
                        """,
                        (user_id,),
                    )
                    folders = cur.fetchall()
                    cur.execute(
                        """
                        SELECT fv.folder_id, av.video_id, av.title, av.channel_name,
                               av.duration_sec, av.thumbnail_url, av.quality_score,
                               av.scores_json, av.chunks_evaluated
                        FROM rag_folder_videos fv
                        JOIN rag_folders f ON f.folder_id = fv.folder_id
                        JOIN analyzed_videos av ON av.video_id = fv.video_id
                        WHERE f.user_id = %s
                        ORDER BY fv.added_at DESC
                        """,
                        (user_id,),
                    )
                    video_rows = cur.fetchall()
        else:
            with self._sqlite_conn() as conn:
                folders = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT folder_id, user_id, name, created_at
                        FROM rag_folders
                        WHERE user_id = ?
                        ORDER BY created_at DESC
                        """,
                        (user_id,),
                    ).fetchall()
                ]
                video_rows = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT fv.folder_id, av.video_id, av.title, av.channel_name,
                               av.duration_sec, av.thumbnail_url, av.quality_score,
                               av.scores_json, av.chunks_evaluated
                        FROM rag_folder_videos fv
                        JOIN rag_folders f ON f.folder_id = fv.folder_id
                        JOIN analyzed_videos av ON av.video_id = fv.video_id
                        WHERE f.user_id = ?
                        ORDER BY fv.added_at DESC
                        """,
                        (user_id,),
                    ).fetchall()
                ]

        videos_by_folder: Dict[str, List[Dict[str, Any]]] = {}
        for vr in video_rows:
            fid = str(vr["folder_id"])
            videos_by_folder.setdefault(fid, []).append(self._deserialize_video_row(vr))

        result: List[Dict[str, Any]] = []
        for f in folders:
            fid = str(f["folder_id"])
            created_at = f.get("created_at")
            if isinstance(created_at, datetime):
                created_at = created_at.isoformat()
            vids = videos_by_folder.get(fid, [])
            result.append(
                {
                    "folder_id": fid,
                    "user_id": f["user_id"],
                    "name": f["name"],
                    "created_at": created_at,
                    "videos": vids,
                }
            )
        return result

    def get_folder(self, folder_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        try:
            normalized_id = str(uuid.UUID(folder_id))
        except (ValueError, TypeError):
            return None

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    if user_id:
                        cur.execute(
                            "SELECT folder_id, user_id, name, created_at FROM rag_folders WHERE folder_id = CAST(%s AS UUID) AND user_id = %s",
                            (normalized_id, user_id),
                        )
                    else:
                        cur.execute(
                            "SELECT folder_id, user_id, name, created_at FROM rag_folders WHERE folder_id = CAST(%s AS UUID)",
                            (normalized_id,),
                        )
                    folder = cur.fetchone()
                    if not folder:
                        return None
                    cur.execute(
                        """
                        SELECT av.video_id, av.title, av.channel_name, av.duration_sec,
                               av.thumbnail_url, av.quality_score, av.relevance_score,
                               av.scores_json, av.chunks_evaluated, av.created_at
                        FROM rag_folder_videos fv
                        JOIN analyzed_videos av ON av.video_id = fv.video_id
                        WHERE fv.folder_id = CAST(%s AS UUID)
                        ORDER BY fv.added_at DESC
                        """,
                        (normalized_id,),
                    )
                    video_rows = cur.fetchall()
        else:
            with self._sqlite_conn() as conn:
                if user_id:
                    row = conn.execute(
                        "SELECT folder_id, user_id, name, created_at FROM rag_folders WHERE folder_id = ? AND user_id = ?",
                        (normalized_id, user_id),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT folder_id, user_id, name, created_at FROM rag_folders WHERE folder_id = ?",
                        (normalized_id,),
                    ).fetchone()
                if not row:
                    return None
                folder = dict(row)
                video_rows = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT av.video_id, av.title, av.channel_name, av.duration_sec,
                               av.thumbnail_url, av.quality_score, av.relevance_score,
                               av.scores_json, av.chunks_evaluated, av.created_at
                        FROM rag_folder_videos fv
                        JOIN analyzed_videos av ON av.video_id = fv.video_id
                        WHERE fv.folder_id = ?
                        ORDER BY fv.added_at DESC
                        """,
                        (normalized_id,),
                    ).fetchall()
                ]

        created_at = folder.get("created_at")
        if isinstance(created_at, datetime):
            created_at = created_at.isoformat()
        return {
            "folder_id": str(folder["folder_id"]),
            "user_id": folder["user_id"],
            "name": folder["name"],
            "created_at": created_at,
            "videos": [self._deserialize_video_row(r) for r in video_rows],
        }

    def delete_folder(self, folder_id: str, user_id: str) -> bool:
        try:
            normalized_id = str(uuid.UUID(folder_id))
        except (ValueError, TypeError):
            return False

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT 1 FROM rag_folders WHERE folder_id = CAST(%s AS UUID) AND user_id = %s",
                        (normalized_id, user_id),
                    )
                    if not cur.fetchone():
                        return False
                    cur.execute("DELETE FROM rag_messages WHERE folder_id = CAST(%s AS UUID)", (normalized_id,))
                    cur.execute("DELETE FROM rag_folder_videos WHERE folder_id = CAST(%s AS UUID)", (normalized_id,))
                    cur.execute("DELETE FROM rag_folders WHERE folder_id = CAST(%s AS UUID)", (normalized_id,))
                conn.commit()
            return True

        with self._sqlite_conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM rag_folders WHERE folder_id = ? AND user_id = ?",
                (normalized_id, user_id),
            ).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM rag_messages WHERE folder_id = ?", (normalized_id,))
            conn.execute("DELETE FROM rag_folder_videos WHERE folder_id = ?", (normalized_id,))
            conn.execute("DELETE FROM rag_folders WHERE folder_id = ?", (normalized_id,))
            conn.commit()
        return True

    def add_videos_to_folder(self, folder_id: str, video_ids: List[str]) -> None:
        if not video_ids:
            return
        normalized_id = str(uuid.UUID(folder_id))
        unique_ids = list(dict.fromkeys(video_ids))
        now_iso = _utc_now_iso()

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    for vid in unique_ids:
                        cur.execute(
                            """
                            INSERT INTO rag_folder_videos (folder_id, video_id, added_at)
                            VALUES (CAST(%s AS UUID), %s, CURRENT_TIMESTAMP)
                            ON CONFLICT (folder_id, video_id) DO NOTHING
                            """,
                            (normalized_id, vid),
                        )
                conn.commit()
            return

        with self._sqlite_conn() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO rag_folder_videos (folder_id, video_id, added_at)
                VALUES (?, ?, ?)
                """,
                [(normalized_id, vid, now_iso) for vid in unique_ids],
            )
            conn.commit()

    def remove_video_from_folder(self, folder_id: str, video_id: str) -> None:
        normalized_id = str(uuid.UUID(folder_id))
        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM rag_folder_videos WHERE folder_id = CAST(%s AS UUID) AND video_id = %s",
                        (normalized_id, video_id),
                    )
                conn.commit()
            return

        with self._sqlite_conn() as conn:
            conn.execute(
                "DELETE FROM rag_folder_videos WHERE folder_id = ? AND video_id = ?",
                (normalized_id, video_id),
            )
            conn.commit()

    def append_rag_message(
        self,
        folder_id: str,
        role: str,
        content: str,
        citations: Optional[List[Dict[str, Any]]] = None,
        action_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized_id = str(uuid.UUID(folder_id))
        citations_list = citations or []
        citations_json = json.dumps(citations_list)
        now_iso = _utc_now_iso()

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO rag_messages (folder_id, role, content, citations_json, action_type, created_at)
                        VALUES (CAST(%s AS UUID), %s, %s, CAST(%s AS JSONB), %s, CURRENT_TIMESTAMP)
                        RETURNING id, created_at
                        """,
                        (normalized_id, role, content, citations_json, action_type),
                    )
                    inserted = cur.fetchone()
                conn.commit()
            created_at = inserted["created_at"]
            if isinstance(created_at, datetime):
                created_at = created_at.isoformat()
            return {
                "id": inserted["id"],
                "folder_id": normalized_id,
                "role": role,
                "content": content,
                "citations": citations_list,
                "action_type": action_type,
                "created_at": created_at,
            }

        with self._sqlite_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO rag_messages (folder_id, role, content, citations_json, action_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (normalized_id, role, content, citations_json, action_type, now_iso),
            )
            msg_id = cur.lastrowid
            conn.commit()
        return {
            "id": msg_id,
            "folder_id": normalized_id,
            "role": role,
            "content": content,
            "citations": citations_list,
            "action_type": action_type,
            "created_at": now_iso,
        }

    def get_rag_messages(self, folder_id: str) -> List[Dict[str, Any]]:
        try:
            normalized_id = str(uuid.UUID(folder_id))
        except (ValueError, TypeError):
            return []

        if self.backend == "postgres":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id, folder_id, role, content, citations_json, action_type, created_at
                        FROM rag_messages
                        WHERE folder_id = CAST(%s AS UUID)
                        ORDER BY id ASC
                        """,
                        (normalized_id,),
                    )
                    rows = cur.fetchall()
        else:
            with self._sqlite_conn() as conn:
                rows = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT id, folder_id, role, content, citations_json, action_type, created_at
                        FROM rag_messages
                        WHERE folder_id = ?
                        ORDER BY id ASC
                        """,
                        (normalized_id,),
                    ).fetchall()
                ]

        messages: List[Dict[str, Any]] = []
        for r in rows:
            citations = r.get("citations_json") or []
            if isinstance(citations, str):
                try:
                    citations = json.loads(citations)
                except json.JSONDecodeError:
                    citations = []
            created_at = r.get("created_at")
            if isinstance(created_at, datetime):
                created_at = created_at.isoformat()
            messages.append(
                {
                    "id": r["id"],
                    "folder_id": str(r["folder_id"]),
                    "role": r["role"],
                    "content": r["content"],
                    "citations": citations,
                    "action_type": r.get("action_type"),
                    "created_at": created_at,
                }
            )
        return messages
