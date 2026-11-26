"""Live read-only T3/GitHub-volume check; run explicitly, never in CI."""
import argparse
import asyncio
import json

from contribmatch.services.github_client import GitHubClient, GitHubError

SEED_REPOS = 'astral-sh/ruff,fastapi/fastapi,microsoft/vscode,pallets/flask,langchain-ai/langchain'


async def probe(args):
    total = 0
    async with GitHubClient() as client:
        for repo in dict.fromkeys(args.repos.split(',')):
            issues = await client.get_issues(repo.strip(), limit=args.limit)
            total += len(issues)
            print(json.dumps({'repo': repo, 'non_pr_open_issues': len(issues),
                              'capped_at': args.limit, 'rate_limit': client.rate_limit}), flush=True)
    print(json.dumps({'total_collected': total, 'volume_gate': 'PASS' if total >= 500 else 'NOT_MET',
                      'note': 'Counts are capped per repo, not exact backlog totals.'}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repos', default=SEED_REPOS)
    parser.add_argument('--limit', type=int, default=150)
    args = parser.parse_args()
    if args.limit <= 0:
        parser.error('--limit must be positive')
    try:
        asyncio.run(probe(args))
    except (GitHubError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
