CREATE TABLE contributions (
    id TEXT PRIMARY KEY,
    owner_session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    url TEXT NOT NULL COLLATE NOCASE,
    status TEXT NOT NULL CHECK(status IN ('saved', 'in_progress', 'submitted')),
    updated_at TEXT NOT NULL,
    UNIQUE (owner_session_id, url)
);
