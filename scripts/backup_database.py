"""Consistent SQLite snapshot for a separate Docker test database (WAL-safe)."""
import argparse
from pathlib import Path

from contribmatch.database import connect


def backup(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if not source.is_file():
        raise ValueError('Source database does not exist')
    if source == destination or destination.exists():
        raise ValueError('Choose a new destination; backups never overwrite files')
    destination.parent.mkdir(parents=True, exist_ok=True)
    db, output = connect(source), None
    try:
        output = connect(destination)
        db.backup(output)
        if output.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise RuntimeError('Backup integrity check failed')
        count = output.execute('SELECT count(*) FROM issues').fetchone()[0]
        print(f'Backup verified: {destination} ({count} issues)')
    finally:
        db.close()
        if output:
            output.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='data/contribmatch.db')
    parser.add_argument('--destination', default='data/docker-seed/contribmatch.db')
    args = parser.parse_args()
    backup(args.source, args.destination)
