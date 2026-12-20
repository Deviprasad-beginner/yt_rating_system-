<div align="center">

# Transcript Rating Engine
### Quality-First Video Search Engine & Semantic Intelligence Pipeline

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Vercel-000000.svg)](https://yt-rating-system.vercel.app)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688.svg)](https://fastapi.tiangolo.com/)
[![LightGBM](https://img.shields.io/badge/LightGBM-4.0%2B-brightgreen.svg)](https://lightgbm.readthedocs.io/)
[![ONNX Runtime](https://img.shields.io/badge/ONNX-fastembed%20MiniLM--L6--v2-orange.svg)](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
[![Neon](https://img.shields.io/badge/Neon-Postgres%20%7C%20Storage%20%7C%20Realtime-00E599.svg)](https://neon.tech/)
[![React](https://img.shields.io/badge/React-19-61DAFB.svg)](https://react.dev/)
[![Manifest V3](https://img.shields.io/badge/Chrome-Manifest%20V3-red.svg)](https://developer.chrome.com/docs/extensions/mv3/)

<p align="center">
  <b>Rethinking video discovery: Replacing clickbait-optimized engagement metrics with automated semantic evaluation of spoken transcripts.</b><br />
  <a href="https://yt-rating-system.vercel.app"><b>Try the Live App &rarr;</b></a>
</p>

</div>

---

## 📌 Executive Summary

Modern content discovery algorithms optimize strictly for **viewer retention, click-through rates (CTR), and algorithmic engagement**, which disproportionately rewards sensationalism, clickbait, and protracted conversational filler.

**Transcript Rating Engine** bypasses metadata heuristics entirely. By extracting and parsing raw spoken transcript streams, the platform projects long-form speech into a dense semantic space ($\mathbb{R}^{384}$) and scores content across four objective quality axes using a calibrated **Gradient-Boosted Decision Tree (LightGBM)** pipeline served via **FastAPI**.

```text
[User Search Query]
│
▼
[React Glassmorphic UI] ──(postMessage)──► [Manifest V3 Bridge]
│
(Decentralized Edge Extraction)
▼
[YouTube Internal API]
│
(Raw Subtitles)
▼
[Calibrated Metrics Display] ◄──(JSON)─── [FastAPI ML Microservice]
(1.0 - 10.0 Quality Cards)                 • all-MiniLM-L6-v2 Dense Vectors
                                           • Multi-Target LightGBM Regressors
                                           • Min-Max Dispersion Calibration
```

---

## 🌟 The 4-Pillar Quality Index

Every video transcript is tokenized, vectorized, and evaluated across four independent dimensions:

| Dimension | Target Metric | High Score Profile ($>7.5$) | Low Score Profile ($<4.0$) |
| :--- | :--- | :--- | :--- |
| **Authenticity** | `domain_authenticity_score` | First-principles vocabulary, domain-specific taxonomy, technical precision | Generic jargon, speculative buzzwords, conversational generalities |
| **Depth** | `conceptual_depth_score` | Hierarchical explanations, architectural mechanics, step-by-step causality | Surface-level summaries, cursory introductions, broad analogies |
| **Actionability** | `practical_actionability_score` | Concrete implementation, code examples, measurable execution steps | Abstract philosophy, non-reproducible advice, high-level commentary |
| **Density** | `content_density_score` | Information-rich transcripts with high signal-to-noise token ratios | Extended channel intros, sponsor pivots, algorithmic filler loops |

---

## 🧠 Machine Learning & Inference Pipeline

### 1. Dense Semantic Projection

* **Model:** `sentence-transformers/all-MiniLM-L6-v2`
* Transcripts are parsed into semantic chunks and projected into a continuous **384-dimensional vector space** ($\mathbb{R}^{384}$) with L2 normalization.
* Captures high-order conceptual nuances that TF-IDF and bag-of-words architectures miss.

### 2. Multi-Target Gradient Boosting

* Predictions are executed against four specialized **LightGBM Regressors**, trained on a curated corpus of dense semantic vectors.
* LightGBM delivers sub-15ms inference latency per chunk, outperforming full LLM prompts by over $20\times$ in cost and throughput.

### 3. Empirical Min-Max Calibration

Standard tree-based regression targets trained on human-annotated distributions suffer from **central tendency compression**, causing raw outputs to cluster around intermediate values (e.g., $2.5 - 5.5$).

To make metrics intuitive without skewing underlying ranking orders ($R^2$ variance explained), an empirical calibration layer stretches raw predictions onto a dynamic scale of $[1.0, 10.0]$:

$$\hat{y}_{\text{calibrated}} = \operatorname{clip}\left(1.0 + 9.0 \times \frac{\hat{y}_{\text{raw}} - \text{Bound}_{\min}}{\text{Bound}_{\max} - \text{Bound}_{\min}},\, 1.0,\, 10.0\right)$$

---

## ⚡ System Architecture

### 1. Edge-Assisted Client Ingestion (Chrome Extension)

Scraping video transcripts at scale using centralized servers routinely triggers **IP bans, CAPTCHAs, and 0-byte transcript responses** from anti-bot firewalls (WAF).

* **Decentralized Fetching:** The Manifest V3 extension runs natively inside the user's browser context, inheriting clean residential IPs and authenticated headers.
* **Internal API Spoofing:** Communicates directly with the `youtubei/v1/player` endpoint using an Android client signature to reliably pull `.json3` timed-text streams.
* **High Throughput:** Fetches and unpacks 15+ concurrent transcript payloads in under 2 seconds without centralized proxy costs.

### 2. Microservice Layer (FastAPI)

* Fully decoupled REST microservice with persistent model caching in memory.
* Asynchronous endpoints with Pydantic payload validation and CORS cross-origin configuration.

### 3. Client Frontend (React + Vite)

* Glassmorphic, dark-mode design optimized for high-density information display.
* Direct bridge communication via `window.postMessage` to trigger background extension extraction seamlessly.

---

## 📊 Live Benchmark Validation

Evaluated against production transcripts across distinct video genres:

```text
================================================================================
CALIBRATED INFERENCE BENCHMARK
================================================================================

1. Deep Technical Implementation (Andrej Karpathy - Causal Self-Attention)
   • Domain Authenticity:     7.99 / 10.0   [████████░░]
   • Conceptual Depth:        6.68 / 10.0   [███████░░░]
   • Practical Actionability: 5.19 / 10.0   [█████░░░░░]
   • Content Density:         6.35 / 10.0   [██████░░░░]

2. Non-Technical Instructional (Culinary Masterclass)
   • Domain Authenticity:     4.39 / 10.0   [████░░░░░░]
   • Conceptual Depth:        2.52 / 10.0   [███░░░░░░░]
   • Practical Actionability: 5.05 / 10.0   [█████░░░░░]
   • Content Density:         3.27 / 10.0   [███░░░░░░░]

3. Low-Signal Conversational (Vlog / Lifestyle Routine)
   • Domain Authenticity:     3.27 / 10.0   [███░░░░░░░]
   • Conceptual Depth:        3.71 / 10.0   [████░░░░░░]
   • Practical Actionability: 2.78 / 10.0   [███░░░░░░░]
   • Content Density:         3.51 / 10.0   [████░░░░░░]
```

---

## 🛠 Project Structure

```plaintext
yt_rating_system-/
├── models/                        # Serialized LightGBM .pkl models
├── extension_extractor/
│   ├── manifest.json              # Chrome MV3 manifest configuration
│   ├── content.js                 # Content script & DOM interaction
│   ├── background.js              # Background service worker & network proxy
│   ├── popup.html                 # Extension inspection popup
│   ├── popup.css                  # Extension popup styles
│   └── popup.js                   # Client communication handler
├── webapp/
│   ├── src/                       # React components & glassmorphic UI
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── processes_stepbystep/          # EDA, LLM judge & model training notebooks
├── main.py                        # FastAPI server & inference pipeline
├── requirements.txt               # Python dependency specifications
└── README.md
```

---

## 🚀 Installation & Local Deployment

### Prerequisites

* Python 3.10+
* Node.js 18+ and npm
* Google Chrome (or Chromium-based browser)

### 1. Launch the ML Scoring Engine

```bash
# Clone the repository
git clone https://github.com/Deviprasad-beginner/yt_rating_system-.git
cd yt_rating_system-

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: .\venv\Scripts\activate

# Install dependencies & run API
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

API docs will be live at `http://127.0.0.1:8000/docs`.

### 2. Load the Extension Bridge

1. Open Google Chrome and navigate to `chrome://extensions/`.
2. Toggle on **Developer mode** in the top-right corner.
3. Click **Load unpacked** and select the `extension_extractor/` directory.

### 3. Run the Web Application

```bash
cd webapp
npm install
npm run dev
```

Access the search interface at `http://localhost:5173`.

---

## ☁️ Cloud Deployment (Free Stack — No Credit Card)

### 1. Backend (`Dockerfile` + `render.yaml` → Render Free)
* Deploy the repo root on [Render](https://render.com) using the included [`render.yaml`](./render.yaml) blueprint (`env: docker`, `plan: free`, 512 MB RAM).
* Uses lightweight **ONNX Runtime (`fastembed`)** for `all-MiniLM-L6-v2` instead of PyTorch, verified at exact parity (`cosine similarity = 1.0`, `max_diff = 0.0000` across all 4 LightGBM models).
* Set environment variables in Render:
  * `DATABASE_URL` & `DATABASE_URL_UNPOOLED` — [Neon](https://neon.tech) Postgres (pooled for queries, direct for schema init).
  * `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` — Neon Object Storage (`uploads` bucket for Markdown notebook exports).
  * `NEON_REALTIME_URL`, `NEON_REALTIME_SECRET` — Neon Realtime config.
  * `GEMINI_API_KEY` (and/or `GROQ_API_KEY` / `OPENAI_API_KEY`) — enables fast streaming Notebook Q&A out of the box (users can also supply their own BYOK key in the UI).

### 2. Frontend (`webapp/` → Vercel)
* Deployed at **[https://yt-rating-system.vercel.app](https://yt-rating-system.vercel.app)** with **Root Directory** set to `webapp` and `VITE_API_URL` pointing to the Render backend.
* `extension_extractor/manifest.json` allows `https://yt-rating-system.vercel.app/*` and `https://*.vercel.app/*`.

---

## 🔮 Roadmap

- [x] Dense semantic embedding extraction (`all-MiniLM-L6-v2`) via lightweight ONNX Runtime (`fastembed`) with `max_diff = 0.0000` parity vs. PyTorch
- [x] Multi-target LightGBM regressors with empirical calibration
- [x] Edge-assisted YouTube transcript retrieval via Manifest V3 extension + ad/Shorts filtering
- [x] Matte soil React workspace with two-color percentage circle ratings & Mood Filters
- [x] Per-chunk **Density Heatmap Sparkbar**, **`XX% High-Signal`** badge, and clickable **`Peak @ MM:SS →`** jump
- [x] Neon Postgres, Object Storage (notebook exports), and Realtime status integration
- [x] NotebookLM-style RAG workspace with timestamped citations & BYOK SSE streaming (`Gemini`, `Groq`, `OpenAI`, `Ollama`)
- [ ] Sliding-window chunk aggregation for multi-hour video streams
- [ ] Cross-encoder re-ranking layer for hybrid semantic search
