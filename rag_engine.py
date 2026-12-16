"""Quality-weighted, timestamp-aware RAG engine for NotebookLM-style folder chat."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx
import numpy as np

GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_FALLBACK_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
GEMINI_ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
GEMINI_STREAM_ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:streamGenerateContent"
OPENAI_ENDPOINT = "https://api.openai.com/v1/chat/completions"
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"

_ollama_cache: Dict[str, Any] = {"ts": 0.0, "model": None}

ACTION_PROMPTS = {
    "study_guide": (
        "Create a clear, structured Study Guide synthesizing the core concepts, mental models, "
        "and key technical takeaways across all the selected videos. Cite sources inline as [Source N]."
    ),
    "compare": (
        "Compare the selected videos side by side: explain how each video approaches the topic, "
        "where they agree or complement each other, differences in depth or practicality, and which "
        "video to watch for which goal. Cite sources inline as [Source N]."
    ),
    "checklist": (
        "Extract a concrete, step-by-step Action Checklist of commands, workflows, or practical "
        "rules from these transcripts so a learner can execute immediately. Cite sources inline as [Source N]."
    ),
}


def format_timestamp(seconds: int) -> str:
    sec = max(0, int(seconds or 0))
    hrs = sec // 3600
    mins = (sec % 3600) // 60
    rem = sec % 60
    return f"{hrs}:{mins:02d}:{rem:02d}" if hrs > 0 else f"{mins:02d}:{rem:02d}"


def build_timestamped_chunks(
    transcript: str,
    segments: Optional[List[Dict[str, Any]]] = None,
    chunk_size: int = 1000,
    overlap: int = 200,
    max_chunks: int = 150,
) -> List[Dict[str, Any]]:
    """Split a transcript into ~1000-char chunks while preserving accurate start_sec timestamps."""
    if segments:
        clean_segs = [
            {
                "start_sec": max(0, int(s.get("start_sec") or 0)),
                "text": " ".join(str(s.get("text") or "").split()),
            }
            for s in segments
            if str(s.get("text") or "").strip()
        ]
        if clean_segs:
            chunks: List[Dict[str, Any]] = []
            idx = 0
            n = len(clean_segs)
            while idx < n:
                start_sec = clean_segs[idx]["start_sec"]
                buf: List[str] = []
                char_len = 0
                end_idx = idx
                while end_idx < n:
                    seg_txt = clean_segs[end_idx]["text"]
                    added = len(seg_txt) + (1 if buf else 0)
                    if buf and char_len + added > chunk_size:
                        break
                    buf.append(seg_txt)
                    char_len += added
                    end_idx += 1

                chunk_text = " ".join(buf).strip()
                if chunk_text:
                    chunks.append({"start_sec": start_sec, "chunk_text": chunk_text})
                if end_idx >= n:
                    break

                # Step back from end_idx to keep ~overlap chars with the next chunk.
                back_chars = 0
                next_idx = end_idx
                while next_idx > idx + 1 and back_chars < overlap:
                    next_idx -= 1
                    back_chars += len(clean_segs[next_idx]["text"]) + 1
                idx = max(idx + 1, next_idx)

            if len(chunks) > max_chunks:
                indices = np.linspace(0, len(chunks) - 1, max_chunks, dtype=int)
                chunks = [chunks[i] for i in indices]
            return [
                {"chunk_index": i, "start_sec": c["start_sec"], "chunk_text": c["chunk_text"]}
                for i, c in enumerate(chunks)
            ]

    cleaned = " ".join((transcript or "").split())
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [{"chunk_index": 0, "start_sec": 0, "chunk_text": cleaned}]

    step = max(1, chunk_size - overlap)
    raw_chunks: List[str] = []
    start = 0
    text_len = len(cleaned)
    while start < text_len:
        end = min(text_len, start + chunk_size)
        if end < text_len:
            ws = cleaned.rfind(" ", start + chunk_size // 2, end)
            if ws > start:
                end = ws
        piece = cleaned[start:end].strip()
        if piece:
            raw_chunks.append(piece)
        if end >= text_len:
            break
        start = max(start + 1, end - overlap)

    if len(raw_chunks) > max_chunks:
        indices = np.linspace(0, len(raw_chunks) - 1, max_chunks, dtype=int)
        raw_chunks = [raw_chunks[i] for i in indices]

    return [
        {"chunk_index": i, "start_sec": 0, "chunk_text": text}
        for i, text in enumerate(raw_chunks)
    ]


def retrieve_diverse_quality_chunks(
    query: str,
    chunks: List[Dict[str, Any]],
    embedder: Any,
    top_k: int = 8,
    max_per_video: int = 3,
    is_preset_action: bool = False,
) -> List[Dict[str, Any]]:
    """Rank chunks using similarity + LightGBM chunk quality with cross-video diversity."""
    if not chunks:
        return []

    query_emb = embedder.encode(
        [query.strip()],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )[0]

    emb_matrix = np.array([c["embedding"] for c in chunks], dtype=np.float32)
    sims = emb_matrix @ query_emb
    qualities = np.array([float(c.get("density_score") or 5.0) for c in chunks], dtype=np.float32)
    qual_norm = np.clip((qualities - 1.0) / 9.0, 0.0, 1.0)

    if is_preset_action:
        combined = 0.55 * sims + 0.45 * qual_norm
    else:
        combined = 0.80 * sims + 0.20 * qual_norm

    order = np.argsort(-combined)
    unique_videos = len({c["video_id"] for c in chunks})
    per_video_cap = max_per_video if unique_videos >= 2 else top_k

    selected: List[Dict[str, Any]] = []
    per_video_counts: Dict[str, int] = {}
    selected_keys: Set[tuple] = set()

    # Pass 1: Enforce per-video diversity and avoid redundant adjacent overlapping chunks.
    for idx in order:
        c = chunks[int(idx)]
        vid = c["video_id"]
        c_idx = int(c["chunk_index"])
        if per_video_counts.get(vid, 0) >= per_video_cap:
            continue
        if (vid, c_idx - 1) in selected_keys or (vid, c_idx + 1) in selected_keys:
            continue

        enriched = dict(c)
        enriched["retrieval_score"] = round(float(combined[int(idx)]), 4)
        enriched["similarity"] = round(float(sims[int(idx)]), 4)
        selected.append(enriched)
        per_video_counts[vid] = per_video_counts.get(vid, 0) + 1
        selected_keys.add((vid, c_idx))
        if len(selected) >= top_k:
            break

    # Pass 2: Backfill if diversity/adjacency filters left fewer than top_k chunks.
    if len(selected) < min(top_k, len(chunks)):
        for idx in order:
            c = chunks[int(idx)]
            key = (c["video_id"], int(c["chunk_index"]))
            if key in selected_keys:
                continue
            enriched = dict(c)
            enriched["retrieval_score"] = round(float(combined[int(idx)]), 4)
            enriched["similarity"] = round(float(sims[int(idx)]), 4)
            selected.append(enriched)
            selected_keys.add(key)
            if len(selected) >= top_k:
                break

    # Guarantee at least one chunk from each video for Study Guide / Compare actions.
    if is_preset_action and unique_videos > 1:
        represented = {c["video_id"] for c in selected}
        missing = {c["video_id"] for c in chunks} - represented
        for vid in missing:
            for idx in order:
                c = chunks[int(idx)]
                if c["video_id"] == vid:
                    enriched = dict(c)
                    enriched["retrieval_score"] = round(float(combined[int(idx)]), 4)
                    enriched["similarity"] = round(float(sims[int(idx)]), 4)
                    selected.append(enriched)
                    break

    return selected


def select_direct_transcript_slices(
    chunks: List[Dict[str, Any]],
    video_ids: List[str],
    max_chars: int = 28000,
    query: str = "",
) -> List[Dict[str, Any]]:
    """Assemble ordered transcript context per video without running vector embeddings."""
    if not chunks:
        return []

    by_video: Dict[str, List[Dict[str, Any]]] = {}
    for c in chunks:
        by_video.setdefault(c["video_id"], []).append(c)

    ordered_vids = [vid for vid in video_ids if vid in by_video]
    if not ordered_vids:
        ordered_vids = list(by_video.keys())

    per_video_budget = max(800, max_chars // max(1, len(ordered_vids)))
    query_terms = {t for t in re.findall(r"[a-z0-9]{3,}", (query or "").lower())}
    slices: List[Dict[str, Any]] = []

    for vid in ordered_vids:
        v_chunks = by_video[vid]
        total_len = sum(len(c["chunk_text"]) for c in v_chunks)
        if total_len <= per_video_budget:
            slices.append(
                {
                    "video_id": vid,
                    "chunk_index": int(v_chunks[0]["chunk_index"]),
                    "start_sec": int(v_chunks[0].get("start_sec") or 0),
                    "chunk_text": " ".join(c["chunk_text"] for c in v_chunks),
                }
            )
        elif query_terms and max_chars <= 4000:
            # Fast lexical ranking for tight local-LLM budgets (zero embedding overhead)
            scored = sorted(
                v_chunks,
                key=lambda c: sum(1 for t in query_terms if t in c["chunk_text"].lower()),
                reverse=True,
            )
            char_acc = 0
            for c in scored:
                txt = c["chunk_text"]
                if char_acc + len(txt) > per_video_budget and char_acc > 0:
                    break
                slices.append(c)
                char_acc += len(txt)
        else:
            char_acc = 0
            step = max(1, total_len // per_video_budget)
            sampled = v_chunks[::step]
            for c in sampled:
                txt = c["chunk_text"]
                if char_acc + len(txt) > per_video_budget and char_acc > 0:
                    break
                slices.append(c)
                char_acc += len(txt)

    return slices


def _build_citations(
    selected_chunks: List[Dict[str, Any]],
    videos_by_id: Dict[str, Dict[str, Any]],
    answer_text: str,
) -> List[Dict[str, Any]]:
    cited_nums = {int(m) for m in re.findall(r"\[Source\s+(\d+)\]", answer_text)}
    citations: List[Dict[str, Any]] = []

    for i, chunk in enumerate(selected_chunks, start=1):
        if cited_nums and i not in cited_nums:
            continue
        vid = chunk["video_id"]
        vmeta = videos_by_id.get(vid, {})
        start_sec = int(chunk.get("start_sec") or 0)
        ts_label = format_timestamp(start_sec)
        url = f"https://www.youtube.com/watch?v={vid}&t={start_sec}s" if start_sec > 0 else f"https://www.youtube.com/watch?v={vid}"
        citations.append(
            {
                "source_num": i,
                "video_id": vid,
                "title": vmeta.get("title") or f"Video {vid}",
                "chunk_index": int(chunk["chunk_index"]),
                "start_sec": start_sec,
                "timestamp_label": ts_label,
                "youtube_url": url,
                "snippet": chunk["chunk_text"][:180].strip() + "...",
            }
        )

    return citations


async def _detect_ollama_model() -> Optional[str]:
    now = time.monotonic()
    override = os.environ.get("OLLAMA_MODEL", "").strip()
    if now - _ollama_cache["ts"] < 30.0:
        return override or _ollama_cache["model"]

    base_url = os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    detected: Optional[str] = None
    try:
        async with httpx.AsyncClient(timeout=0.6) as client:
            resp = await client.get(f"{base_url}/api/tags")
            resp.raise_for_status()
            models = [m.get("name") for m in (resp.json().get("models") or []) if m.get("name")]
        if models:
            detected = override if (override and override in models) else (override or models[0])
    except Exception:
        detected = None

    _ollama_cache["ts"] = now
    _ollama_cache["model"] = detected
    return detected


async def get_rag_backend_status() -> Dict[str, Any]:
    provider = os.environ.get("RAG_PROVIDER", "auto").strip().lower()
    if provider in ("auto", "ollama"):
        ollama_model = await _detect_ollama_model()
        if ollama_model:
            return {"provider": "ollama", "model": ollama_model, "local": True}
    if provider in ("auto", "gemini") and os.environ.get("GEMINI_API_KEY", "").strip():
        return {"provider": "gemini", "model": GEMINI_MODEL, "local": False}
    return {"provider": "excerpt-only", "model": None, "local": True}


async def _call_ollama_chat(model: str, system_prompt: str, full_prompt: str) -> str:
    base_url = os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    compact_prompt = full_prompt[:2600]
    payload = {
        "model": model,
        "stream": False,
        "keep_alive": "15m",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": compact_prompt},
        ],
        "options": {"temperature": 0.2, "num_ctx": 1024, "num_predict": 200},
    }
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(f"{base_url}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()
    text = ((data.get("message") or {}).get("content") or "").strip()
    if not text:
        raise ValueError("Empty response from Ollama.")
    return text


async def _call_gemini_chat(api_key: str, system_prompt: str, full_prompt: str) -> str:
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": full_prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1200},
    }
    last_exc: Optional[Exception] = None
    async with httpx.AsyncClient(timeout=45.0) as client:
        for model_name in GEMINI_FALLBACK_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
            try:
                resp = await client.post(url, json=payload)
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
                data = resp.json()
                candidates = data.get("candidates") or []
                parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
                text = "\n".join(p.get("text", "") for p in parts).strip()
                if text:
                    return text
            except Exception as exc:
                last_exc = exc
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
                    continue
                raise
    raise last_exc or ValueError("No Gemini model succeeded (404).")


async def _stream_gemini_chat(api_key: str, system_prompt: str, full_prompt: str):
    """Yield text deltas from Gemini's SSE streamGenerateContent endpoint (with 404 model fallback)."""
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": full_prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1200},
    }
    last_exc: Optional[Exception] = None
    async with httpx.AsyncClient(timeout=60.0) as client:
        for model_name in GEMINI_FALLBACK_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:streamGenerateContent?alt=sse&key={api_key}"
            emitted_any = False
            try:
                async with client.stream("POST", url, json=payload) as resp:
                    if resp.status_code == 404:
                        continue
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw or raw == "[DONE]":
                            continue
                        try:
                            data = json.loads(raw)
                        except ValueError:
                            continue
                        candidates = data.get("candidates") or []
                        parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
                        for p in parts:
                            tok = p.get("text") or ""
                            if tok:
                                emitted_any = True
                                yield tok
                    if emitted_any:
                        return
            except Exception as exc:
                last_exc = exc
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
                    continue
                raise
    if last_exc:
        raise last_exc


async def _call_openai_compat_chat(
    endpoint: str, model: str, api_key: str, system_prompt: str, full_prompt: str
) -> str:
    payload = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 1200,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": full_prompt},
        ],
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(endpoint, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
    choices = data.get("choices") or []
    text = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
    if not text:
        raise ValueError(f"Empty response from {model}.")
    return text


async def _stream_openai_compat_chat(
    endpoint: str, model: str, api_key: str, system_prompt: str, full_prompt: str
):
    """Yield text deltas from OpenAI-compatible SSE endpoints (OpenAI / Groq)."""
    payload = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 1200,
        "stream": True,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": full_prompt},
        ],
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    async with httpx.AsyncClient(timeout=60.0) as client:
        async with client.stream("POST", endpoint, json=payload, headers=headers) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw or raw == "[DONE]":
                    continue
                try:
                    data = json.loads(raw)
                except ValueError:
                    continue
                choices = data.get("choices") or []
                delta = (choices[0].get("delta") or {}).get("content") if choices else None
                if delta:
                    yield delta


def _build_rag_prompts(
    user_query: str,
    action: Optional[str],
    folder_name: str,
    videos_by_id: Dict[str, Dict[str, Any]],
    selected_chunks: List[Dict[str, Any]],
    history: List[Dict[str, Any]],
) -> Tuple[str, str]:
    """Build system and user prompts for grounded folder Q&A."""
    context_blocks: List[str] = []
    for i, chunk in enumerate(selected_chunks, start=1):
        vid = chunk["video_id"]
        title = videos_by_id.get(vid, {}).get("title") or f"Video {vid}"
        ts_label = format_timestamp(int(chunk.get("start_sec") or 0))
        context_blocks.append(f"[Source {i} | {title} | {ts_label}]\n{chunk['chunk_text']}")
    context_text = "\n\n---\n\n".join(context_blocks)

    history_lines: List[str] = []
    for msg in history[-6:]:
        role_label = "User" if msg["role"] == "user" else "Assistant"
        history_lines.append(f"{role_label}: {msg['content'][:400]}")
    history_block = "\n".join(history_lines)

    effective_task = ACTION_PROMPTS.get(action, user_query)
    system_prompt = (
        f"You are a grounded research assistant inside the '{folder_name}' video notebook "
        "(similar to NotebookLM). Answer ONLY using the provided transcript excerpts.\n"
        "Rules:\n"
        "1. Every factual claim must be grounded in the excerpts below.\n"
        "2. Cite supporting excerpts inline as [Source 1], [Source 2], etc.\n"
        "3. If the excerpts do not cover part of the question, explicitly say so.\n"
        "4. Use clean Markdown headings and bullet points for readability."
    )

    prompt_parts = []
    if history_block and not action:
        prompt_parts.append(f"Recent Conversation:\n{history_block}")
    prompt_parts.append(f"Transcript Excerpts:\n{context_text}")
    prompt_parts.append(f"Task / Question:\n{effective_task}")
    return system_prompt, "\n\n".join(prompt_parts)


async def generate_grounded_answer(
    user_query: str,
    action: Optional[str],
    folder_name: str,
    videos_by_id: Dict[str, Dict[str, Any]],
    selected_chunks: List[Dict[str, Any]],
    history: List[Dict[str, Any]],
    preferred_provider: Optional[str] = None,
    preferred_api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a grounded NotebookLM-style answer using BYOK/cloud APIs or local Ollama."""
    if not selected_chunks:
        return {
            "answer": "No indexed transcript chunks were found for the videos in this folder.",
            "citations": [],
            "model_used": None,
        }

    system_prompt, full_prompt = _build_rag_prompts(
        user_query, action, folder_name, videos_by_id, selected_chunks, history
    )

    provider = (preferred_provider or os.environ.get("RAG_PROVIDER", "auto")).strip().lower()
    user_key = (preferred_api_key or "").strip()
    gemini_key = user_key if (provider == "gemini" and user_key) else (user_key or os.environ.get("GEMINI_API_KEY", "").strip())
    openai_key = user_key or os.environ.get("OPENAI_API_KEY", "").strip()
    groq_key = user_key or os.environ.get("GROQ_API_KEY", "").strip()

    errors: List[str] = []
    answer_text = ""
    model_used = "excerpt-fallback"

    if provider == "openai" and openai_key:
        try:
            answer_text = await _call_openai_compat_chat(OPENAI_ENDPOINT, OPENAI_MODEL, openai_key, system_prompt, full_prompt)
            model_used = OPENAI_MODEL
        except Exception as exc:
            errors.append(f"OpenAI: {exc}")
    elif provider == "groq" and groq_key:
        try:
            answer_text = await _call_openai_compat_chat(GROQ_ENDPOINT, GROQ_MODEL, groq_key, system_prompt, full_prompt)
            model_used = GROQ_MODEL
        except Exception as exc:
            errors.append(f"Groq: {exc}")

    # In auto mode, prefer fast Gemini if a key is available before falling back to local Ollama.
    if not answer_text and provider in ("auto", "gemini") and gemini_key:
        try:
            answer_text = await _call_gemini_chat(gemini_key, system_prompt, full_prompt)
            model_used = GEMINI_MODEL
        except Exception as exc:
            errors.append(f"Gemini: {exc}")

    if not answer_text and provider in ("auto", "ollama"):
        ollama_model = await _detect_ollama_model()
        if ollama_model:
            try:
                answer_text = await _call_ollama_chat(ollama_model, system_prompt, full_prompt)
                model_used = f"ollama:{ollama_model}"
            except Exception as exc:
                errors.append(f"Ollama ({ollama_model}): {exc}")

    if not answer_text:
        reason = "; ".join(errors) if errors else "No API key or local Ollama model available"
        fallback_lines = [f"Could not generate LLM synthesis ({reason}). Top retrieved excerpts:\n"]
        for i, chunk in enumerate(selected_chunks[:4], start=1):
            vid = chunk["video_id"]
            title = videos_by_id.get(vid, {}).get("title") or f"Video {vid}"
            ts_label = format_timestamp(int(chunk.get("start_sec") or 0))
            fallback_lines.append(
                f"- **[Source {i}] {title} ({ts_label})**: {chunk['chunk_text'][:260]}..."
            )
        answer_text = "\n".join(fallback_lines)

    return {
        "answer": answer_text,
        "citations": _build_citations(selected_chunks, videos_by_id, answer_text),
        "model_used": model_used,
    }


async def stream_grounded_answer(
    user_query: str,
    action: Optional[str],
    folder_name: str,
    videos_by_id: Dict[str, Dict[str, Any]],
    selected_chunks: List[Dict[str, Any]],
    history: List[Dict[str, Any]],
    preferred_provider: Optional[str] = None,
    preferred_api_key: Optional[str] = None,
):
    """Async generator yielding ('token', text) and final ('done', {answer, citations, model_used})."""
    if not selected_chunks:
        yield (
            "done",
            {
                "answer": "No indexed transcript chunks were found for the videos in this folder.",
                "citations": [],
                "model_used": None,
            },
        )
        return

    system_prompt, full_prompt = _build_rag_prompts(
        user_query, action, folder_name, videos_by_id, selected_chunks, history
    )

    provider = (preferred_provider or os.environ.get("RAG_PROVIDER", "auto")).strip().lower()
    user_key = (preferred_api_key or "").strip()
    gemini_key = user_key if (provider == "gemini" and user_key) else (user_key or os.environ.get("GEMINI_API_KEY", "").strip())
    openai_key = user_key or os.environ.get("OPENAI_API_KEY", "").strip()
    groq_key = user_key or os.environ.get("GROQ_API_KEY", "").strip()

    errors: List[str] = []
    collected: List[str] = []
    model_used = "excerpt-fallback"

    if provider == "openai" and openai_key:
        try:
            async for tok in _stream_openai_compat_chat(OPENAI_ENDPOINT, OPENAI_MODEL, openai_key, system_prompt, full_prompt):
                collected.append(tok)
                yield ("token", tok)
            if collected:
                model_used = OPENAI_MODEL
        except Exception as exc:
            errors.append(f"OpenAI: {exc}")
    elif provider == "groq" and groq_key:
        try:
            async for tok in _stream_openai_compat_chat(GROQ_ENDPOINT, GROQ_MODEL, groq_key, system_prompt, full_prompt):
                collected.append(tok)
                yield ("token", tok)
            if collected:
                model_used = GROQ_MODEL
        except Exception as exc:
            errors.append(f"Groq: {exc}")

    # In auto mode, stream Gemini first when a key is available for low-latency first tokens.
    if not collected and provider in ("auto", "gemini") and gemini_key:
        try:
            async for tok in _stream_gemini_chat(gemini_key, system_prompt, full_prompt):
                collected.append(tok)
                yield ("token", tok)
            if collected:
                model_used = GEMINI_MODEL
        except Exception as exc:
            errors.append(f"Gemini: {exc}")

    if not collected and provider in ("auto", "ollama"):
        ollama_model = await _detect_ollama_model()
        if ollama_model:
            base_url = os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL).rstrip("/")
            compact_prompt = full_prompt[:2600]
            payload = {
                "model": ollama_model,
                "stream": True,
                "keep_alive": "15m",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": compact_prompt},
                ],
                "options": {"temperature": 0.2, "num_ctx": 1024, "num_predict": 200},
            }
            try:
                async with httpx.AsyncClient(timeout=120.0) as client:
                    async with client.stream("POST", f"{base_url}/api/chat", json=payload) as resp:
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            if not line:
                                continue
                            chunk_obj = json.loads(line)
                            tok = ((chunk_obj.get("message") or {}).get("content") or "")
                            if tok:
                                collected.append(tok)
                                yield ("token", tok)
                            if chunk_obj.get("done"):
                                break
                if collected:
                    model_used = f"ollama:{ollama_model}"
            except Exception as exc:
                errors.append(f"Ollama ({ollama_model}): {exc}")

    answer_text = "".join(collected).strip()
    if not answer_text:
        reason = "; ".join(errors) if errors else "No local Ollama model or GEMINI_API_KEY available"
        fallback_lines = [f"Could not generate LLM synthesis ({reason}). Top retrieved excerpts:\n"]
        for i, chunk in enumerate(selected_chunks[:4], start=1):
            vid = chunk["video_id"]
            title = videos_by_id.get(vid, {}).get("title") or f"Video {vid}"
            ts_label = format_timestamp(int(chunk.get("start_sec") or 0))
            fallback_lines.append(
                f"- **[Source {i}] {title} ({ts_label})**: {chunk['chunk_text'][:260]}..."
            )
        answer_text = "\n".join(fallback_lines)
        yield ("token", answer_text)

    yield (
        "done",
        {
            "answer": answer_text,
            "citations": _build_citations(selected_chunks, videos_by_id, answer_text),
            "model_used": model_used,
        },
    )
