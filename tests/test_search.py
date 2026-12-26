import unittest

from contribmatch.database import connect, initialize
from contribmatch.services.embeddings import index_issues, normalize
from contribmatch.services.ingest import store_repository
from contribmatch.services.search import SearchService
from test_ingest import repository, issue


class Encoder:
    model_name = 'synthetic-test-model'

    def encode(self, texts):
        return [[1.0, 0.0] + [0.0]*382 if 'python' in text.lower()
                else [0.0, 1.0] + [0.0]*382 for text in texts]


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(':memory:')
        initialize(self.db)
        self.addCleanup(self.db.close)
        repo = repository()
        repo.update(language=None, topics=[])
        store_repository(self.db, repo, [issue(), dict(issue(), id=21, number=2, title='rust compiler',
                                                    html_url='https://github.com/owner/repo/issues/2')])
        self.encoder = Encoder()

    def test_index_is_idempotent_and_search_channels_work(self):
        self.assertEqual(index_issues(self.db, self.encoder)['indexed'], 2)
        self.assertEqual(index_issues(self.db, self.encoder)['unchanged'], 2)
        search = SearchService(self.db, self.encoder)
        for mode in ('hybrid', 'semantic', 'keyword'):
            rows = search.search('python testing', mode=mode)
            self.assertEqual(rows[0]['title'], 'python testing')
            self.assertGreater(rows[0]['rrf_score'], 0)
        self.assertAlmostEqual(search.search('python testing')[0]['rrf_score'], 2/61)
        self.assertEqual(search.search('   '), [])
        for query in ('c++', 'astral-sh/ruff', 'good-first-issue', '" OR NOT', '!!!'):
            search.search(query)

    def test_keyword_does_not_load_model_and_mixed_models_fail(self):
        index_issues(self.db, self.encoder)

        class Other:
            model_name = 'other'

            def encode(self, texts):
                raise AssertionError('Keyword mode must not encode')

        search = SearchService(self.db, Other())
        self.assertEqual(len(search.search('testing', mode='keyword')), 1)
        with self.assertRaises(ValueError):
            search.search('testing')

    def test_changed_during_encoding_is_not_published(self):
        db = self.db

        class Changing(Encoder):
            def encode(self, texts):
                db.execute("UPDATE issues SET title='changed' WHERE id=1")
                db.commit()
                return super().encode(texts)

        result = index_issues(db, Changing())
        self.assertEqual(result['changed_during_encoding'], 1)
        self.assertEqual(db.execute('SELECT count(*) FROM issue_vectors WHERE rowid=1').fetchone()[0], 0)

    def test_invalid_vectors_leave_no_partial_batch(self):
        class Invalid(Encoder):
            def encode(self, texts):
                return [[0.0]*384 for _ in texts]

        with self.assertRaises(ValueError):
            index_issues(self.db, Invalid())
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0], 0)
        for vector in ([1.0], [float('nan')]*384, [0.0]*384):
            with self.assertRaises(ValueError):
                normalize(vector)

    def test_closed_issue_is_not_indexed_or_returned(self):
        index_issues(self.db, self.encoder)
        self.db.execute("UPDATE issues SET state='closed' WHERE id=1")
        self.db.commit()
        self.assertEqual(index_issues(self.db, self.encoder)['unchanged'], 1)
        rows = SearchService(self.db, self.encoder).search('python')
        self.assertTrue(all(row['id'] != 1 for row in rows))


if __name__ == '__main__':
    unittest.main()
