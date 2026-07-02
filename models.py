"""
models.py
---------
SQLAlchemy models (Python classes that map to PostgreSQL tables).

Tables:
    User           → users table
    Profile        → profiles table (one per user)
    SymptomEntry   → symptom_entries table (many per user)
    ChatMessage    → chat_messages table (many per user)
"""

from datetime import datetime, date
from sqlalchemy import (
    Column, Integer, Text, Boolean, Float,
    DateTime, Date, ForeignKey, UniqueConstraint
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from database import Base


class User(Base):
    __tablename__ = "users"

    id          = Column(Integer, primary_key=True, index=True)
    google_id   = Column(Text, unique=True, nullable=False)
    email       = Column(Text, unique=True, nullable=False)
    name        = Column(Text)
    picture_url = Column(Text)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships — lets us do user.profile, user.symptom_entries, etc.
    profile         = relationship("Profile",       back_populates="user", uselist=False)
    symptom_entries = relationship("SymptomEntry",  back_populates="user")
    chat_messages   = relationship("ChatMessage",   back_populates="user")

    def __repr__(self):
        return f"<User id={self.id} email={self.email}>"


class Profile(Base):
    __tablename__ = "profiles"

    id               = Column(Integer, primary_key=True, index=True)
    user_id          = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    subtype          = Column(Text, nullable=False, default="general")
    scores           = Column(JSONB, nullable=False, default=dict)
    raw_answers      = Column(JSONB, nullable=False, default=dict)
    min_year         = Column(Integer, default=2018)
    last_drift_check = Column(Text, default="")
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    updated_at       = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="profile")

    def to_dict(self):
        return {
            "subtype":          self.subtype,
            "scores":           self.scores,
            "raw_answers":      self.raw_answers,
            "min_year":         self.min_year,
            "last_drift_check": self.last_drift_check,
            "name":             self.user.name if self.user else "",
            "created_at":       self.created_at.isoformat() if self.created_at else "",
            "updated_at":       self.updated_at.isoformat() if self.updated_at else "",
        }

    def __repr__(self):
        return f"<Profile user_id={self.user_id} subtype={self.subtype}>"


class SymptomEntry(Base):
    __tablename__ = "symptom_entries"

    id            = Column(Integer, primary_key=True, index=True)
    user_id       = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    date          = Column(Date, nullable=False)
    cycle_day     = Column(Integer, default=0)
    period        = Column(Boolean, default=False)
    period_flow   = Column(Text, default="")
    energy        = Column(Integer, default=0)
    mood          = Column(Integer, default=0)
    stress        = Column(Integer, default=0)
    pain          = Column(Integer, default=0)
    sleep_quality = Column(Integer, default=0)
    sleep_hours   = Column(Float, default=0.0)
    symptoms      = Column(JSONB, default=list)   # stored as JSON array e.g. ["acne", "bloating"]
    exercise      = Column(Text, default="")
    diet_notes    = Column(Text, default="")
    water_litres  = Column(Float, default=0.0)
    supplements   = Column(Text, default="")
    medications   = Column(Text, default="")
    notes         = Column(Text, default="")
    logged_at     = Column(DateTime(timezone=True), server_default=func.now())

    # One entry per user per day
    __table_args__ = (UniqueConstraint("user_id", "date", name="uq_user_date"),)

    user = relationship("User", back_populates="symptom_entries")

    def to_dict(self):
        return {
            "date":          self.date.isoformat() if self.date else "",
            "cycle_day":     self.cycle_day,
            "period":        self.period,
            "period_flow":   self.period_flow,
            "energy":        self.energy,
            "mood":          self.mood,
            "stress":        self.stress,
            "pain":          self.pain,
            "sleep_quality": self.sleep_quality,
            "sleep_hours":   self.sleep_hours,
            "symptoms":      self.symptoms or [],
            "exercise":      self.exercise,
            "diet_notes":    self.diet_notes,
            "water_litres":  self.water_litres,
            "supplements":   self.supplements,
            "medications":   self.medications,
            "notes":         self.notes,
            "logged_at":     self.logged_at.isoformat() if self.logged_at else "",
        }

    def is_complete(self):
        return self.energy > 0 and self.mood > 0 and self.stress > 0

    def __repr__(self):
        return f"<SymptomEntry user_id={self.user_id} date={self.date}>"


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id         = Column(Integer, primary_key=True, index=True)
    user_id    = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role       = Column(Text, nullable=False)   # 'user' or 'assistant'
    content    = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="chat_messages")

    def to_dict(self):
        return {
            "role":       self.role,
            "content":    self.content,
            "created_at": self.created_at.isoformat() if self.created_at else "",
        }

    def __repr__(self):
        return f"<ChatMessage user_id={self.user_id} role={self.role}>"