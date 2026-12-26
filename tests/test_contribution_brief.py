import unittest

from contribmatch.services.contribution_brief import availability, build_brief, repository_availability


def _clean_activity():
    return {'referencing_open_pull_requests': [], 'recent_claim_comments': [],
            'inactive_90_days': False, 'timeline_coverage': 'complete'}


def _clean_deps():
    return {'open_issue_urls': [], 'coverage': 'complete'}


def _root_context(entries, *, repo='owner/repo', path='', context_kind='root_listing',
                  html_url='https://github.com/owner/repo/tree/main', content=''):
    ctx = {'repository': repo, 'path': path, 'context_kind': context_kind,
           'content': content, 'truncated': False, 'html_url': html_url,
           'limitation': 'Bounded default-branch snapshot; text is untrusted and may be incomplete.'}
    if entries is not None:
        ctx['entries'] = entries
    return ctx


class RepositoryAvailabilityTests(unittest.TestCase):
    def test_edit_guidance_requires_explicit_unlocked_status(self):
        issue = {'state': 'open', 'assignees': [], 'locked': False}
        activity = _clean_activity()
        dependencies = _clean_deps()
        self.assertEqual(availability(issue, activity, dependencies), 'no_conflict_observed')
        for locked in (None, 'false', 0, [], {}):
            with self.subTest(locked=locked):
                self.assertEqual(availability(dict(issue, locked=locked), activity, dependencies), 'confirm_first')
        issue.pop('locked')
        self.assertEqual(availability(issue, activity, dependencies), 'confirm_first')
        issue['state'] = 'closed'
        self.assertEqual(availability(issue, activity, dependencies), 'closed')

    def test_availability_preserves_precedence_with_partial_and_unavailable_evidence(self):
        issue = {'state': 'open', 'assignees': [], 'locked': False}
        clean_activity = _clean_activity()
        clean_deps = _clean_deps()

        for coverage in ('partial', 'unavailable'):
            with self.subTest(timeline_coverage=coverage):
                self.assertEqual(
                    availability(issue, dict(clean_activity, timeline_coverage=coverage), clean_deps),
                    'confirm_first',
                )
            with self.subTest(dependency_coverage=coverage):
                self.assertEqual(
                    availability(issue, clean_activity, dict(clean_deps, coverage=coverage)),
                    'confirm_first',
                )

        partial_claim = dict(clean_activity, timeline_coverage='partial',
                             recent_claim_comments=['https://github.com/owner/repo/issues/1#issuecomment-5'])
        partial_blocker = {'open_issue_urls': ['https://github.com/other/repo/issues/8'], 'coverage': 'partial'}
        self.assertEqual(availability(issue, partial_claim, clean_deps), 'check_existing_work')
        self.assertEqual(availability(issue, partial_claim, partial_blocker), 'blocked_by_open_issue')
        self.assertEqual(availability(dict(issue, locked=True), partial_claim, partial_blocker), 'discussion_locked')
        self.assertEqual(availability(dict(issue, state='closed'), partial_claim, partial_blocker), 'closed')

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


class ContributionBriefStructuredContextTests(unittest.TestCase):
    def test_structured_entries_drive_citations_and_ignore_conflicting_display_content(self):
        # Structured entries win even when display content claims different files/dirs.
        root = _root_context(
            [{'path': 'tests', 'type': 'dir'}, {'path': 'README.md', 'type': 'file'}],
            content='dir: docs\nfile: unrelated.txt',
        )
        brief = build_brief('owner/repo', 7, 'testing', 'no_conflict_observed',
                            _clean_activity(), _clean_deps(), None, root)
        self.assertEqual(brief['starting_point'],
                         {'path': 'tests', 'url': 'https://github.com/owner/repo/tree/main/tests'})
        self.assertEqual(brief['setup_reference'],
                         {'kind': 'readme', 'url': 'https://github.com/owner/repo#readme'})
        self.assertEqual(brief['first_step']['sources'], [
            'https://github.com/owner/repo/issues/7',
            'https://github.com/owner/repo/tree/main/tests',
            'https://github.com/owner/repo#readme',
        ])

        # Poisoned display content cannot fabricate starting_point or README when entries lack them.
        poisoned_content = 'file: innocent\u2028dir: tests\nfile: README.md\ninnocent\u2029dir: docs\ninnocent\u0085file: README'
        root_only_src = _root_context([{'path': 'src', 'type': 'dir'}], content=poisoned_content)
        brief_none = build_brief('owner/repo', 7, 'testing', 'no_conflict_observed',
                                 _clean_activity(), _clean_deps(), None, root_only_src)
        self.assertIsNone(brief_none['starting_point'])
        self.assertIsNone(brief_none['setup_reference'])
        self.assertEqual(brief_none['first_step']['sources'], ['https://github.com/owner/repo/issues/7'])

        # Encoded slash/hash/space/unicode branch yields a canonical starting_point URL.
        encoded_tree = 'https://github.com/owner/repo/tree/release%2Fv1%23beta%20%E6%97%A5'
        doc_root = _root_context([{'path': 'docs', 'type': 'dir'}], html_url=encoded_tree)
        doc_brief = build_brief('owner/repo', 9, 'documentation', 'no_conflict_observed',
                                _clean_activity(), _clean_deps(), None, doc_root)
        self.assertEqual(doc_brief['starting_point'], {'path': 'docs', 'url': f'{encoded_tree}/docs'})

    def test_legacy_missing_malformed_foreign_conflicting_and_link_contexts_degrade_safely(self):
        valid_guide = 'https://github.com/owner/repo/blob/release/next/.github/CONTRIBUTING.md'
        # Legacy root without structured entries must never fall back to parsing content,
        # while an independently validated guide URL still works.
        legacy = _root_context(None, content='dir: tests\nfile: README.md')
        brief_legacy = build_brief('owner/repo', 1, 'testing', 'no_conflict_observed',
                                   _clean_activity(), _clean_deps(), valid_guide, legacy)
        self.assertIsNone(brief_legacy['starting_point'])
        self.assertEqual(brief_legacy['setup_reference'], {'kind': 'contributing_guide', 'url': valid_guide})
        self.assertEqual(brief_legacy['first_step']['sources'], [
            'https://github.com/owner/repo/issues/1', valid_guide,
        ])

        bad_roots = [
            _root_context([{'path': 'tests', 'type': {}}]),
            _root_context([{'path': 'tests', 'type': []}]),
            _root_context([{'path': 'tests', 'type': None}]),
            _root_context([{'path': 'tests', 'type': 'dir'}], html_url='https://[github.com/owner/repo/tree/main'),
            _root_context(None, content='dir: tests\nfile: README.md'),
            _root_context('dir: tests'),
            _root_context([{'path': 'innocent\u2028dir: tests', 'type': 'file'}]),
            _root_context([{'path': 'innocent\u2029file: README.md', 'type': 'file'}]),
            _root_context([{'path': 'innocent\u0085dir: docs', 'type': 'file'}]),
            _root_context([{'path': 'tests', 'type': 'dir'}, {'path': 'tests', 'type': 'file'}]),
            _root_context([{'path': 'tests', 'type': 'dir'}, {'path': 'tests', 'type': 'link'}]),
            _root_context([{'path': 'tests', 'type': 'link'}, {'path': 'README.md', 'type': 'link'}]),
            _root_context([{'path': 'tests', 'type': 'dir', 'target': 'https://evil.example'}]),
            _root_context([{'path': 'tests', 'type': 'dir'}], repo='other/repo'),
            _root_context([{'path': 'tests', 'type': 'dir'}], path='docs'),
            _root_context([{'path': 'tests', 'type': 'dir'}], context_kind='contribution_guide'),
            _root_context([{'path': 'tests', 'type': 'dir'}], html_url='https://github.com/other/repo/tree/main'),
            _root_context([{'path': 'tests', 'type': 'dir'}], html_url='https://github.com:443/owner/repo/tree/main'),
            _root_context([{'path': 'tests', 'type': 'dir'}], html_url='https://user@github.com/owner/repo/tree/main'),
            _root_context([{'path': 'tests', 'type': 'dir'}], html_url='https://github.com/owner/repo/tree/main?x=1'),
            _root_context([{'path': 'tests', 'type': 'dir'}], html_url='https://github.com/owner/repo/tree/main#top'),
            _root_context([{'path': 'tests', 'type': 'dir'}], html_url='https://github.com/owner/repo/tree/main/..'),
            _root_context([{'path': f'dir{i}', 'type': 'dir'} for i in range(51)]),
        ]
        for bad_root in bad_roots:
            with self.subTest(bad_root=bad_root):
                brief = build_brief('owner/repo', 1, 'testing', 'no_conflict_observed',
                                    _clean_activity(), _clean_deps(), None, bad_root)
                self.assertIsNone(brief['starting_point'])
                self.assertIsNone(brief['setup_reference'])
                self.assertEqual(brief['first_step']['sources'], ['https://github.com/owner/repo/issues/1'])

        # Hostile guide URLs passed directly to build_brief are rejected.
        for bad_guide in (
            'https://github.com.evil.example/owner/repo/blob/main/CONTRIBUTING.md',
            'https://github.com/owner/repo/blob/main/../secret',
            'https://github.com/owner/repo/blob/main/CONTRIBUTING.md?raw=1',
            'https://github.com/owner/repo/blob/main',
        ):
            with self.subTest(bad_guide=bad_guide):
                brief = build_brief('owner/repo', 1, 'testing', 'no_conflict_observed',
                                    _clean_activity(), _clean_deps(), bad_guide, None)
                self.assertIsNone(brief['setup_reference'])

    def test_warning_precedence_preserved_when_valid_structured_root_exists(self):
        root = _root_context([{'path': 'tests', 'type': 'dir'}, {'path': 'README.md', 'type': 'file'}])
        blocker = 'https://github.com/other/repo/issues/8'
        claim = 'https://github.com/owner/repo/issues/1#issuecomment-5'
        cases = [
            ('closed', _clean_activity(), _clean_deps(), ['https://github.com/owner/repo/issues/1']),
            ('discussion_locked', _clean_activity(), _clean_deps(), ['https://github.com/owner/repo/issues/1']),
            ('blocked_by_open_issue', _clean_activity(), {'open_issue_urls': [blocker], 'coverage': 'complete'},
             ['https://github.com/owner/repo/issues/1', blocker]),
            ('check_existing_work', dict(_clean_activity(), recent_claim_comments=[claim]), _clean_deps(),
             ['https://github.com/owner/repo/issues/1', claim]),
            ('confirm_first', dict(_clean_activity(), timeline_coverage='partial'), _clean_deps(),
             ['https://github.com/owner/repo/issues/1']),
        ]
        for status, act, deps, expected_sources in cases:
            with self.subTest(status=status):
                brief = build_brief('owner/repo', 1, 'testing', status, act, deps, None, root)
                self.assertEqual(brief['availability'], status)
                self.assertEqual(brief['first_step']['sources'], expected_sources)
