"""Offline feasibility gate; synthetic vectors avoid model downloads."""
import json
import math
import sqlite3
import sys

import sqlite_vec


def connect(path=":memory:"):
    db = sqlite3.connect(path)
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    return db


def literal_query(text):
    return ' OR '.join('"' + token.replace('"', '""') + '"' for token in text.split())


def main():
    db = connect()
    db.executescript('''
        CREATE TABLE issues(id INTEGER PRIMARY KEY, github_id INTEGER UNIQUE,
                            title TEXT NOT NULL, state TEXT NOT NULL);
        CREATE VIEW open_issues AS SELECT id,title FROM issues WHERE state='open';
        CREATE VIRTUAL TABLE fts USING fts5(title,content=open_issues,content_rowid=id);
        CREATE VIRTUAL TABLE vectors USING vec0(embedding float[384] distance_metric=cosine);
        CREATE TRIGGER ai AFTER INSERT ON issues WHEN new.state='open' BEGIN
          INSERT INTO fts(rowid,title) VALUES(new.id,new.title);
        END;
        CREATE TRIGGER au AFTER UPDATE ON issues BEGIN
          INSERT INTO fts(fts,rowid,title)
            SELECT 'delete',old.id,old.title WHERE old.state='open';
          INSERT INTO fts(rowid,title)
            SELECT new.id,new.title WHERE new.state='open';
          DELETE FROM vectors WHERE rowid=old.id;
        END;
        CREATE TRIGGER ad AFTER DELETE ON issues BEGIN
          INSERT INTO fts(fts,rowid,title)
            SELECT 'delete',old.id,old.title WHERE old.state='open';
          DELETE FROM vectors WHERE rowid=old.id;
        END;
    ''')
    for i in range(1, 21):
        state = 'open' if i <= 15 else 'closed'
        title = 'python testing' if i % 2 else 'rust compiler'
        db.execute('INSERT INTO issues VALUES(?,?,?,?)', (i, 1000+i, title, state))
        if state == 'open':
            v = [0.0]*384
            v[0], v[1] = math.cos(i/20), math.sin(i/20)
            db.execute('INSERT INTO vectors(rowid,embedding) VALUES(?,?)', (i,json.dumps(v)))
    q = json.dumps([1.0]+[0.0]*383)
    sql = '''WITH raw_vec AS MATERIALIZED (
      SELECT rowid AS id,distance FROM vectors WHERE embedding MATCH :q AND k=10
    ), v AS (SELECT id,ROW_NUMBER() OVER(ORDER BY distance,id) AS n FROM raw_vec),
    raw_fts AS MATERIALIZED (
      SELECT rowid AS id,rank AS score FROM fts WHERE fts MATCH :text
      ORDER BY rank,rowid LIMIT 10
    ), f AS (SELECT id,ROW_NUMBER() OVER(ORDER BY score,id) AS n FROM raw_fts)
    SELECT COALESCE(v.id,f.id),COALESCE(1.0/(60+v.n),0)+COALESCE(1.0/(60+f.n),0)
    FROM v FULL OUTER JOIN f ON v.id=f.id ORDER BY 2 DESC,1'''
    actual = db.execute(sql, {'q':q,'text':literal_query('python testing')}).fetchall()
    vec = sorted(db.execute('SELECT rowid,distance FROM vectors WHERE embedding MATCH ? AND k=10',(q,)).fetchall(), key=lambda row:(row[1],row[0]))
    fts = db.execute('SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY rank,rowid LIMIT 10', (literal_query('python testing'),)).fetchall()
    expected = {}
    for rows in (vec,fts):
        for rank,row in enumerate(rows,1):
            expected[row[0]] = expected.get(row[0],0)+1/(60+rank)
    assert actual == sorted(expected.items(),key=lambda row:(-row[1],row[0]))
    assert [row[0] for row in actual] != [row[0] for row in vec]
    assert [row[0] for row in actual] != [row[0] for row in fts]
    for text in ('c++','astral-sh/ruff','good-first-issue','" OR NOT'):
        db.execute('SELECT rowid FROM fts WHERE fts MATCH ?', (literal_query(text),)).fetchall()
    db.execute("INSERT INTO issues(github_id,title,state) VALUES(1001,'python testing','closed') ON CONFLICT(github_id) DO UPDATE SET state=excluded.state")
    assert db.execute('SELECT id FROM issues WHERE github_id=1001').fetchone()[0] == 1
    assert db.execute('SELECT rowid FROM vectors WHERE rowid=1').fetchone() is None
    assert 1 not in [r[0] for r in db.execute("SELECT rowid FROM fts WHERE fts MATCH 'python'")]
    db.execute("INSERT INTO fts(fts) VALUES('rebuild')")
    assert 1 not in [r[0] for r in db.execute("SELECT rowid FROM fts WHERE fts MATCH 'python'")]
    db.execute('DELETE FROM vectors WHERE rowid=2')
    db.execute('INSERT INTO vectors(rowid,embedding) VALUES(2,?)',(q,))
    assert abs(db.execute('SELECT distance FROM vectors WHERE embedding MATCH ? AND k=1',(q,)).fetchone()[0]) < 1e-6
    db.execute('DELETE FROM issues WHERE id=3')
    assert db.execute('SELECT rowid FROM vectors WHERE rowid=3').fetchone() is None
    db.commit()
    backup = connect()
    db.backup(backup)
    assert backup.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    assert backup.execute('SELECT rowid FROM vectors WHERE embedding MATCH ? AND k=1',(q,)).fetchone()[0] == 2
    assert backup.execute("SELECT rowid FROM fts WHERE fts MATCH 'python'").fetchall()
    print(json.dumps({'status':'PASS','python':sys.version.split()[0],
      'sqlite':sqlite3.sqlite_version,'sqlite_vec':sqlite_vec.__version__,
      'checks':['RRF versus Python reference','distinct hybrid ranking','literal FTS queries',
        'stable UPSERT','close/delete vector invalidation','FTS rebuild',
        'transactional vector replacement','backup integrity and search']},indent=2))
    backup.close()
    db.close()


if __name__ == '__main__':
    main()
