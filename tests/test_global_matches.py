import unittest

from contribmatch.services.global_matches import discovery_terms, tokens


class DiscoveryTests(unittest.TestCase):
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
