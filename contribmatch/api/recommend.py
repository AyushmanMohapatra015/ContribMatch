from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from contribmatch.database import connect
from contribmatch.models.schemas import RecommendationResponse
from contribmatch.services.recommend import recommend
from contribmatch.sessions import session_id
from contribmatch.services.filters import IssueFilters, discovery_filters

router = APIRouter()


@router.get('/recommend/{profile_id}', response_model=RecommendationResponse)
def recommendations(request: Request, profile_id: int = Path(gt=0),
                    limit: int = Query(default=10, ge=1, le=50),
                    offset: int = Query(default=0, ge=0, le=49),
                    filters: IssueFilters = Depends(discovery_filters)):
    db = connect(request.app.state.settings.database_path)
    try:
        with request.app.state.search_lock:
            try:
                return recommend(db, request.app.state.encoder, profile_id, limit,
                                 owner_session_id=session_id(request), filters=filters, offset=offset)
            except LookupError:
                raise HTTPException(404, 'Profile not found') from None
            except ValueError:
                raise HTTPException(503, 'Profile/index embeddings incompatible; reindex and recreate profile') from None
    finally:
        db.close()
