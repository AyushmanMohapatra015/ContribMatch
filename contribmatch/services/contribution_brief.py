"""Build a first step from verified public issue and repository evidence."""
import re
from urllib.parse import quote

from contribmatch.services.difficulty import BLOCKERS
from contribmatch.services.github_client import (
    ROOT_ENTRY_LIMIT,
    ROOT_ENTRY_TYPES,
    canonical_github_blob_url,
    canonical_github_tree_url,
    is_valid_root_entry_name,
)


WORKFLOWS = {
    'documentation': re.compile(r'\b(?:docs?|documentation|readme|typo)\b', re.I),
    'testing': re.compile(r'\b(?:tests?|testing|test suite|test coverage|pytest)\b', re.I),
}
DIRECTORIES = {'documentation': ('docs', 'documentation'), 'testing': ('tests', 'test', 'spec')}
README_FILES = ('README', 'README.md', 'README.rst')


def _validated_root_context(root, repo: str) -> tuple[str, dict[str, str]] | None:
    if (not isinstance(root, dict) or root.get('context_kind') != 'root_listing'
            or root.get('path') != ''):
        return None
    root_repo = root.get('repository')
    if not isinstance(root_repo, str) or root_repo.casefold() != repo.casefold():
        return None
    tree_url = canonical_github_tree_url(root.get('html_url'), repo)
    if tree_url is None:
        return None
    raw_entries = root.get('entries')
    if not isinstance(raw_entries, list) or len(raw_entries) > ROOT_ENTRY_LIMIT:
        return None
    entries: dict[str, str] = {}
    for item in raw_entries:
        if not isinstance(item, dict) or set(item.keys()) != {'path', 'type'}:
            return None
        path = item['path']
        entry_type = item['type']
        if (not is_valid_root_entry_name(path) or not isinstance(entry_type, str)
                or entry_type not in ROOT_ENTRY_TYPES):
            return None
        if path in entries:
            return None
        entries[path] = entry_type
    return tree_url, entries


def repository_availability(metadata, repo):
    if (not isinstance(metadata, dict) or metadata.get('private') is not False
            or not isinstance(metadata.get('full_name'), str)
            or metadata['full_name'].casefold() != repo.casefold()):
        return 'repository_unverified'
    if metadata.get('disabled') is True:
        return 'repository_disabled'
    if metadata.get('archived') is True:
        return 'repository_archived'
    if metadata.get('disabled') is not False or metadata.get('archived') is not False:
        return 'repository_unverified'
    return 'no_conflict_observed'


def identify_workflow(issue):
    title = issue.get('title')
    if isinstance(title, str):
        matches = {name for name, pattern in WORKFLOWS.items() if pattern.search(title[:256])}
        if matches:
            return next(iter(matches)) if len(matches) == 1 else 'unknown'
    labels = issue_labels(issue)
    documentation = labels & {'docs', 'documentation', 'type documentation', 'area documentation'}
    testing = labels & {'test', 'tests', 'testing', 'type testing', 'area testing'}
    if bool(documentation) != bool(testing):
        return 'documentation' if documentation else 'testing'
    return 'unknown'


def issue_labels(issue):
    labels = issue.get('labels')
    if not isinstance(labels, list):
        return set()
    return {re.sub(r'[\s:_-]+', ' ', label['name'].strip().lower()) for label in labels
            if isinstance(label, dict) and isinstance(label.get('name'), str)}


def availability(issue, activity, dependencies):
    if issue['state'] == 'closed':
        return 'closed'
    if issue.get('locked') is True:
        return 'discussion_locked'
    if dependencies['open_issue_urls']:
        return 'blocked_by_open_issue'
    if issue['assignees'] or activity['referencing_open_pull_requests'] or activity['recent_claim_comments']:
        return 'check_existing_work'
    if (issue.get('locked') is not False or issue_labels(issue) & BLOCKERS or activity['inactive_90_days']
            or activity['timeline_coverage'] != 'complete' or dependencies['coverage'] != 'complete'):
        return 'confirm_first'
    return 'no_conflict_observed'


def build_brief(repo, number, workflow, status, activity, dependencies, guide, root):
    issue_url = f'https://github.com/{repo}/issues/{number}'
    valid_guide = canonical_github_blob_url(guide, repo) if guide else None
    setup = {'kind': 'contributing_guide', 'url': valid_guide} if valid_guide else None
    starting_point = None
    validated_root = _validated_root_context(root, repo)
    if validated_root is not None:
        tree_url, entries = validated_root
        directory = next((path for path in DIRECTORIES.get(workflow, ()) if entries.get(path) == 'dir'), None)
        if directory:
            starting_point = {'path': directory, 'url': f"{tree_url}/{quote(directory, safe='')}"}
        if not setup and any(entries.get(name) == 'file' for name in README_FILES):
            setup = {'kind': 'readme', 'url': f'https://github.com/{repo}#readme'}

    sources = [issue_url]
    if status == 'closed':
        instruction = 'Choose an open issue.'
    elif status == 'discussion_locked':
        instruction = 'The issue conversation is locked on GitHub. Choose an issue where you can discuss the change.'
    elif status == 'repository_archived':
        instruction = 'The repository is archived on GitHub. Choose a repository accepting contributions.'
        sources.append(f'https://github.com/{repo}')
    elif status == 'repository_disabled':
        instruction = 'The repository is disabled on GitHub. Choose another repository.'
        sources.append(f'https://github.com/{repo}')
    elif status == 'repository_unverified':
        instruction = 'Check whether the repository is active and accepting contributions before editing.'
        sources.append(f'https://github.com/{repo}')
    elif status == 'blocked_by_open_issue':
        instruction = 'Review the linked blockers. Ask whether you can help with a blocker or choose another issue.'
        sources += dependencies['open_issue_urls'][:3]
    elif status == 'check_existing_work':
        instruction = 'Review the assignment and related discussion. Ask whether there is a separate task you can help with.'
        sources += activity['referencing_open_pull_requests'][:3] + activity['recent_claim_comments'][:3]
    elif status == 'confirm_first':
        instruction = 'Check the current discussion and confirm the issue is ready and available before editing.'
    elif workflow == 'documentation':
        instruction = 'Locate the affected page. Draft one corrected example or sentence and check nearby pages for style.'
    elif workflow == 'testing':
        instruction = 'Find the test closest to the behavior described in the issue. Read how it is structured and identify one missing case.'
    else:
        instruction = 'Read the issue discussion and confirm the smallest change the maintainers would accept.'

    if status == 'no_conflict_observed':
        if starting_point:
            sources.append(starting_point['url'])
        if setup:
            sources.append(setup['url'])
    return {'workflow': workflow, 'availability': status, 'blocking_dependencies': dependencies, 'setup_reference': setup,
            'starting_point': starting_point, 'first_step': {'instruction': instruction, 'sources': sources}}
