CREATE TABLE agent_threads (
    id TEXT PRIMARY KEY,
    owner_session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    profile_id INTEGER REFERENCES developer_profiles(id) ON DELETE CASCADE,
    updated_at REAL NOT NULL,
    lease_until REAL NOT NULL DEFAULT 0,
    lease_token TEXT
);
CREATE INDEX idx_agent_threads_expiry ON agent_threads(updated_at);
CREATE TABLE agent_turns (
    id INTEGER PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES agent_threads(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('user','assistant')),
    content TEXT NOT NULL CHECK(length(content)<=800),
    citations TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL
);
CREATE INDEX idx_agent_turns_thread ON agent_turns(thread_id,id);
