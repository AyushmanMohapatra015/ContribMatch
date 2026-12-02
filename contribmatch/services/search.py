"""BM25, cosine KNN, and reciprocal rank fusion over the issue index."""
import re
from contextlib import nullcontext

import sqlite_vec

from contribmatch.services.embeddings import normalize
from contribmatch.services.filters import IssueFilters


def literal_query(text):
    # Treat public search input as literal terms, never as FTS query syntax.
    return ' OR '.join('"' + token.replace('"', '""') + '"'
                       for token in text.split() if re.search(r'\w', token))


class SearchService:
    def __init__(self, db, encoder, *, encoder_lock=None):
        self.db, self.encoder = db, encoder
        self.encoder_lock = encoder_lock if encoder_lock is not None else nullcontext()

    def search(self, query, *, limit=10, candidate_k=50, mode='hybrid', filters=None, now=None, offset=0):
        if mode not in ('hybrid', 'semantic', 'keyword'):
            raise ValueError('mode must be hybrid, semantic, or keyword')
        if not 1 <= limit <= candidate_k <= 1000:
            raise ValueError('Require 1 <= limit <= candidate_k <= 1000')
        if offset < 0 or offset+limit > candidate_k:
            raise ValueError('Page must fit the candidate window')
        filters = filters or IssueFilters()
        predicate, filter_params = filters.sql(now)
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
            # Serialize shared model loading and inference without blocking keyword SQL.
            with self.encoder_lock:
                embedding = self.encoder.encode([query])[0]
            vector = sqlite_vec.serialize_float32(normalize(embedding))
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
        ) SELECT i.id,i.title,i.html_url,i.labels,i.number,i.body,i.updated_at,i.indexed_at,i.assignees,r.full_name AS repository,r.language,
          fused.rrf_score,fused.distance AS vector_distance
          FROM fused JOIN issues i ON i.id=fused.id JOIN repositories r ON r.id=i.repo_id
          WHERE i.state='open' AND i.is_pull_request=0
          ORDER BY fused.rrf_score DESC,i.id LIMIT :limit OFFSET :offset'''
        if filters.active:
            # Exact cosine scan over eligible vectors ensures a rare filter match
            # is considered before top-k, even outside the global nearest 1000.
            sql = sql.replace('SELECT rowid AS issue_id,distance FROM issue_vectors\n'
                '          WHERE embedding MATCH :vector AND k=:vk',
                'SELECT iv.rowid AS issue_id,vec_distance_cosine(iv.embedding,:vector) AS distance '
                'FROM issue_vectors iv JOIN issues i ON i.id=iv.rowid '
                f'JOIN repositories r ON r.id=i.repo_id WHERE :use_vec AND {predicate} '
                'ORDER BY distance,iv.rowid LIMIT :vk')
            sql = sql.replace('SELECT rowid AS issue_id,rank AS score FROM issues_fts\n'
                '          WHERE issues_fts MATCH :query ORDER BY rank,rowid LIMIT :fk',
                'SELECT issues_fts.rowid AS issue_id,issues_fts.rank AS score FROM issues_fts '
                'JOIN issues i ON i.id=issues_fts.rowid JOIN repositories r ON r.id=i.repo_id '
                f'WHERE issues_fts MATCH :query AND {predicate} '
                'ORDER BY issues_fts.rank,issues_fts.rowid LIMIT :fk')
        # k=0 is unsupported by vec0; suppress the disabled channel after materializing it.
        sql = sql.replace('FROM raw_vec\n', 'FROM raw_vec WHERE :use_vec\n')
        params = {'vector': vector, 'vk': candidate_k, 'fk': candidate_k if mode != 'semantic' else 0,
                  'query': fts_query or '""', 'limit': limit, 'offset': offset,
                  'use_vec': mode != 'keyword', **filter_params}
        return [dict(row, retrieval_mode=mode) for row in self.db.execute(sql, params)]
