import unittest

from contribmatch.services.contribution_brief import availability, repository_availability


class RepositoryAvailabilityTests(unittest.TestCase):
    def test_edit_guidance_requires_explicit_unlocked_status(self):
        issue = {'state': 'open', 'assignees': [], 'locked': False}
        activity = {'referencing_open_pull_requests': [], 'recent_claim_comments': [],
                    'inactive_90_days': False, 'timeline_coverage': 'complete'}
        dependencies = {'open_issue_urls': [], 'coverage': 'complete'}
        self.assertEqual(availability(issue, activity, dependencies), 'no_conflict_observed')
        for locked in (None, 'false', 0, [], {}):
            with self.subTest(locked=locked):
                self.assertEqual(availability(dict(issue, locked=locked), activity, dependencies), 'confirm_first')
        issue.pop('locked')
        self.assertEqual(availability(issue, activity, dependencies), 'confirm_first')
        issue['state'] = 'closed'
        self.assertEqual(availability(issue, activity, dependencies), 'closed')

    def test_active_requires_complete_metadata_for_the_requested_public_repository(self):
        metadata = {'private': False, 'full_name': 'Owner/Repo', 'archived': False, 'disabled': False}
        self.assertEqual(repository_availability(metadata, 'owner/repo'), 'no_conflict_observed')
        for field in metadata:
            incomplete = dict(metadata)
            incomplete.pop(field)
            self.assertEqual(repository_availability(incomplete, 'owner/repo'), 'repository_unverified')
        for change in ({'private': True}, {'full_name': 'other/repo'}, {'archived': 'false'}, {'disabled': 0}):
            self.assertEqual(repository_availability(dict(metadata, **change), 'owner/repo'), 'repository_unverified')
        self.assertEqual(repository_availability(None, 'owner/repo'), 'repository_unverified')
