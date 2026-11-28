CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    absolute_expires_at REAL NOT NULL
);
CREATE INDEX idx_sessions_expiry ON sessions(expires_at);

DROP TRIGGER profiles_ad;
DROP TRIGGER profiles_au;
CREATE TABLE profiles_new (
    id INTEGER PRIMARY KEY,
    github_username TEXT COLLATE NOCASE, -- NULL if manual entry
    owner_session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
    display_name TEXT,
    languages TEXT,                    -- JSON: {"Python": 0.8, "TypeScript": 0.3, ...}
    topics TEXT,                       -- JSON array of interest topics
    experience_level TEXT,             -- 'beginner', 'intermediate', 'advanced'
    manual_skills TEXT,                -- free-text skills if no GitHub profile
    profile_summary TEXT,              -- generated summary for embedding
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_session_id, github_username)
);
INSERT INTO profiles_new(id,github_username,display_name,languages,topics,experience_level,manual_skills,profile_summary,created_at,updated_at) SELECT id,github_username,display_name,languages,topics,experience_level,manual_skills,profile_summary,created_at,updated_at FROM developer_profiles;
DROP TABLE developer_profiles;
ALTER TABLE profiles_new RENAME TO developer_profiles;
CREATE UNIQUE INDEX idx_legacy_profile_username ON developer_profiles(github_username) WHERE owner_session_id IS NULL;
CREATE INDEX idx_profile_owner ON developer_profiles(owner_session_id);

CREATE TRIGGER profiles_ad BEFORE DELETE ON developer_profiles BEGIN
 DELETE FROM recommendations WHERE profile_id=old.id;
 DELETE FROM eval_labels WHERE profile_id=old.id;
 DELETE FROM profile_vectors WHERE rowid=old.id;
 DELETE FROM profile_embeddings WHERE profile_id=old.id;
END;
CREATE TRIGGER profiles_au AFTER UPDATE ON developer_profiles
WHEN new.languages IS NOT old.languages OR new.topics IS NOT old.topics
 OR new.experience_level IS NOT old.experience_level OR new.manual_skills IS NOT old.manual_skills
 OR new.profile_summary IS NOT old.profile_summary BEGIN
 DELETE FROM profile_vectors WHERE rowid=old.id;
 DELETE FROM profile_embeddings WHERE profile_id=old.id;
END;

