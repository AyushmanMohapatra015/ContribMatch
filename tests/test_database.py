from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from threading import Event

from contribmatch.database import SCHEMA_VERSION, connect, initialize


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(':memory:')
        initialize(self.db)
        self.addCleanup(self.db.close)
        self.db.execute("INSERT INTO repositories(github_id,owner,name,full_name,indexed_at) VALUES(1,'o','r','o/r','now')")
        self.db.execute("""INSERT INTO issues(github_id,repo_id,number,title,created_at,updated_at,html_url,indexed_at)
          VALUES(2,1,1,'python testing','now','now','https://example.com','now')""")

    def vector(self):
        self.db.execute('INSERT INTO issue_vectors(rowid,embedding) VALUES(1,?)', (json.dumps([1.0]+[0.0]*383),))
        self.db.execute("INSERT INTO issue_embeddings(issue_id,embedded_text,created_at) VALUES(1,'python testing','now')")

    def test_initialization_and_constraints(self):
        self.db.commit()
        initialize(self.db)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(self.db.execute('PRAGMA foreign_keys').fetchone()[0],1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE issues SET state='invalid'")

    def test_metadata_preserves_vector_content_change_invalidates(self):
        self.vector()
        self.db.execute('UPDATE issues SET comments_count=3 WHERE id=1')
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0],1)
        self.db.execute("UPDATE issues SET body='changed' WHERE id=1")
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_embeddings').fetchone()[0],0)

    def test_close_reopen_rebuild_and_delete(self):
        self.vector()
        self.db.execute("UPDATE issues SET state='closed' WHERE id=1")
        self.db.execute("INSERT INTO issues_fts(issues_fts) VALUES('rebuild')")
        self.assertEqual(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall(),[])
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0],0)
        self.db.execute("UPDATE issues SET state='open' WHERE id=1")
        self.assertEqual(len(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall()),1)
        self.vector()
        self.db.execute('DELETE FROM issues WHERE id=1')
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0],0)

    def test_repository_context_change_invalidates(self):
        self.vector()
        self.db.execute("UPDATE repositories SET language='Rust' WHERE id=1")
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_embeddings').fetchone()[0],0)

    def test_version_one_migration_preserves_data(self):
        self.db.close()
        self.db=connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript((Path(__file__).parent/'fixtures/schema_v2.sql').read_text(encoding='utf-8'))
        self.db.execute("INSERT INTO repositories(github_id,owner,name,full_name,indexed_at) VALUES(1,'o','r','o/r','now')")
        self.db.execute("""INSERT INTO issues(github_id,repo_id,number,title,created_at,updated_at,html_url,indexed_at)
          VALUES(2,1,1,'python testing','now','now','https://example.com','now')""")
        self.db.commit()
        self.db.execute('DROP TRIGGER repositories_vector_invalidate')
        self.db.execute('PRAGMA user_version=1')
        initialize(self.db)
        self.assertEqual(self.db.execute('SELECT title FROM issues WHERE id=1').fetchone()[0],'python testing')
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
        self.vector()
        self.db.execute("UPDATE repositories SET topics='[\"testing\"]' WHERE id=1")
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0],0)

    def test_two_connections_can_initialize_the_same_older_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'older.db'
            fixture = Path(__file__).parent / 'fixtures/schema_v2.sql'
            with closing(connect(path)) as db, db:
                db.executescript(fixture.read_text(encoding='utf-8'))
                db.execute('PRAGMA user_version=2')
                db.execute("INSERT INTO repositories(github_id,owner,name,full_name,indexed_at) VALUES(1,'o','r','o/r','now')")

            second_connected = Event()
            migration_pending = Event()
            second_writing = Event()

            def migrate_first():
                with closing(connect(path)) as db:
                    self.assertTrue(second_connected.wait(timeout=5))
                    overlapped = False

                    def trace(sql):
                        nonlocal overlapped
                        if sql == 'PRAGMA foreign_key_check':
                            migration_pending.set()
                            overlapped = second_writing.wait(timeout=5)

                    db.set_trace_callback(trace)
                    initialize(db)
                    self.assertTrue(overlapped)

            def migrate_second():
                with closing(connect(path)) as db:
                    second_connected.set()
                    self.assertTrue(migration_pending.wait(timeout=5))

                    def trace(sql):
                        if sql.strip().startswith('BEGIN IMMEDIATE'):
                            second_writing.set()

                    db.set_trace_callback(trace)
                    initialize(db)
                    self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
                    self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0], 1)
                    self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
                    self.assertEqual(db.execute('SELECT full_name FROM repositories').fetchone()[0], 'o/r')

            with ThreadPoolExecutor(max_workers=2) as workers:
                first = workers.submit(migrate_first)
                second = workers.submit(migrate_second)
                first.result(timeout=15)
                second.result(timeout=15)

    def test_profile_invalidation(self):
        self.db.execute("INSERT INTO developer_profiles(id,manual_skills,created_at,updated_at) VALUES(1,'Python','now','now')")
        self.db.execute('INSERT INTO profile_vectors(rowid,embedding) VALUES(1,?)', (json.dumps([1.0]+[0.0]*383),))
        self.db.execute("INSERT INTO profile_embeddings(profile_id,embedded_text,created_at) VALUES(1,'Python','now')")
        self.db.execute("UPDATE developer_profiles SET manual_skills='Rust' WHERE id=1")
        self.assertEqual(self.db.execute('SELECT count(*) FROM profile_vectors').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM profile_embeddings').fetchone()[0],0)

    def test_invalidation_rolls_back_with_source_change(self):
        self.vector()
        self.db.commit()
        self.db.execute("UPDATE issues SET title='changed' WHERE id=1")
        self.db.rollback()
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0],1)
        self.assertEqual(len(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall()),1)


if __name__ == '__main__':
    unittest.main()
