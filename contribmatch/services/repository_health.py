"""Bounded observations of public repository activity and issue replies."""
import asyncio
from datetime import datetime, timedelta, timezone

from contribmatch.services.contribution_brief import repository_availability
from contribmatch.services.github_cache import GitHubCacheUnavailable
from contribmatch.services.github_client import GitHubClient, GitHubError

MAINTAINER_ASSOCIATIONS = {'OWNER', 'MEMBER', 'COLLABORATOR'}
ISSUE_AUTHOR_ASSOCIATIONS = {'NONE', 'CONTRIBUTOR', 'FIRST_TIMER', 'FIRST_TIME_CONTRIBUTOR'}
COMMENT_ACTOR_TYPES = {'User', 'Bot'}


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _canonical_issue_url(url, repo, number):
    if not isinstance(url, str) or not url.isascii():
        return False
    return url.lower() == f'https://github.com/{repo}/issues/{number}'.lower()


def _canonical_comment_url(url, repo, number):
    if not isinstance(url, str) or not url.isascii():
        return False
    prefix = f'https://github.com/{repo}/issues/{number}#issuecomment-'
    if not url.lower().startswith(prefix.lower()):
        return False
    suffix = url[len(prefix):]
    return bool(suffix) and suffix.isdecimal() and not suffix.startswith('0')


def _valid_issue(issue, repo, now):
    if not isinstance(issue, dict) or 'pull_request' in issue:
        return None
    number = issue.get('number')
    if type(number) is not int or number < 1:
        return None
    if not _canonical_issue_url(issue.get('html_url'), repo, number):
        return None
    user = issue.get('user')
    if not isinstance(user, dict):
        return None
    author = user.get('login')
    if not isinstance(author, str) or not author.strip() or user.get('type') != 'User':
        return None
    association = issue.get('author_association')
    if not isinstance(association, str) or association not in ISSUE_AUTHOR_ASSOCIATIONS:
        return None
    created = timestamp(issue.get('created_at'))
    if created is None or not timedelta(days=7) <= now - created <= timedelta(days=90):
        return None
    return number, author, created


def _classify_comment(comment, repo, number, author, created, now):
    if not isinstance(comment, dict):
        return 'invalid'
    if not _canonical_comment_url(comment.get('html_url'), repo, number):
        return 'invalid'
    user = comment.get('user')
    if not isinstance(user, dict):
        return 'invalid'
    login = user.get('login')
    actor_type = user.get('type')
    association = comment.get('author_association')
    sent = timestamp(comment.get('created_at'))
    if (not isinstance(login, str) or not login.strip()
            or not isinstance(actor_type, str) or actor_type not in COMMENT_ACTOR_TYPES
            or not isinstance(association, str) or not association.strip()
            or sent is None or sent < created or sent > now):
        return 'invalid'
    if (association in MAINTAINER_ASSOCIATIONS and actor_type == 'User'
            and login.casefold() != author.casefold()
            and timedelta(0) <= sent - created <= timedelta(days=7)):
        return 'timely_member_reply'
    return 'non_qualifying'


async def observe(repo, now):
    async with GitHubClient(token='', max_retries=0) as client:
        metadata = await client.get_repository(repo)
        if repository_availability(metadata, repo) != 'no_conflict_observed':
            return None
        pushed = timestamp(metadata.get('pushed_at'))
        issues = await client.recent_repository_issues(repo)
        inspected = evaluated = timely = 0
        seen_numbers = set()
        for issue in issues if isinstance(issues, list) else ():
            candidate = _valid_issue(issue, repo, now)
            if candidate is None:
                continue
            number, author, created = candidate
            if number in seen_numbers:
                continue
            seen_numbers.add(number)
            comments, complete = await client.first_issue_comments(repo, number)
            inspected += 1
            quick_reply = False
            page_assessable = isinstance(comments, list)
            if page_assessable:
                for comment in comments:
                    status = _classify_comment(comment, repo, number, author, created, now)
                    if status == 'timely_member_reply':
                        quick_reply = True
                        break
                    if status == 'invalid':
                        page_assessable = False
            if quick_reply or (complete is True and page_assessable):
                evaluated += 1
                timely += int(quick_reply)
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
        except (TimeoutError, GitHubError, GitHubCacheUnavailable, ValueError):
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
