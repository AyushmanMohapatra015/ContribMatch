"""SQLite connection and atomic, versioned schema initialization."""
import argparse
import os
import sqlite3
from importlib.resources import files
from pathlib import Path

import sqlite_vec

SCHEMA_VERSION = 5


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


def _execute_schema(db: sqlite3.Connection, script: str) -> None:
    # executescript can commit an existing transaction. Let SQLite recognize
    # complete statements, including triggers with internal semicolons.
    start = 0
    for end, character in enumerate(script, start=1):
        if character == ';' and sqlite3.complete_statement(script[start:end]):
            db.execute(script[start:end])
            start = end
    if script[start:].strip():
        db.execute(script[start:])


def initialize(db: sqlite3.Connection) -> None:
    if db.in_transaction:
        raise RuntimeError('Initialize outside an active transaction')
    if db.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION:
        return
    # Rebuild the profile table without renaming referenced child-table FKs.
    db.execute('PRAGMA foreign_keys=OFF')
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            # Another process may have finished migrating while we waited.
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version == SCHEMA_VERSION:
                return
            if not 0 <= version < SCHEMA_VERSION:
                raise RuntimeError(f'Unsupported database schema version: {version}')
            resources = ['schema.sql'] if version == 0 else [
                f'migration_{number}.sql' for number in range(version + 1, SCHEMA_VERSION + 1)]
            for resource in resources:
                _execute_schema(db, files('contribmatch').joinpath(resource).read_text(encoding='utf-8'))
            db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
            if db.execute('PRAGMA foreign_key_check').fetchone():
                raise RuntimeError('Schema migration violated foreign keys')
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
