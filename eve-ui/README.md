# Eve UI

React + Vite frontend for Eve, the PCOS research companion.

## Architecture

```
Browser (this app)  →  /api/*  →  server.py (FastAPI, :8000)  →  Ollama (:11434) + ChromaDB
```

The UI never talks to Ollama or ChromaDB directly — `server.py` wraps your
existing Eve Python modules (`classify_subtype.py`, `symptom_tracker.py`,
`weekly_insights.py`, `subtype_drift.py`, `metadata_filtering.py`,
`query_pcos_rag_free.py`) and exposes them as HTTP endpoints.

## Setup

1. Copy `server.py` into your main `Eve/` folder, next to the other `.py` files.
2. Install backend deps (if not already installed):
   ```bash
   pip install fastapi uvicorn
   ```
3. Install frontend deps:
   ```bash
   cd eve-ui
   npm install
   ```

## Run (3 terminals)

```bash
# Terminal 1 — local LLM
ollama serve

# Terminal 2 — backend API (from your Eve/ folder)
python server.py

# Terminal 3 — frontend dev server (from eve-ui/)
npm run dev
```

Open http://localhost:5173

## Build for production

```bash
npm run build
```

Outputs static files to `dist/`. Serve them with any static host — see the
"hosting" section in the project's chat history for free options
(Vercel, Netlify, Cloudflare Pages). Note: `server.py` still needs to run
somewhere reachable by the deployed frontend — it can't run on free static
hosts, since it needs a persistent process and local Ollama/ChromaDB access.
