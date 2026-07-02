"""
server.py
---------
FastAPI backend for Eve — now multi-user with PostgreSQL and Google OAuth.

Every route that returns personal data requires a valid JWT token.
The token identifies which user is making the request, so all
data reads/writes are automatically scoped to that user.

Run with:
    uvicorn server:app --reload --port 8000
"""

import os
import sys
import json
import traceback
from datetime import date, datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from dotenv import load_dotenv

load_dotenv()

# ── Import Eve modules ────────────────────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import classify_subtype as cs
import weekly_insights as wi
import subtype_drift as sd
from metadata_filtering import FilteredRetriever
from query_pcos_rag_free import (
    build_prompt, SYSTEM_PROMPT, ollama_chat_stream, check_ollama,
)

# ── Import new multi-user modules ─────────────────────────────────────────────
from database import get_db, engine
from models import Base, User, Profile, SymptomEntry, ChatMessage
from auth import router as auth_router, get_current_user

from sentence_transformers import SentenceTransformer
import chromadb

# ── Config ────────────────────────────────────────────────────────────────────

CHROMA_DIR      = "./pcos_chroma_db"
COLLECTION_NAME = "pcos_research"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
OLLAMA_MODEL    = "llama3.2"
FRONTEND_URL    = os.getenv("FRONTEND_URL", "http://localhost:5173")

# ── Create tables if they don't exist ────────────────────────────────────────
Base.metadata.create_all(bind=engine)

# ── App setup ─────────────────────────────────────────────────────────────────

app = FastAPI(title="Eve API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_URL, "http://localhost:5173", "http://localhost:5174"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

# Mount the auth router (/auth/login, /auth/callback, /auth/me, /auth/logout)
app.include_router(auth_router)

# ── Lazy-loaded globals ───────────────────────────────────────────────────────

_embed_model = None
_collection  = None
_retriever   = None


def get_retriever() -> FilteredRetriever:
    """Loads ChromaDB + embedding model once, reuses across requests."""
    global _embed_model, _collection, _retriever
    if _retriever is None:
        if not os.path.exists(CHROMA_DIR):
            raise HTTPException(
                status_code=503,
                detail=(
                    f"Knowledge base not found at {CHROMA_DIR}. "
                    "Run fetch_pcos_papers.py and embed_pcos_papers.py first."
                ),
            )
        _embed_model = SentenceTransformer(EMBEDDING_MODEL)
        client       = chromadb.PersistentClient(path=CHROMA_DIR)
        _collection  = client.get_collection(COLLECTION_NAME)
        _retriever   = FilteredRetriever(_collection, _embed_model, top_k=5)
    return _retriever


# ── Pydantic request models ───────────────────────────────────────────────────

class IntakeRequest(BaseModel):
    answers: dict
    name: str


class ChatRequest(BaseModel):
    message: str
    subtype_filter: Optional[str] = None


class SymptomEntryRequest(BaseModel):
    period: bool = False
    period_flow: str = ""
    cycle_day: int = 0
    energy: int = 0
    mood: int = 0
    stress: int = 0
    pain: int = 0
    sleep_quality: int = 0
    sleep_hours: float = 0.0
    symptoms: list[str] = []
    exercise: str = ""
    diet_notes: str = ""
    water_litres: float = 0.0
    supplements: str = ""
    medications: str = ""
    notes: str = ""


# ── Helper: shape profile for frontend ───────────────────────────────────────

def profile_to_response(profile: Profile, user: User) -> dict:
    info = cs.SUBTYPE_INFO[profile.subtype]
    return {
        "name":           user.name,
        "subtype":        profile.subtype,
        "subtype_name":   info["name"],
        "summary":        info["summary"],
        "common":         info.get("common", ""),
        "focus":          info.get("focus", ""),
        "scores":         profile.scores,
        "subtype_filter": (
            profile.subtype
            if profile.subtype not in ("unlikely_pcos", "general")
            else None
        ),
        "min_year": profile.min_year,
    }


# ── Routes: health ────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    ollama_up = check_ollama()
    kb_exists = os.path.exists(CHROMA_DIR)
    return {"ollama": ollama_up, "knowledge_base": kb_exists}


# ── Routes: profile ───────────────────────────────────────────────────────────

@app.get("/api/profile")
def get_profile(
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    profile = db.query(Profile).filter(Profile.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="No profile found")
    return profile_to_response(profile, current_user)


@app.get("/api/profile/questions")
def get_questions():
    """Returns intake questions without score maps (scoring stays server-side)."""
    return {
        "questions": [
            {
                "id":      q["id"],
                "text":    q["text"],
                "options": [opt_text for opt_text, _ in q["options"]],
            }
            for q in cs.QUESTIONS
        ]
    }


@app.post("/api/profile/intake")
def submit_intake(
    req:          IntakeRequest,
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    scores  = cs.score_answers(req.answers)
    subtype = cs.classify(scores)
    now     = datetime.now()

    # Update name on the user row
    current_user.name = req.name
    db.commit()

    # Upsert profile — create if first time, update if redoing intake
    profile = db.query(Profile).filter(Profile.user_id == current_user.id).first()

    if profile:
        profile.subtype     = subtype
        profile.scores      = scores
        profile.raw_answers = req.answers
        profile.updated_at  = now
    else:
        profile = Profile(
            user_id     = current_user.id,
            subtype     = subtype,
            scores      = scores,
            raw_answers = req.answers,
            min_year    = 2018,
        )
        db.add(profile)

    db.commit()
    db.refresh(profile)
    return profile_to_response(profile, current_user)


@app.delete("/api/profile")
def delete_profile(
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    profile = db.query(Profile).filter(Profile.user_id == current_user.id).first()
    if profile:
        db.delete(profile)
        db.commit()
    return {"deleted": True}


# ── Routes: chat / RAG ────────────────────────────────────────────────────────

@app.post("/api/chat/stream")
def chat_stream(
    req:          ChatRequest,
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    def event_generator():
        try:
            retriever = get_retriever()
            chunks    = retriever.retrieve(req.message, subtype=req.subtype_filter)

            # Send retrieved sources first so UI can show them immediately
            meta_payload = {
                "type": "meta",
                "chunks": [
                    {
                        "pmid":        c.pmid,
                        "title":       c.title,
                        "year":        c.year,
                        "subtype_tag": c.subtype_tag,
                        "source":      c.source,
                        "similarity":  c.similarity,
                    }
                    for c in chunks
                ],
            }
            yield f"data: {json.dumps(meta_payload)}\n\n"

            # Load last 6 messages from this user's chat history
            recent_messages = (
                db.query(ChatMessage)
                .filter(ChatMessage.user_id == current_user.id)
                .order_by(ChatMessage.created_at.desc())
                .limit(12)   # 6 pairs of user+assistant
                .all()
            )
            # Reverse so oldest first
            history = [
                {"role": m.role, "content": m.content}
                for m in reversed(recent_messages)
            ]

            user_msg = build_prompt(req.message, chunks)
            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                *history,
                {"role": "user", "content": user_msg},
            ]

            # Stream tokens
            full_response = ""
            for token in ollama_chat_stream(messages, model=OLLAMA_MODEL):
                yield f"data: {json.dumps({'type': 'token', 'text': token})}\n\n"
                full_response += token

            # Save this exchange to the database
            db.add(ChatMessage(
                user_id = current_user.id,
                role    = "user",
                content = user_msg,
            ))
            db.add(ChatMessage(
                user_id = current_user.id,
                role    = "assistant",
                content = full_response,
            ))
            db.commit()

            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        except Exception as e:
            traceback.print_exc()
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


# ── Routes: symptom tracker ───────────────────────────────────────────────────

@app.get("/api/symptoms/today")
def symptoms_today(
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    today = date.today()
    entry = (
        db.query(SymptomEntry)
        .filter(
            SymptomEntry.user_id == current_user.id,
            SymptomEntry.date    == today,
        )
        .first()
    )
    if not entry:
        raise HTTPException(status_code=404, detail="No entry for today yet")
    return entry.to_dict()


@app.post("/api/symptoms")
def save_symptoms(
    req:          SymptomEntryRequest,
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    today = date.today()

    # Upsert — update today's entry if it exists, create if not
    entry = (
        db.query(SymptomEntry)
        .filter(
            SymptomEntry.user_id == current_user.id,
            SymptomEntry.date    == today,
        )
        .first()
    )

    if entry:
        # Update existing entry
        for field, value in req.model_dump().items():
            setattr(entry, field, value)
        entry.logged_at = datetime.now()
    else:
        entry = SymptomEntry(
            user_id   = current_user.id,
            date      = today,
            logged_at = datetime.now(),
            **req.model_dump(),
        )
        db.add(entry)

    db.commit()
    db.refresh(entry)
    return entry.to_dict()


@app.get("/api/symptoms/recent")
def symptoms_recent(
    days:         int     = Query(14, ge=1, le=90),
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    from sqlalchemy import func
    entries = (
        db.query(SymptomEntry)
        .filter(SymptomEntry.user_id == current_user.id)
        .order_by(SymptomEntry.date.desc())
        .limit(days)
        .all()
    )
    return {"entries": [e.to_dict() for e in entries]}


@app.get("/api/symptoms/vocabulary")
def symptoms_vocabulary():
    from symptom_tracker import SYMPTOM_GROUPS
    return {"groups": SYMPTOM_GROUPS}


# ── Routes: weekly insights ───────────────────────────────────────────────────

@app.get("/api/insights")
def insights(
    days:         int     = Query(14, ge=1, le=90),
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    # Pull entries from Postgres for this user
    entries_raw = (
        db.query(SymptomEntry)
        .filter(SymptomEntry.user_id == current_user.id)
        .order_by(SymptomEntry.date.asc())
        .limit(days)
        .all()
    )

    # Convert to the DailyEntry objects weekly_insights.py expects
    from symptom_tracker import DailyEntry
    entries = [DailyEntry.from_dict(e.to_dict()) for e in entries_raw]

    report = wi.generate_report_from_entries(entries, days)

    series = [
        {
            "date":   e.date[5:] if isinstance(e.date, str) else e.date.isoformat()[5:],
            "energy": e.energy or None,
            "mood":   e.mood   or None,
            "pain":   e.pain   or None,
        }
        for e in entries
        if e.is_complete()
    ]

    return {
        "has_enough_data":    report.has_enough_data,
        "entries_analysed":   report.entries_analysed,
        "date_range":         report.date_range,
        "avg_energy":         report.avg_energy,
        "avg_mood":           report.avg_mood,
        "avg_pain":           report.avg_pain,
        "avg_stress":         report.avg_stress,
        "notes":              report.notes,
        "series":             series,
        "cycle_patterns": [
            {
                "phase":       p.phase,
                "day_count":   p.day_count,
                "avg_energy":  p.avg_energy,
                "avg_mood":    p.avg_mood,
                "avg_pain":    p.avg_pain,
                "top_symptoms": p.top_symptoms,
            }
            for p in report.cycle_patterns
        ],
        "habit_correlations": [
            {
                "habit":        h.habit,
                "days_with":    h.days_with,
                "days_without": h.days_without,
                "energy_delta": h.energy_delta(),
                "mood_delta":   h.mood_delta(),
                "pain_delta":   h.pain_delta(),
            }
            for h in report.habit_correlations
        ],
        "top_symptoms": report.top_symptoms,
    }


# ── Routes: subtype drift ─────────────────────────────────────────────────────

@app.get("/api/drift")
def drift(
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    profile = db.query(Profile).filter(Profile.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="No profile found")

    # Pull recent symptom entries for this user
    entries_raw = (
        db.query(SymptomEntry)
        .filter(SymptomEntry.user_id == current_user.id)
        .order_by(SymptomEntry.date.desc())
        .limit(14)
        .all()
    )

    from symptom_tracker import DailyEntry
    entries = [DailyEntry.from_dict(e.to_dict()) for e in entries_raw]

    # Build a lightweight profile object drift checker expects
    class _ProfileProxy:
        subtype = profile.subtype

    result = sd.check_drift_from_entries(_ProfileProxy(), entries, days=14)

    return {
        "checked":           result.checked,
        "should_nudge":      result.should_nudge,
        "assigned_subtype":  result.assigned_subtype,
        "suggested_subtype": result.suggested_subtype,
        "reason":            result.reason,
        "days_analysed":     result.days_analysed,
    }


# ── Routes: knowledge base stats ─────────────────────────────────────────────

@app.get("/api/stats")
def stats(current_user: User = Depends(get_current_user)):
    retriever = get_retriever()
    return retriever.get_collection_stats()


# ── Routes: chat history ──────────────────────────────────────────────────────

@app.get("/api/chat/history")
def chat_history(
    limit:        int     = Query(20, ge=1, le=100),
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    messages = (
        db.query(ChatMessage)
        .filter(ChatMessage.user_id == current_user.id)
        .order_by(ChatMessage.created_at.desc())
        .limit(limit)
        .all()
    )
    return {"messages": [m.to_dict() for m in reversed(messages)]}


@app.delete("/api/chat/history")
def clear_chat_history(
    current_user: User    = Depends(get_current_user),
    db:           Session = Depends(get_db),
):
    db.query(ChatMessage).filter(ChatMessage.user_id == current_user.id).delete()
    db.commit()
    return {"cleared": True}


# ── Entrypoint ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    print("\nStarting Eve API server on http://localhost:8000")
    print("Make sure 'ollama serve' is running in another terminal.\n")
    uvicorn.run(app, host="0.0.0.0", port=8000)