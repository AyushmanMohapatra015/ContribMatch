"""Shared parameterized snapshot filters for discovery and recommendations."""
from datetime import datetime, timedelta, timezone
import json

from pydantic import BaseModel, Field, field_validator
from fastapi import Query


class IssueFilters(BaseModel):
    repositories: str | None = Field(default=None, max_length=3000)
    language: str | None = Field(default=None, max_length=60)
    max_age_days: int | None = Field(default=None, ge=1, le=3650)
    unassigned_only: bool = False
    good_first_issue_only: bool = False

    @field_validator('language')
    @classmethod
    def clean_language(cls, value):
        return value.strip() or None if value is not None else None

    @property
    def active(self):
        return bool(self.repositories or self.language or self.max_age_days or self.unassigned_only or self.good_first_issue_only)

    def sql(self, now=None):
        clauses = ["i.state='open'", 'i.is_pull_request=0']
        params = {}
        if self.repositories:
            clauses.append('r.full_name COLLATE NOCASE IN (SELECT value FROM json_each(:repositories))')
            params['repositories'] = json.dumps(self.repositories.split(','))
        if self.language:
            clauses.append('r.language=:language COLLATE NOCASE')
            params['language'] = self.language
        if self.max_age_days:
            cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=self.max_age_days)
            clauses.append('julianday(i.updated_at)>=julianday(:cutoff)')
            params['cutoff'] = cutoff.isoformat()
        if self.unassigned_only:
            clauses.append("json_array_length(COALESCE(i.assignees,'[]'))=0")
        if self.good_first_issue_only:
            clauses.append("EXISTS (SELECT 1 FROM json_each(i.labels) WHERE value='good first issue' COLLATE NOCASE)")
        return ' AND '.join(clauses), params


def discovery_filters(language: str | None = Query(default=None, max_length=60),
                      repositories: str | None = Query(default=None, max_length=3000),
                      max_age_days: int | None = Query(default=None, ge=1, le=3650),
                      unassigned_only: bool = False, good_first_issue_only: bool = False):
    return IssueFilters(language=language, repositories=repositories, max_age_days=max_age_days,
                        unassigned_only=unassigned_only, good_first_issue_only=good_first_issue_only)


def freshness(updated_at, now=None):
    age = max(0, ((now or datetime.now(timezone.utc)) -
                  datetime.fromisoformat(updated_at.replace('Z', '+00:00'))).total_seconds()/86400)
    return 'active' if age <= 30 else 'quiet' if age <= 90 else 'stale'
