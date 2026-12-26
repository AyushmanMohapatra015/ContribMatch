import copy
import unittest
from datetime import datetime, timezone

from contribmatch.services.global_matches import (
    CANDIDATE_LIMIT,
    discovery_terms,
    diversify_top_repositories,
    rank_public,
    select_public_candidates,
    tokens,
)


def _issue(number, *, title=None, url=None, snippet='', repo='example/project'):
    return {
        'github_id': number,
        'title': title if title is not None else f'Fix issue {number}',
        'html_url': url if url is not None else f'https://github.com/{repo}/issues/{number}',
        'labels': ['good first issue'],
        'snippet': snippet,
        'assignee_count': 0,
        'comments_count': 1,
        'updated_at': '2026-12-20T00:00:00Z',
        'repo': repo,
    }


class _FixedEncoder:
    model_name = 'fixed-test-encoder'

    def encode(self, texts):
        return [[1.0] + [0.0] * 383 for _ in texts]


class DiscoveryTests(unittest.TestCase):
    def test_diversity_keeps_scores_and_only_promotes_close_matches(self):
        ranked = [dict(github_id=number, repo=repo, match_score=score)
                  for number, repo, score in [(1, 'team/large', .90), (2, 'TEAM/LARGE', .89),
                                              (3, 'team/large', .88), (4, 'team/large', .87),
                                              (5, 'team/other', .85), (6, 'team/third', .76)]]
        result = diversify_top_repositories(ranked)
        self.assertEqual([item['github_id'] for item in result], [1, 2, 5, 3, 4, 6])
        self.assertEqual(sorted(result, key=lambda item: item['github_id']), ranked)
        self.assertEqual([item['github_id'] for item in ranked], [1, 2, 3, 4, 5, 6])
        self.assertEqual(diversify_top_repositories([]), [])

    def test_language_and_framework_spellings(self):
        for text, expected in [
            ('JS, React.js', ('JavaScript', 'react')),
            ('TS / Next.js', ('TypeScript', 'next.js')),
            ('Golang, K8s', ('Go', 'kubernetes')),
            ('Java Spring Boot', ('Java', '"spring boot"')),
            ('C++ and PostgreSQL', ('C++', 'postgresql')),
        ]:
            with self.subTest(text=text):
                profile = dict(manual_skills=text, languages={}, topics=[])
                self.assertEqual(discovery_terms(profile, '', False), expected)
        self.assertEqual(tokens('C#, C++, C.'), ['c#', 'c++', 'c'])

    def test_only_known_public_topics_leave_server(self):
        profile = dict(manual_skills=None, languages={'Rust': .2, 'Python': .8},
                       topics=['personal-project', 'repo:private/name', 'pytest'])
        self.assertEqual(discovery_terms(profile, '', False), ('Python', 'pytest'))
        profile['manual_skills'] = 'Flask'
        self.assertEqual(discovery_terms(profile, '', False), ('Python', 'flask'))


class SelectionParityTests(unittest.TestCase):
    def test_selection_lengths_zero_29_30_and_over_cap(self):
        profile = {
            'manual_skills': 'Python pytest',
            'languages': {},
            'topics': [],
            'experience_level': 'beginner',
            'profile_summary': 'beginner developer. Stated skills: Python pytest',
        }
        now = datetime(2026, 12, 26, tzinfo=timezone.utc)
        for length in (0, 29, 30, 35):
            with self.subTest(length=length):
                items = [_issue(i) for i in range(1, length + 1)]
                snapshot = copy.deepcopy(items)
                selected, trace = select_public_candidates(items)
                ranked = rank_public(profile, items, _FixedEncoder(), 'Python', now=now)
                self.assertEqual(items, snapshot)
                self.assertEqual(len(selected), min(length, CANDIDATE_LIMIT))
                self.assertEqual(len(trace), length)
                self.assertEqual({item['github_id'] for item in selected}, {item['github_id'] for item in ranked})
                unexamined = [entry for entry in trace if entry['decision'] == 'not_examined_after_cap']
                self.assertEqual(len(unexamined), max(0, length - CANDIDATE_LIMIT))

    def test_selection_exclusions_before_cap_and_unexamined_conflicts_after_cap(self):
        # 1. Meta title does NOT add its ID/URL to seen sets, so a later valid row with same ID/URL is accepted.
        meta_first = _issue(500, title='Roadmap')
        valid_same_id_after_meta = _issue(500, title='Implement roadmap CLI')
        dup_both = _issue(1, url='HTTPS://GITHUB.COM/EXAMPLE/PROJECT/ISSUES/1')
        dup_url_only = _issue(901, url='https://github.com/example/project/issues/2')
        dup_id_only = _issue(3, url='https://github.com/other/repo/issues/999')
        mirror = _issue(902, snippet='Mirrored from https://github.com/upstream/repo/issues/42 details')
        base = [_issue(i) for i in range(1, 30)]  # 29 eligible items (IDs 1..29)

        # Put exclusions before cap; 29 base + valid_same_id_after_meta = 30 accepted.
        # Put conflicting items AFTER cap to prove they are marked not_examined_after_cap, not excluded.
        after_cap_dup = _issue(1)
        after_cap_meta = _issue(950, title='Release Checklist')
        after_cap_mirror = _issue(951, snippet='Mirrored from https://github.com/a/b/issues/7')

        items = [
            base[0],
            dup_both,
            base[1],
            dup_url_only,
            base[2],
            dup_id_only,
            meta_first,
            valid_same_id_after_meta,
            mirror,
            *base[3:],
            after_cap_dup,
            after_cap_meta,
            after_cap_mirror,
        ]
        snapshot = copy.deepcopy(items)
        selected, trace = select_public_candidates(items)
        self.assertEqual(items, snapshot)
        self.assertEqual(len(selected), CANDIDATE_LIMIT)
        self.assertEqual([item['github_id'] for item in selected[:4]], [1, 2, 3, 500])

        by_pos = {entry['input_position']: entry for entry in trace}
        self.assertEqual(by_pos[1]['reason'], 'duplicate_url_and_id')
        self.assertEqual(by_pos[3]['reason'], 'duplicate_url')
        self.assertEqual(by_pos[5]['reason'], 'duplicate_id')
        self.assertEqual(by_pos[6]['reason'], 'meta_title')
        self.assertEqual(by_pos[7]['decision'], 'accepted')
        self.assertEqual(by_pos[8]['reason'], 'mirror_snippet')

        # Last 3 items occur after cap=30 is reached; must NOT be assigned duplicate/meta/mirror reasons.
        for pos in (len(items) - 3, len(items) - 2, len(items) - 1):
            self.assertEqual(by_pos[pos]['decision'], 'not_examined_after_cap')
            self.assertEqual(by_pos[pos]['reason'], 'not_examined_after_cap')
            self.assertIsNone(by_pos[pos]['accepted_rank'])
