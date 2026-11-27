"""BM25, cosine KNN, and reciprocal rank fusion over the issue index."""
import re

import sqlite_vec

from contribmatch.services.embeddings import normalize


def literal_query(text):
    # Treat public search input as literal terms, never as FTS query syntax.
    return ' OR '.join('"' + token.replace('"', '""') + '"'
                       for token in text.split() if re.search(r'\w', token))


class SearchService:
    def __init__(self, db, encoder):
        self.db, self.encoder = db, encoder

    def search(self, query, *, limit=10, candidate_k=50, mode='hybrid'):
        if mode not in ('hybrid', 'semantic', 'keyword'):
            raise ValueError('mode must be hybrid, semantic, or keyword')
        if not 1 <= limit <= candidate_k <= 1000:
            raise ValueError('Require 1 <= limit <= candidate_k <= 1000')
        if len(query) > 2000:
            raise ValueError('Query must be at most 2000 characters')
        if not query.strip():
            return []
        if mode != 'keyword' and not self.db.execute('SELECT rowid FROM issue_vectors LIMIT 1').fetchone():
            if mode == 'semantic':
                return []
            # Empty vector index must not force a model download/load to use FTS.
            mode = 'keyword'
        fts_query = literal_query(query)
        # Fail explicitly rather than silently compare different embedding spaces.
        if mode != 'keyword':
            mixed = self.db.execute('SELECT 1 FROM issue_embeddings WHERE model_name != ? LIMIT 1',
                                    (self.encoder.model_name,)).fetchone()
            if mixed:
                raise ValueError('Index model differs from query model; reindex first')
            vector = sqlite_vec.serialize_float32(normalize(self.encoder.encode([query])[0]))
        else:
            vector = sqlite_vec.serialize_float32([1.0] + [0.0] * 383)
        sql = '''WITH raw_vec AS MATERIALIZED (
          SELECT rowid AS issue_id,distance FROM issue_vectors
          WHERE embedding MATCH :vector AND k=:vk
        ), v AS (
          SELECT issue_id,distance,ROW_NUMBER() OVER(ORDER BY distance,issue_id) AS n FROM raw_vec
        ), raw_fts AS MATERIALIZED (
          SELECT rowid AS issue_id,rank AS score FROM issues_fts
          WHERE issues_fts MATCH :query ORDER BY rank,rowid LIMIT :fk
        ), f AS (
          SELECT issue_id,ROW_NUMBER() OVER(ORDER BY score,issue_id) AS n FROM raw_fts
        ), fused AS (
          SELECT COALESCE(v.issue_id,f.issue_id) AS id,v.distance,
            COALESCE(1.0/(60+v.n),0)+COALESCE(1.0/(60+f.n),0) AS rrf_score
          FROM v FULL OUTER JOIN f ON v.issue_id=f.issue_id
        ) SELECT i.id,i.title,i.html_url,i.labels,i.number,i.body,i.updated_at,i.indexed_at,r.full_name AS repository,r.language,
          fused.rrf_score,fused.distance AS vector_distance
          FROM fused JOIN issues i ON i.id=fused.id JOIN repositories r ON r.id=i.repo_id
          WHERE i.state='open' AND i.is_pull_request=0
          ORDER BY fused.rrf_score DESC,i.id LIMIT :limit'''
        # k=0 is unsupported by vec0; suppress the disabled channel after materializing it.
        sql = sql.replace('FROM raw_vec\n', 'FROM raw_vec WHERE :use_vec\n')
        params = {'vector': vector, 'vk': candidate_k, 'fk': candidate_k if mode != 'semantic' else 0,
                  'query': fts_query or '""', 'limit': limit, 'use_vec': mode != 'keyword'}
        return [dict(row, retrieval_mode=mode) for row in self.db.execute(sql, params)]
