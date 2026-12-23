"""Bounded observations of public repository activity and issue replies."""
import asyncio
from datetime import datetime, timedelta, timezone

from contribmatch.services.github_client import GitHubClient, GitHubError

MAINTAINER_ASSOCIATIONS = {'OWNER', 'MEMBER', 'COLLABORATOR'}


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


async def observe(repo, now):
    async with GitHubClient(token='', max_retries=0) as client:
        metadata = await client.get_repository(repo)
        if metadata.get('private') or metadata.get('archived') or metadata.get('disabled'):
            return None
        pushed = timestamp(metadata.get('pushed_at'))
        issues = await client.recent_repository_issues(repo)
        inspected = evaluated = timely = 0
        for issue in issues:
            if not isinstance(issue, dict) or 'pull_request' in issue:
                continue
            author = (issue.get('user') or {}).get('login')
            created = timestamp(issue.get('created_at'))
            number = issue.get('number')
            if (not author or (issue.get('user') or {}).get('type') != 'User'
                    or issue.get('author_association') not in {'NONE', 'CONTRIBUTOR', 'FIRST_TIMER',
                                                               'FIRST_TIME_CONTRIBUTOR'}
                    or not created or not timedelta(days=7) <= now - created <= timedelta(days=90)
                    or type(number) is not int or number < 1):
                continue
            comments, complete = await client.first_issue_comments(repo, number)
            inspected += 1
            quick_reply = any(
                isinstance(comment, dict) and comment.get('author_association') in MAINTAINER_ASSOCIATIONS
                and (comment.get('user') or {}).get('type') == 'User'
                and (comment.get('user') or {}).get('login', '').lower() != author.lower()
                and (sent := timestamp(comment.get('created_at'))) is not None
                and timedelta(0) <= sent - created <= timedelta(days=7)
                for comment in comments
            )
            if quick_reply or complete:
                evaluated += 1
                timely += quick_reply
            # Even when a comment page is incomplete, bound the API calls.
            if inspected == 2:
                break
        return {'recent_push': pushed is not None and timedelta(0) <= now - pushed <= timedelta(days=90),
                'sampled_issues': evaluated, 'replied_within_week': timely}


async def apply_repository_health(ranked, *, cache=None):
    repos = list(dict.fromkeys(item['repo'].lower() for item in ranked))[:2]
    now = datetime.now(timezone.utc)

    async def check(repo):
        async def load():
            return await asyncio.wait_for(observe(repo, now), timeout=4)

        try:
            if cache is not None:
                return await cache.get(repo, load, cache_if=lambda result: result is not None)
            return await load()
        except (TimeoutError, GitHubError, ValueError):
            return None

    observations = dict(zip(repos, await asyncio.gather(*(check(repo) for repo in repos))))
    for item in ranked:
        evidence = observations.get(item['repo'].lower())
        if evidence is None:
            continue
        count = evidence['sampled_issues']
        replies = evidence['replied_within_week']
        # Apply only a modest boost. Missing evidence and small samples do not penalize a project.
        weights = {'repository_activity': .02, 'maintainer_response': .03}
        factors = {'repository_activity': float(evidence['recent_push']), 'maintainer_response': replies / 2}
        boost = sum(weights[key] * factors[key] for key in weights)
        item['score_components'] = {**item['score_components'], **factors}
        item['score_weights'] = {**{key: weight * (1 - boost) for key, weight in item['score_weights'].items()},
                                 **weights}
        item['match_score'] += (1 - item['match_score']) * boost
        item['repository_health'] = evidence
        if evidence['recent_push']:
            item['explanation'] += ' The repository had a push in the past 90 days.'
        if count:
            item['explanation'] += f' Repository members replied within 7 days on {replies} of {count} sampled issues.'
    return sorted(ranked, key=lambda item: (-item['match_score'], item['github_id']))
