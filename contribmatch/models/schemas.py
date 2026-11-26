from typing import Literal

from pydantic import BaseModel, Field


class SearchResult(BaseModel):
    issue_id: int
    repo: str
    number: int
    title: str
    snippet: str
    labels: list[str]
    match_score: float = Field(description='RRF ranking score, not a probability')
    match_method: str
    html_url: str
    updated_at: str


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]
    total_results: int = Field(description='Returned results, not total matching corpus size')
    search_time_ms: float
    index_updated_at: str | None


class HealthResponse(BaseModel):
    status: Literal['healthy'] = 'healthy'
    database: Literal['connected'] = 'connected'
    issues_count: int
    indexed_issues_count: int
    index_updated_at: str | None
    embedding_model: str
    embedding_model_loaded: bool
    llm_available: bool = False
