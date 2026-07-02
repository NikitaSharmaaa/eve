-- database_schema.sql
-- ---------------------
-- Run this in pgAdmin Query Tool or psql after creating the 'eve' database.
-- Creates all tables needed for the Eve multi-user backend.

-- Users table: one row per Google account
CREATE TABLE IF NOT EXISTS users (
    id          SERIAL PRIMARY KEY,
    google_id   TEXT UNIQUE NOT NULL,
    email       TEXT UNIQUE NOT NULL,
    name        TEXT,
    picture_url TEXT,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- PCOS subtype profile: one row per user
CREATE TABLE IF NOT EXISTS profiles (
    id               SERIAL PRIMARY KEY,
    user_id          INTEGER UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    subtype          TEXT NOT NULL DEFAULT 'general',
    scores           JSONB NOT NULL DEFAULT '{}',
    raw_answers      JSONB NOT NULL DEFAULT '{}',
    min_year         INTEGER DEFAULT 2018,
    last_drift_check TEXT DEFAULT '',
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    updated_at       TIMESTAMPTZ DEFAULT NOW()
);

-- Daily symptom log: many rows per user
CREATE TABLE IF NOT EXISTS symptom_entries (
    id            SERIAL PRIMARY KEY,
    user_id       INTEGER REFERENCES users(id) ON DELETE CASCADE,
    date          DATE NOT NULL,
    cycle_day     INTEGER DEFAULT 0,
    period        BOOLEAN DEFAULT FALSE,
    period_flow   TEXT DEFAULT '',
    energy        INTEGER DEFAULT 0,
    mood          INTEGER DEFAULT 0,
    stress        INTEGER DEFAULT 0,
    pain          INTEGER DEFAULT 0,
    sleep_quality INTEGER DEFAULT 0,
    sleep_hours   FLOAT DEFAULT 0.0,
    symptoms      JSONB DEFAULT '[]',
    exercise      TEXT DEFAULT '',
    diet_notes    TEXT DEFAULT '',
    water_litres  FLOAT DEFAULT 0.0,
    supplements   TEXT DEFAULT '',
    medications   TEXT DEFAULT '',
    notes         TEXT DEFAULT '',
    logged_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(user_id, date)
);

-- Chat history: many rows per user
CREATE TABLE IF NOT EXISTS chat_messages (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER REFERENCES users(id) ON DELETE CASCADE,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Indexes for fast per-user lookups
CREATE INDEX IF NOT EXISTS idx_symptom_entries_user_date
    ON symptom_entries(user_id, date DESC);

CREATE INDEX IF NOT EXISTS idx_chat_messages_user
    ON chat_messages(user_id, created_at DESC);
