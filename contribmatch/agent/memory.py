"""Session-owned rolling chat history and cross-worker turn leases."""
import json
import time
from uuid import uuid4

from contribmatch.database import connect

TTL = 7 * 86400
MAX_MESSAGES = 6
MESSAGE_BYTES = 800


def bounded(text):
    return text.encode('utf-8')[:MESSAGE_BYTES].decode('utf-8', errors='ignore')


class ThreadBusy(Exception):
    pass


class MemoryStore:
    def __init__(self, path, *, clock=time.time):
        self.path, self.clock = path, clock

    def acquire(self, thread_id, owner, profile_id):
        now, token = self.clock(), str(uuid4())
        db = connect(self.path)
        try:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM agent_threads WHERE updated_at<=? AND lease_until<=?',
                       (now-TTL, now))
            if thread_id:
                row = db.execute('SELECT * FROM agent_threads WHERE id=? AND owner_session_id=?',
                                 (thread_id, owner)).fetchone()
                if row is None or row['profile_id'] != profile_id:
                    raise LookupError('Thread not found for selected profile')
                if row['lease_until'] > now:
                    raise ThreadBusy()
            else:
                thread_id = str(uuid4())
                db.execute('INSERT INTO agent_threads(id,owner_session_id,profile_id,updated_at) VALUES(?,?,?,?)',
                           (thread_id, owner, profile_id, now))
            db.execute('UPDATE agent_threads SET lease_until=?,lease_token=? WHERE id=?',
                       (now+120, token, thread_id))
            history = [dict(row) for row in db.execute(
                'SELECT role,content,citations FROM agent_turns WHERE thread_id=? ORDER BY id', (thread_id,))]
            db.commit()
            return thread_id, token, history
        finally:
            db.close()

    def finish(self, thread_id, token, user=None, assistant=None, citations=()):
        db = connect(self.path)
        try:
            with db:
                # A stale worker cannot overwrite a replacement lease or a reset session.
                row = db.execute('UPDATE agent_threads SET lease_until=0,lease_token=NULL,updated_at=? '
                                 'WHERE id=? AND lease_token=?',
                                 (self.clock(), thread_id, token))
                if row.rowcount and user is not None and assistant is not None:
                    db.executemany('INSERT INTO agent_turns(thread_id,role,content,citations,created_at) VALUES(?,?,?,?,?)',
                                   [(thread_id, role, bounded(content),
                                     json.dumps([url for url in citations if url in bounded(content)][:10]
                                                if role == 'assistant' else []), self.clock())
                                    for role, content in [('user', user), ('assistant', assistant)]])
                    db.execute('DELETE FROM agent_turns WHERE thread_id=? AND id NOT IN '
                               '(SELECT id FROM agent_turns WHERE thread_id=? ORDER BY id DESC LIMIT ?)',
                               (thread_id, thread_id, MAX_MESSAGES))
        finally:
            db.close()
