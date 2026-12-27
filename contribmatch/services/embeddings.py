"""Local CPU embeddings and transactional issue indexing."""
import math
import sqlite3
from datetime import datetime, timezone

import sqlite_vec

MODEL = 'sentence-transformers/all-MiniLM-L6-v2'
DIMENSIONS = 384


def normalize(vector):
    values = [float(value) for value in vector]
    if len(values) != DIMENSIONS or not all(math.isfinite(value) for value in values):
        raise ValueError('Expected 384 finite embedding values')
    norm = math.sqrt(sum(value * value for value in values))
    if norm == 0:
        raise ValueError('Embedding must be nonzero')
    return [value / norm for value in values]


class EmbeddingService:
    model_name = MODEL

    def __init__(self):
        self._model = None

    def _resolve_model_class(self):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            raise RuntimeError('Install ContribMatch[embeddings] first') from None
        return SentenceTransformer

    def _construct_model(self, model_class):
        return model_class(MODEL, device='cpu', local_files_only=True)

    def _load_model(self):
        model_class = self._resolve_model_class()
        return self._construct_model(model_class)

    def encode(self, texts):
        if self._model is None:
            self._model = self._load_model()
        return [normalize(row) for row in self._model.encode(
            texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False)]


def issue_text(row):
    # Put title and repository skills before the body: MiniLM truncates long text.
    return '\n'.join(str(row[key] or '') for key in
                     ('title', 'full_name', 'language', 'topics', 'labels', 'body'))


SOURCE = '''SELECT i.*, r.full_name,r.language,r.topics FROM issues i
 JOIN repositories r ON r.id=i.repo_id WHERE i.state='open' AND i.is_pull_request=0'''


def index_issues(db: sqlite3.Connection, encoder, batch_size=32):
    if batch_size < 1 or db.in_transaction:
        raise ValueError('Use a positive batch size and no active transaction')
    rows = db.execute(SOURCE + ' ORDER BY i.id').fetchall()
    counts = {'indexed': 0, 'unchanged': 0, 'changed_during_encoding': 0}
    pending = []
    for row in rows:
        text = issue_text(row)
        old = db.execute('''SELECT e.model_name,e.embedded_text FROM issue_embeddings e
          JOIN issue_vectors v ON v.rowid=e.issue_id WHERE e.issue_id=?''', (row['id'],)).fetchone()
        if old and old['model_name'] == encoder.model_name and old['embedded_text'] == text:
            counts['unchanged'] += 1
        else:
            pending.append((row['id'], text))
    for start in range(0, len(pending), batch_size):
        batch = pending[start:start + batch_size]
        # Model loading and inference occur without a database write lock.
        vectors = encoder.encode([text for _, text in batch])
        if len(vectors) != len(batch):
            raise ValueError('Encoder returned the wrong number of vectors')
        vectors = [normalize(vector) for vector in vectors]
        try:
            db.execute('BEGIN IMMEDIATE')
            for (issue_id, text), vector in zip(batch, vectors):
                current = db.execute(SOURCE + ' AND i.id=?', (issue_id,)).fetchone()
                if current is None or issue_text(current) != text:
                    counts['changed_during_encoding'] += 1
                    continue
                db.execute('DELETE FROM issue_vectors WHERE rowid=?', (issue_id,))
                db.execute('INSERT INTO issue_vectors(rowid,embedding) VALUES(?,?)',
                           (issue_id, sqlite_vec.serialize_float32(vector)))
                db.execute('''INSERT INTO issue_embeddings(issue_id,model_name,embedded_text,created_at)
                  VALUES(?,?,?,?) ON CONFLICT(issue_id) DO UPDATE SET
                  model_name=excluded.model_name,embedded_text=excluded.embedded_text,created_at=excluded.created_at''',
                  (issue_id, encoder.model_name, text, datetime.now(timezone.utc).isoformat()))
                counts['indexed'] += 1
            db.commit()
        except Exception:
            db.rollback()
            raise
    return counts
