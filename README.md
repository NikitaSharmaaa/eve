# Eve — PCOS Research Companion

A privacy-first, AI-powered health companion for people with PCOS (Polycystic Ovary Syndrome). Eve runs entirely on your own machine — no data ever leaves your device.

---

## What it does

Eve combines a RAG (Retrieval-Augmented Generation) pipeline over 128 peer-reviewed PubMed papers with a personal symptom tracker, giving users cited, research-backed answers personalised to their PCOS subtype.

**Core features:**

- **Subtype classification** — 15-question intake questionnaire classifies users into one of four evidence-based PCOS subtypes (Hyperandrogenic, Metabolic, Reproductive, Mixed), based on the Nature Medicine 2024 subtype taxonomy
- **RAG chat** — questions answered by a local LLM (Ollama + llama3.2), grounded in retrieved research chunks with PMID citations
- **Symptom tracker** — daily logging of energy, mood, pain, sleep, cycle data, symptoms, and lifestyle habits
- **Weekly insights** — pattern detection across cycle phases, habit correlations, and symptom trends
- **Subtype drift detection** — compares logged symptoms against assigned subtype and nudges re-classification if patterns shift
- **Multi-user auth** — Google OAuth login, per-user data in PostgreSQL, JWT sessions

---

## Architecture

```
Browser (React + Vite)
   │  Google OAuth login → JWT token
   ▼
FastAPI backend (Python)
   │
   ├── PostgreSQL          ← per-user profiles, symptom logs, chat history
   ├── ChromaDB            ← shared PCOS research embeddings (128 papers, 884 chunks)
   └── Ollama (llama3.2)  ← local LLM, runs on-device
```

**Knowledge base:** 128 PubMed papers fetched via the NCBI E-utilities API, chunked at 400 characters with 80-character overlap, embedded with `all-MiniLM-L6-v2`, and stored in ChromaDB. Papers are tagged with two-axis metadata (`subtype_tag` × `intervention_tag`) enabling filtered retrieval per user.

---

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 18, Vite, react-router-dom, Recharts |
| Backend | FastAPI, SQLAlchemy, Pydantic |
| Database | PostgreSQL 17 |
| Vector store | ChromaDB 1.5 |
| Embeddings | sentence-transformers (`all-MiniLM-L6-v2`) |
| LLM | Ollama (`llama3.2`) — runs locally |
| Auth | Google OAuth 2.0, JWT (python-jose) |

---

## Local setup

### Prerequisites

- Python 3.11+
- Node.js 18+
- PostgreSQL 17
- [Ollama](https://ollama.com/download) with `llama3.2` pulled

### 1. Clone and install

```bash
git clone https://github.com/YOUR_USERNAME/eve.git
cd eve

# Python dependencies
pip install -r requirements.txt

# Frontend dependencies
cd eve-ui && npm install && cd ..
```

### 2. Set up the database

Create a PostgreSQL database called `eve`, then run the schema:

```sql
-- Run this in pgAdmin or psql connected to the 'eve' database
-- (schema creates users, profiles, symptom_entries, chat_messages tables)
-- See: database_schema.sql
```

### 3. Configure environment

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

```env
DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/eve
GOOGLE_CLIENT_ID=your_google_client_id
GOOGLE_CLIENT_SECRET=your_google_client_secret
SECRET_KEY=a_long_random_string
FRONTEND_URL=http://localhost:5173
```

To get Google credentials:
1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Create a project → APIs & Services → Credentials → OAuth 2.0 Client ID
3. Add `http://localhost:8000/auth/callback` as an authorised redirect URI
4. Add `http://localhost:8000` as an authorised JavaScript origin

### 4. Build the knowledge base

```bash
# Fetch 128 PCOS papers from PubMed
python fetch_pcos_papers.py

# Embed and store in ChromaDB
python embed_pcos_papers.py
```

### 5. Run

**Terminal 1 — Ollama:**
```bash
ollama serve
```

**Terminal 2 — Backend:**
```bash
uvicorn server:app --reload --port 8000
```

**Terminal 3 — Frontend:**
```bash
cd eve-ui
npm run dev
```

Open [http://localhost:5173](http://localhost:5173) and log in with Google.

---

## Project structure

```
eve/
├── server.py                  # FastAPI app — all API routes
├── database.py                # PostgreSQL connection (SQLAlchemy)
├── models.py                  # ORM models: User, Profile, SymptomEntry, ChatMessage
├── auth.py                    # Google OAuth flow + JWT session management
├── classify_subtype.py        # 15-question intake questionnaire + subtype classifier
├── symptom_tracker.py         # Daily logging logic + DailyEntry dataclass
├── weekly_insights.py         # Pattern detection over symptom history
├── subtype_drift.py           # Detects symptom drift vs assigned subtype
├── metadata_filtering.py      # ChromaDB retrieval with subtype/year filters
├── fetch_pcos_papers.py       # PubMed fetcher (128 papers, 20 targeted queries)
├── embed_pcos_papers.py       # Chunker + embedder → ChromaDB
├── evaluate_rag.py            # RAG quality evaluation harness
├── query_pcos_rag_free.py     # Ollama chat + RAG prompt builder
├── .env.example               # Environment variable template
├── database_schema.sql        # PostgreSQL schema
└── eve-ui/                    # React frontend
    └── src/
        ├── App.jsx            # Root component + auth state
        ├── lib/api.js         # All backend API calls
        └── pages/
            ├── ChatPage.jsx
            ├── LogPage.jsx
            ├── InsightsPage.jsx
            ├── SettingsPage.jsx
            ├── OnboardingPage.jsx
            └── AuthSuccessPage.jsx
```

---

## How the RAG pipeline works

1. **Fetch** — `fetch_pcos_papers.py` queries PubMed with 20 targeted searches across 4 subtypes × 5 intervention types, fetching abstracts via the NCBI E-utilities API
2. **Chunk** — abstracts are split into 400-character chunks with 80-character overlap
3. **Embed** — each chunk is embedded with `all-MiniLM-L6-v2` (384-dim vectors)
4. **Store** — chunks stored in ChromaDB with metadata: `subtype_tag`, `intervention_tag`, `year`, `pmid`, `journal`
5. **Retrieve** — at query time, the user's subtype filter is applied before similarity search, so results are always relevant to their presentation
6. **Generate** — retrieved chunks are formatted into a prompt sent to the local Ollama LLM, which synthesises a cited, conversational answer

---

## Privacy

- All data (symptom logs, chat history, profile) is stored in your local PostgreSQL instance
- The LLM runs locally via Ollama — no queries leave your machine
- Google OAuth is used only for identity (name, email, profile picture) — no Google data is stored beyond what's needed to identify your account
- The research knowledge base is shared across users (it's just published PubMed abstracts) — no personal data is in ChromaDB

---

## Acknowledgements

Research papers sourced from [PubMed](https://pubmed.ncbi.nlm.nih.gov/) via the NCBI E-utilities API. PCOS subtype classification informed by the Nature Medicine 2024 data-driven subtype taxonomy.
