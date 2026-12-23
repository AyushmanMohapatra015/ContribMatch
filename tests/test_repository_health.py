import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from contribmatch.services.github_client import GitHubError
from contribmatch.services.repository_health import apply_repository_health, observe


class RepositoryHealthTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_human_repository_members_count_and_sample_is_bounded(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        issue = dict(created_at='2026-12-01T00:00:00Z', author_association='NONE',
                     user={'type': 'User', 'login': 'contributor'})
        comment = dict(created_at='2026-12-03T00:00:00Z', author_association='MEMBER',
                       user={'type': 'User', 'login': 'maintainer'})
        with patch('contribmatch.services.repository_health.GitHubClient') as client:
            github = client.return_value.__aenter__.return_value
            github.get_repository = AsyncMock(return_value={'pushed_at': '2026-12-03T00:00:00Z'})
            github.recent_repository_issues = AsyncMock(return_value=[
                dict(issue, number=1, pull_request={}), dict(issue, number=2), dict(issue, number=3),
                dict(issue, number=4)])
            github.first_issue_comments = AsyncMock(side_effect=[
                ([comment], True), ([dict(comment, user={'type': 'Bot', 'login': 'bot'}),
                                    dict(comment, user={'type': 'User', 'login': 'Contributor'}),
                                    dict(comment, author_association='CONTRIBUTOR')], True)])
            signal = await observe('example/project', now)
            self.assertEqual(signal, dict(recent_push=True, sampled_issues=2, replied_within_week=1))
            self.assertEqual(github.first_issue_comments.await_count, 2)

    async def test_github_failure_leaves_rank_scores_intact(self):
        ranked = [{'repo': f'owner/repo{index}', 'github_id': index, 'match_score': .5}
                  for index in range(4)]
        with patch('contribmatch.services.repository_health.observe', side_effect=GitHubError('unavailable')) as check:
            self.assertEqual(await apply_repository_health(ranked), ranked)
            self.assertEqual(check.await_count, 2)
