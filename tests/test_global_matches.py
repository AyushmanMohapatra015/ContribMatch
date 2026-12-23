import unittest

from contribmatch.services.global_matches import discovery_terms, diversify_top_repositories, tokens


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
