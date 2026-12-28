"""SQLite schema for the human-RSI knowledge bank."""
from __future__ import annotations

SCHEMA_SQL = r'''
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    settings_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    harness TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    external_session_id TEXT,
    project_scope TEXT,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ended_at TEXT,
    capture_mode TEXT NOT NULL DEFAULT 'evidence_only'
        CHECK (capture_mode IN ('none','metadata_only','evidence_only','full_opt_in')),
    source_hash TEXT,
    UNIQUE(harness, external_session_id)
);

CREATE TABLE IF NOT EXISTS concepts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id TEXT NOT NULL UNIQUE,
    canonical_term TEXT NOT NULL,
    domain TEXT NOT NULL,
    scope_statement TEXT,
    reference_uri TEXT,
    ontology_version TEXT NOT NULL DEFAULT '1',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','deprecated')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS concept_aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id TEXT NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    alias TEXT NOT NULL,
    alias_type TEXT NOT NULL DEFAULT 'alternate',
    UNIQUE(concept_id, alias)
);

CREATE TABLE IF NOT EXISTS concept_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_concept_id TEXT NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    to_concept_id TEXT NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    edge_type TEXT NOT NULL CHECK (edge_type IN ('prerequisite','part_of','related','contrast','supersedes')),
    weight REAL NOT NULL DEFAULT 1.0,
    source TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(from_concept_id, to_concept_id, edge_type),
    CHECK(from_concept_id <> to_concept_id)
);

CREATE TABLE IF NOT EXISTS atomic_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id TEXT NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    skill_type TEXT NOT NULL CHECK (skill_type IN ('recognize','explain','apply','compare','diagnose','transfer','teach')),
    rubric TEXT NOT NULL,
    reference_uri TEXT,
    version TEXT NOT NULL DEFAULT '1',
    UNIQUE(concept_id, skill_type, version)
);

CREATE TABLE IF NOT EXISTS user_concept_state (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    concept_id TEXT NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    level TEXT NOT NULL DEFAULT 'unseen'
        CHECK (level IN ('unseen','encountered','recognized','can_explain','can_apply','can_transfer','mastered')),
    confidence REAL NOT NULL DEFAULT 0.0 CHECK (confidence >= 0 AND confidence <= 1),
    desired_depth TEXT,
    last_verified_at TEXT,
    review_due_at TEXT,
    user_override INTEGER NOT NULL DEFAULT 0 CHECK (user_override IN (0,1)),
    current_misconception_count INTEGER NOT NULL DEFAULT 0 CHECK (current_misconception_count >= 0),
    state_version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, concept_id)
);

CREATE TABLE IF NOT EXISTS evidence_events (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    concept_id TEXT REFERENCES concepts(concept_id) ON DELETE SET NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('chat','news','quiz','manual','import')),
    event_type TEXT NOT NULL DEFAULT 'evidence',
    evidence_type TEXT,
    excerpt TEXT,
    source_ref TEXT,
    source_hash TEXT,
    evaluator_model TEXT,
    evaluator_version TEXT,
    score REAL CHECK (score IS NULL OR (score >= 0 AND score <= 1)),
    confidence REAL CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, source_hash)
);

CREATE TABLE IF NOT EXISTS state_proposals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    concept_id TEXT NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    old_level TEXT NOT NULL CHECK (old_level IN ('unseen','encountered','recognized','can_explain','can_apply','can_transfer','mastered')),
    proposed_level TEXT NOT NULL CHECK (proposed_level IN ('unseen','encountered','recognized','can_explain','can_apply','can_transfer','mastered')),
    old_confidence REAL NOT NULL DEFAULT 0.0 CHECK (old_confidence >= 0 AND old_confidence <= 1),
    proposed_confidence REAL NOT NULL DEFAULT 0.0 CHECK (proposed_confidence >= 0 AND proposed_confidence <= 1),
    reason TEXT NOT NULL,
    evidence_ids_json TEXT NOT NULL DEFAULT '[]',
    evaluator_model TEXT,
    evaluator_version TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','superseded')),
    requires_probe INTEGER NOT NULL DEFAULT 0 CHECK (requires_probe IN (0,1)),
    user_override INTEGER NOT NULL DEFAULT 0 CHECK (user_override IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at TEXT,
    review_note TEXT
);

CREATE TABLE IF NOT EXISTS misconceptions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    concept_id TEXT NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    statement TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','active','resolved')),
    first_observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TEXT,
    evidence_ids_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS review_queue (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    concept_id TEXT NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    question TEXT,
    priority INTEGER NOT NULL DEFAULT 0,
    due_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','open','completed','dismissed')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    actor_type TEXT NOT NULL,
    actor_id TEXT,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    before_json TEXT,
    after_json TEXT,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_concepts_term ON concepts(canonical_term);
CREATE INDEX IF NOT EXISTS idx_concept_edges_to ON concept_edges(to_concept_id, edge_type);
CREATE INDEX IF NOT EXISTS idx_state_user ON user_concept_state(user_id, concept_id);
CREATE INDEX IF NOT EXISTS idx_evidence_user_created ON evidence_events(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_evidence_concept ON evidence_events(user_id, concept_id, created_at);
CREATE INDEX IF NOT EXISTS idx_proposals_status ON state_proposals(user_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_review_queue ON review_queue(user_id, status, due_at);

CREATE VIRTUAL TABLE IF NOT EXISTS concept_fts USING fts5(
    concept_id UNINDEXED,
    canonical_term,
    scope_statement,
    aliases
);
'''
