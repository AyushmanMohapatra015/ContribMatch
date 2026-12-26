"""Describe recent public issue activity without inferring ownership."""
import re
from datetime import datetime, timedelta, timezone

from contribmatch.services.repository_health import timestamp


REPO_SEGMENT = r'(?!\.{1,2}(?:/|$))[A-Za-z0-9_.-]+'
REPO_PATTERN = re.compile(rf'{REPO_SEGMENT}/{REPO_SEGMENT}', re.ASCII)
PULL_URL = re.compile(
    rf'https://github\.com/(?P<repo>{REPO_SEGMENT}/{REPO_SEGMENT})/pull/(?P<number>[1-9]\d*)',
    re.ASCII,
)
ISSUE_URL = re.compile(
    rf'https://github\.com/(?P<repo>{REPO_SEGMENT}/{REPO_SEGMENT})/issues/(?P<number>[1-9]\d*)',
    re.ASCII,
)
COMMENT_URL = re.compile(
    rf'https://github\.com/(?P<repo>{REPO_SEGMENT}/{REPO_SEGMENT})/issues/(?P<number>[1-9]\d*)'
    r'#issuecomment-(?P<comment_id>[1-9]\d*)',
    re.ASCII,
)
CLAIM = re.compile(r"^(?:i(?: am|'m) (?:already |currently )?working on this|i have started working on this)\b",
                   re.IGNORECASE)
COMMENT_ACTOR_TYPES = {'User', 'Bot'}


def _positive_int(value):
    return type(value) is int and value >= 1


def _canonical_issue_url(url, expected_number):
    if not isinstance(url, str) or not url.isascii():
        return None
    match = ISSUE_URL.fullmatch(url)
    if match is None or int(match.group('number')) != expected_number:
        return None
    return f"https://github.com/{match.group('repo').lower()}/issues/{expected_number}"


def _canonical_pull_url(url, expected_number):
    if not isinstance(url, str) or not url.isascii():
        return None
    match = PULL_URL.fullmatch(url)
    if match is None or int(match.group('number')) != expected_number:
        return None
    return f"https://github.com/{match.group('repo').lower()}/pull/{expected_number}"


def _canonical_comment_url(url, expected_repo, expected_number):
    if not isinstance(url, str) or not url.isascii():
        return None
    match = COMMENT_URL.fullmatch(url)
    if match is None:
        return None
    if match.group('repo').lower() != expected_repo.lower() or int(match.group('number')) != expected_number:
        return None
    return f"https://github.com/{expected_repo.lower()}/issues/{expected_number}#issuecomment-{match.group('comment_id')}"


def blocking_dependencies(items, complete, *, issue_open):
    if items is None:
        return {'coverage': 'unavailable' if issue_open else 'not_checked', 'open_issue_urls': []}
    if not isinstance(items, list):
        return {'coverage': 'partial', 'open_issue_urls': []}
    page_complete = complete is True
    urls = set()
    for item in items:
        if not isinstance(item, dict) or 'pull_request' in item:
            page_complete = False
            continue
        state = item.get('state')
        number = item.get('number')
        if state not in ('open', 'closed') or not _positive_int(number):
            page_complete = False
            continue
        canonical_url = _canonical_issue_url(item.get('html_url'), number)
        if canonical_url is None:
            page_complete = False
            continue
        if state == 'open':
            urls.add(canonical_url)
    return {'coverage': 'complete' if page_complete else 'partial', 'open_issue_urls': sorted(urls)}


def issue_activity(updated_at, events, complete, now=None, *, repo, number):
    if not isinstance(repo, str) or not repo.isascii() or REPO_PATTERN.fullmatch(repo) is None:
        raise ValueError('Invalid repository identity.')
    if not _positive_int(number):
        raise ValueError('Invalid issue number.')
    now = now or datetime.now(timezone.utc)
    updated = timestamp(updated_at)
    age_days = (now - updated).days if updated and updated <= now else None
    pull_requests = set()
    claims = set()
    if events is None:
        timeline_coverage = 'unavailable'
    elif not isinstance(events, list):
        timeline_coverage = 'partial'
    else:
        page_complete = complete is True
        for event in events:
            if not isinstance(event, dict):
                page_complete = False
                continue
            kind = event.get('event')
            if not isinstance(kind, str) or not kind.strip():
                page_complete = False
                continue
            if kind == 'cross-referenced':
                source = event.get('source')
                issue = source.get('issue') if isinstance(source, dict) else None
                if not isinstance(issue, dict):
                    page_complete = False
                    continue
                state = issue.get('state')
                ref_number = issue.get('number')
                if state not in ('open', 'closed') or not _positive_int(ref_number):
                    page_complete = False
                    continue
                if 'pull_request' in issue:
                    if not isinstance(issue['pull_request'], dict):
                        page_complete = False
                        continue
                    canonical_url = _canonical_pull_url(issue.get('html_url'), ref_number)
                    if canonical_url is None:
                        page_complete = False
                        continue
                    if state == 'open':
                        pull_requests.add(canonical_url)
                else:
                    if _canonical_issue_url(issue.get('html_url'), ref_number) is None:
                        page_complete = False
            elif kind == 'commented':
                user = event.get('user')
                login = user.get('login') if isinstance(user, dict) else None
                actor_type = user.get('type') if isinstance(user, dict) else None
                created = timestamp(event.get('created_at'))
                body = event.get('body')
                canonical_url = _canonical_comment_url(event.get('html_url'), repo, number)
                if (not isinstance(user, dict) or not isinstance(login, str) or not login.strip()
                        or not isinstance(actor_type, str) or actor_type not in COMMENT_ACTOR_TYPES
                        or created is None or created > now or not isinstance(body, str)
                        or canonical_url is None):
                    page_complete = False
                    continue
                if (actor_type == 'User' and timedelta(0) <= now - created <= timedelta(days=30)
                        and CLAIM.match(body.replace('’', "'").strip())):
                    claims.add(canonical_url)
        timeline_coverage = 'complete' if page_complete else 'partial'
    return {'days_since_update': age_days, 'inactive_90_days': None if age_days is None else age_days >= 90,
            'timeline_coverage': timeline_coverage,
            'referencing_open_pull_requests': sorted(pull_requests), 'recent_claim_comments': sorted(claims)}
