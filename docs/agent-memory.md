# Bounded conversation memory (V2-08)

`POST /api/v1/agent/chat` returns `memory_enabled=true` and a reusable UUID
`thread_id`. Start a new thread by omitting it. Continue by sending it with the
same signed session cookie and the same `profile_id` (including `null` for an
unselected profile). Foreign, unknown, expired and profile-mismatched threads
return the same 404 before reserving provider allowance or constructing a model.
The browser UI now carries thread continuity in page memory (V2-10); API clients
can send the returned thread ID directly. Reload/profile change/New conversation
starts fresh browser continuity; Reset my session deletes server records.

Schema v5 adds `agent_threads` and `agent_turns`. Startup migrates supported
older schemas without reindexing. Only complete successful exchanges are saved:
the user's message and the assistant's answer, never tool transcripts. Each
message keeps its first 800 UTF-8 bytes, and each thread retains the latest six
messages (three exchanges). Older exchanges are dropped together if the current
prompt needs more space under the existing provider input guard. This local byte
guard is not a tokenizer-accurate provider hard stop.

Stored citation provenance is limited to ten previously observed URLs actually
present in each retained assistant message. Follow-ups may cite these snapshots;
they do not establish fresh GitHub status. Current tool evidence remains subject
to the citation-origin check. Historical text has no system-message role, and
the system instructions warn about truncation and stale evidence.

Threads expire after seven days idle and are pruned lazily on chat acquisition.
Session expiry/reset and profile deletion cascade to their threads and turns.
Reset during a running call wins: a stale worker cannot recreate deleted history.
Failed/partial turns release the lease and add no messages. A failed first turn
may return an empty thread that can be retried within its TTL.

SQLite atomically leases a thread for 120 seconds, exceeding the normal 30-second
agent deadline. A second worker receives 429. A process crash leaves that lease
until expiry; a replacement lease invalidates the old worker's save token.
Existing process concurrency limits and persistent spending reservations still
apply to every follow-up. Thread requests do not bypass provider quotas.

Chat text is private application data stored as plaintext in local SQLite and
its backups. Retained history is sent to the selected external LLM on follow-up
requests. SQLite deletion does not promise secure erasure from WAL files or old
backups. Keep backups private; LangSmith content tracing remains off by default.
No paid provider calls were used for offline validation.
