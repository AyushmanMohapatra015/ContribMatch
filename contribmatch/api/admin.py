from fastapi import APIRouter, Request

from contribmatch.database import connect
from contribmatch.models.schemas import HealthResponse

router = APIRouter()


@router.get('/health', response_model=HealthResponse)
def health(request: Request):
    db = connect(request.app.state.settings.database_path)
    try:
        count = db.execute("SELECT count(*) FROM issues WHERE state='open' AND is_pull_request=0").fetchone()[0]
        indexed = db.execute('SELECT count(*) FROM issue_embeddings').fetchone()[0]
        latest = db.execute('SELECT max(indexed_at) FROM repositories').fetchone()[0]
    finally:
        db.close()
    return HealthResponse(issues_count=count, indexed_issues_count=indexed,
                          index_updated_at=latest,
                          embedding_model=request.app.state.encoder.model_name,
                          embedding_model_loaded=getattr(request.app.state.encoder, '_model', None) is not None)
