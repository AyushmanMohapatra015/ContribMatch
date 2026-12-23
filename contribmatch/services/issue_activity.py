"""Describe recent public issue activity without inferring ownership."""
import re
from datetime import datetime, timedelta, timezone

from contribmatch.services.repository_health import timestamp


PULL_URL = re.compile(r'https://github\.com/[\w.-]+/[\w.-]+/pull/[1-9]\d*', re.ASCII)
COMMENT_URL = re.compile(r'https://github\.com/[\w.-]+/[\w.-]+/issues/[1-9]\d*#issuecomment-[1-9]\d*',
                         re.ASCII)
CLAIM = re.compile(r"^(?:i(?: am|'m) (?:already |currently )?working on this|i have started working on this)\b",
                   re.IGNORECASE)


def issue_activity(updated_at, events, complete, now=None):
    now = now or datetime.now(timezone.utc)
    updated = timestamp(updated_at)
    age_days = (now - updated).days if updated and updated <= now else None
    pull_requests = set()
    claims = set()
    for event in events or []:
        if not isinstance(event, dict):
            continue
        if event.get('event') == 'cross-referenced':
            source = event.get('source')
            issue = source.get('issue') if isinstance(source, dict) else None
            if isinstance(issue, dict) and 'pull_request' in issue and issue.get('state') == 'open':
                url = issue.get('html_url')
                if isinstance(url, str) and PULL_URL.fullmatch(url):
                    pull_requests.add(url)
        elif event.get('event') == 'commented':
            user = event.get('user')
            created = timestamp(event.get('created_at'))
            body = event.get('body')
            url = event.get('html_url')
            if (isinstance(user, dict) and user.get('type') == 'User' and created
                    and timedelta(0) <= now - created <= timedelta(days=30)
                    and isinstance(body, str) and CLAIM.match(body.replace('’', "'").strip())
                    and isinstance(url, str) and COMMENT_URL.fullmatch(url)):
                claims.add(url)
    return {'days_since_update': age_days, 'inactive_90_days': None if age_days is None else age_days >= 90,
            'timeline_coverage': 'unavailable' if events is None else 'complete' if complete else 'partial',
            'referencing_open_pull_requests': sorted(pull_requests), 'recent_claim_comments': sorted(claims)}
