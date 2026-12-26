CREATE TABLE provider_budget_ledger (
    id TEXT PRIMARY KEY,
    budget_day TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    reserved_micro_usd INTEGER NOT NULL CHECK(reserved_micro_usd > 0),
    charged_micro_usd INTEGER NOT NULL CHECK(charged_micro_usd >= 0 AND charged_micro_usd <= reserved_micro_usd),
    status TEXT NOT NULL CHECK(status IN ('reserved','reconciled','conservative')),
    input_tokens INTEGER,
    output_tokens INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_provider_budget_day ON provider_budget_ledger(budget_day);

CREATE TABLE repositories (
    id INTEGER PRIMARY KEY,
    github_id INTEGER UNIQUE NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    full_name TEXT NOT NULL,         -- "owner/name"
    description TEXT,
    language TEXT,                    -- primary language
    topics TEXT,                      -- JSON array of topic strings
    stars INTEGER DEFAULT 0,
    updated_at TEXT,                  -- ISO 8601
    indexed_at TEXT NOT NULL          -- when we last fetched issues
);

CREATE TABLE issues (
    id INTEGER PRIMARY KEY,
    github_id INTEGER UNIQUE NOT NULL,
    repo_id INTEGER NOT NULL REFERENCES repositories(id),
    number INTEGER NOT NULL,
    title TEXT NOT NULL,
    body TEXT,                        -- markdown body, may be NULL
    state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','closed')),  -- 'open' or 'closed'
    labels TEXT,                      -- JSON array of label strings
    assignees TEXT,                   -- JSON array of assignee logins
    comments_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,         -- ISO 8601
    updated_at TEXT NOT NULL,
    closed_at TEXT,
    html_url TEXT NOT NULL,
    is_pull_request BOOLEAN DEFAULT FALSE,
    indexed_at TEXT NOT NULL,
    UNIQUE(repo_id, number)
);

CREATE TABLE issue_embeddings (
    issue_id INTEGER PRIMARY KEY REFERENCES issues(id),
    -- sqlite-vec virtual table handles the actual vector storage
    -- This table tracks embedding metadata
    model_name TEXT NOT NULL DEFAULT 'all-MiniLM-L6-v2',
    embedded_text TEXT NOT NULL,      -- the text that was embedded (for debugging)
    created_at TEXT NOT NULL
);

-- sqlite-vec virtual table (linked by rowid = issue_id)
CREATE VIRTUAL TABLE issue_vectors USING vec0(
    embedding float[384] distance_metric=cosine
);

-- FTS5 for keyword search (content synced via triggers)
CREATE VIEW searchable_issues AS SELECT id,title,body,labels FROM issues WHERE state='open' AND is_pull_request=0;

CREATE VIRTUAL TABLE issues_fts USING fts5(
    title,
    body,
    labels,
    content=searchable_issues,
    content_rowid=id
);

-- Triggers to keep FTS5 in sync
CREATE TRIGGER issues_ai AFTER INSERT ON issues
WHEN new.state='open' AND new.is_pull_request=0 BEGIN
  INSERT INTO issues_fts(rowid,title,body,labels) VALUES(new.id,new.title,new.body,new.labels);
END;
CREATE TRIGGER issues_ad AFTER DELETE ON issues BEGIN
  INSERT INTO issues_fts(issues_fts,rowid,title,body,labels)
    SELECT 'delete',old.id,old.title,old.body,old.labels WHERE old.state='open' AND old.is_pull_request=0;
  DELETE FROM issue_vectors WHERE rowid=old.id;
  DELETE FROM issue_embeddings WHERE issue_id=old.id;
END;
CREATE TRIGGER issues_au AFTER UPDATE ON issues BEGIN
  INSERT INTO issues_fts(issues_fts,rowid,title,body,labels)
    SELECT 'delete',old.id,old.title,old.body,old.labels WHERE old.state='open' AND old.is_pull_request=0;
  INSERT INTO issues_fts(rowid,title,body,labels)
    SELECT new.id,new.title,new.body,new.labels WHERE new.state='open' AND new.is_pull_request=0;
END;
CREATE TRIGGER issues_vector_invalidate AFTER UPDATE ON issues
WHEN new.title IS NOT old.title OR new.body IS NOT old.body OR new.labels IS NOT old.labels
  OR new.repo_id IS NOT old.repo_id OR new.state IS NOT old.state
  OR new.is_pull_request IS NOT old.is_pull_request BEGIN
  DELETE FROM issue_vectors WHERE rowid=old.id;
  DELETE FROM issue_embeddings WHERE issue_id=old.id;
END;

-- Developer profiles
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    absolute_expires_at REAL NOT NULL
);
CREATE INDEX idx_sessions_expiry ON sessions(expires_at);

CREATE TABLE developer_profiles (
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
CREATE UNIQUE INDEX idx_legacy_profile_username ON developer_profiles(github_username) WHERE owner_session_id IS NULL;
CREATE INDEX idx_profile_owner ON developer_profiles(owner_session_id);

CREATE TABLE profile_embeddings (
    profile_id INTEGER PRIMARY KEY REFERENCES developer_profiles(id),
    model_name TEXT NOT NULL DEFAULT 'all-MiniLM-L6-v2',
    embedded_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE profile_vectors USING vec0(
    embedding float[384] distance_metric=cosine
);

-- Recommendations (for evaluation and history)
CREATE TABLE recommendations (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES developer_profiles(id),
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    score REAL NOT NULL,
    rank INTEGER NOT NULL,
    explanation TEXT,
    created_at TEXT NOT NULL
);

-- Evaluation labels (human judgments)
CREATE TABLE eval_labels (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES developer_profiles(id),
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    relevance INTEGER NOT NULL CHECK(relevance BETWEEN 0 AND 3),       -- 0=irrelevant, 1=somewhat, 2=relevant, 3=highly relevant
    labeler TEXT NOT NULL,            -- who labeled it
    notes TEXT,
    created_at TEXT NOT NULL,
    is_held_out BOOLEAN DEFAULT FALSE,
    UNIQUE(profile_id, issue_id)
);

-- Indexes
CREATE INDEX idx_issues_repo ON issues(repo_id);
CREATE INDEX idx_issues_state ON issues(state);
CREATE INDEX idx_issues_updated ON issues(updated_at);
CREATE INDEX idx_issues_github_id ON issues(github_id);
CREATE INDEX idx_recommendations_profile ON recommendations(profile_id);
CREATE INDEX idx_eval_labels_profile ON eval_labels(profile_id);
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

-- Repository context is included in embedding input; invalidate dependent vectors.
CREATE TRIGGER repositories_vector_invalidate AFTER UPDATE ON repositories
WHEN new.language IS NOT old.language OR new.topics IS NOT old.topics
 OR new.description IS NOT old.description OR new.full_name IS NOT old.full_name BEGIN
 DELETE FROM issue_vectors WHERE rowid IN (SELECT id FROM issues WHERE repo_id=old.id);
 DELETE FROM issue_embeddings WHERE issue_id IN (SELECT id FROM issues WHERE repo_id=old.id);
END;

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

CREATE TABLE contributions (
    id TEXT PRIMARY KEY,
    owner_session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    url TEXT NOT NULL COLLATE NOCASE,
    status TEXT NOT NULL CHECK(status IN ('saved', 'in_progress', 'submitted')),
    updated_at TEXT NOT NULL,
    next_step TEXT NOT NULL DEFAULT '' CHECK(length(next_step)<=1000),
    submission_url TEXT CHECK(submission_url IS NULL OR length(submission_url)<=2048),
    UNIQUE (owner_session_id, url)
);
