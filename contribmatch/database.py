"""SQLite connection and atomic, versioned schema initialization."""
import argparse
import os
import sqlite3
from importlib.resources import files
from pathlib import Path

import sqlite_vec

SCHEMA_VERSION = 4


def connect(path: str | Path) -> sqlite3.Connection:
    if sqlite3.sqlite_version_info < (3, 39, 0):
        raise RuntimeError('SQLite 3.39 or newer is required')
    db = sqlite3.connect(str(path), timeout=10)
    try:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA journal_mode=WAL')
        db.enable_load_extension(True)
        try:
            sqlite_vec.load(db)
        finally:
            db.enable_load_extension(False)
        return db
    except Exception:
        db.close()
        raise


def initialize(db: sqlite3.Connection) -> None:
    if db.in_transaction:
        raise RuntimeError('Initialize outside an active transaction')
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version == SCHEMA_VERSION:
        return
    if version not in (0, 1, 2, 3):
        raise RuntimeError(f'Unsupported database schema version: {version}')
    resources = ['schema.sql'] if version == 0 else (
        ['migration_2.sql','migration_3.sql','migration_4.sql'] if version == 1 else
        ['migration_3.sql','migration_4.sql'] if version == 2 else ['migration_4.sql'])
    schema = '\n'.join(files('contribmatch').joinpath(resource).read_text(encoding='utf-8')
                       for resource in resources)
    # Rebuild the profile table without renaming referenced child-table FKs.
    db.execute('PRAGMA foreign_keys=OFF')
    try:
        db.executescript(f'BEGIN IMMEDIATE;\n{schema}\nPRAGMA user_version={SCHEMA_VERSION};')
        if db.execute('PRAGMA foreign_key_check').fetchone():
            raise RuntimeError('Schema migration violated foreign keys')
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.execute('PRAGMA foreign_keys=ON')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--path', default=os.getenv('DATABASE_PATH', 'data/contribmatch.db'))
    args = parser.parse_args()
    path = Path(args.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    try:
        initialize(db)
        print(f'Initialized schema v{SCHEMA_VERSION}: {path.resolve()}')
    finally:
        db.close()


if __name__ == '__main__':
    main()
