from typing import Literal

from pydantic import BaseModel, Field, model_validator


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
    indexed_at: str
    language: str | None = None
    assignee_count: int = Field(default=0, ge=0)
    freshness_bucket: Literal['active', 'quiet', 'stale'] = 'stale'


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]
    total_results: int = Field(description='Returned results, not total matching corpus size')
    search_time_ms: float
    index_updated_at: str | None
    offset: int = 0
    has_more: bool = False


class HealthResponse(BaseModel):
    status: Literal['healthy'] = 'healthy'
    database: Literal['connected'] = 'connected'
    issues_count: int
    indexed_issues_count: int
    index_updated_at: str | None
    embedding_model: str
    embedding_model_loaded: bool
    llm_available: bool = False


class ProfileInput(BaseModel):
    github_username: str | None = Field(default=None, pattern=r'^[A-Za-z0-9-]{1,39}$')
    manual_skills: str | None = Field(default=None, max_length=2000)
    experience_level: Literal['beginner', 'intermediate', 'advanced'] = 'intermediate'

    @model_validator(mode='after')
    def require_source(self):
        if not self.github_username and not (self.manual_skills or '').strip():
            raise ValueError('Provide github_username or manual_skills')
        return self


class ProfileResponse(BaseModel):
    id: int
    github_username: str | None
    display_name: str | None
    languages: dict[str, float]
    topics: list[str]
    experience_level: str
    profile_summary: str
    warnings: list[str] = Field(default_factory=list)


class RecommendationResult(BaseModel):
    rank: int
    issue_id: int
    repo: str
    number: int
    title: str
    match_score: float = Field(description='Heuristic ranking score, not a qualification or acceptance probability')
    score_components: dict[str, float]
    score_weights: dict[str, float] = Field(default_factory=dict)
    difficulty: str
    estimated_effort: str | None
    explanation: str
    html_url: str
    labels: list[str]
    indexed_at: str
    updated_at: str = Field(description='Issue update timestamp in the stored GitHub snapshot')
    language: str | None = None
    freshness_bucket: Literal['active', 'quiet', 'stale'] = Field(
        description='Issue update age at generation: <=30 days active, <=90 quiet, otherwise stale; not live status')
    assignee_count: int = Field(ge=0, description='Snapshot assignee count; zero does not prove nobody is working on it')
    comments_count: int = Field(ge=0, description='Snapshot comment count; not a difficulty or maintainer responsiveness estimate')


class RecommendationResponse(BaseModel):
    profile: ProfileResponse
    recommendations: list[RecommendationResult]
    generated_at: str
    offset: int = 0
    has_more: bool = False
