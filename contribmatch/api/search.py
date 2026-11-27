import json
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from contribmatch.database import connect
from contribmatch.models.schemas import SearchResponse, SearchResult
from contribmatch.services.search import SearchService

router = APIRouter()


@router.get('/search', response_model=SearchResponse)
def search(request: Request, q: str = Query(min_length=1, max_length=2000),
           limit: int = Query(default=10, ge=1, le=100),
           mode: Literal['hybrid', 'semantic', 'keyword'] = 'hybrid',
           state: Literal['open'] = 'open'):
    if not q.strip():
        raise HTTPException(422, 'Query must contain non-whitespace characters')
    start = time.perf_counter()
    db = connect(request.app.state.settings.database_path)
    try:
        # One model per process; serialize inference to avoid concurrent model loads.
        with request.app.state.search_lock:
            try:
                rows = SearchService(db, request.app.state.encoder).search(
                    q, limit=limit, candidate_k=max(50, limit), mode=mode)
            except (OSError, RuntimeError, ValueError):
                raise HTTPException(503, 'Search model unavailable or index incompatible; verify model cache and reindex') from None
        latest = db.execute('SELECT max(indexed_at) FROM repositories').fetchone()[0]
        results = [SearchResult(issue_id=row['id'], repo=row['repository'], number=row['number'],
                               title=row['title'], snippet=(row['body'] or '')[:300],
                               labels=json.loads(row['labels'] or '[]'), match_score=row['rrf_score'],
                               match_method={'hybrid': 'hybrid_rrf', 'semantic': 'semantic_rrf',
                                             'keyword': 'keyword_rrf'}[row['retrieval_mode']],
                               html_url=row['html_url'], updated_at=row['updated_at'],
                               indexed_at=row['indexed_at']) for row in rows]
        return SearchResponse(query=q, results=results, total_results=len(results),
                              search_time_ms=round((time.perf_counter()-start)*1000, 3),
                              index_updated_at=latest)
    finally:
        db.close()
