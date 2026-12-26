import unittest

from contribmatch.services.contribution_brief import repository_availability


class RepositoryAvailabilityTests(unittest.TestCase):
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
