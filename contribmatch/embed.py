"""Index ingested issues using the locally cached CPU model."""
import argparse
import json
import os

from contribmatch.database import connect, initialize
from contribmatch.services.embeddings import EmbeddingService, index_issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--path', default=os.getenv('DATABASE_PATH', 'data/contribmatch.db'))
    parser.add_argument('--batch-size', type=int, default=32)
    args = parser.parse_args()
    db = connect(args.path)
    try:
        initialize(db)
        print(json.dumps(index_issues(db, EmbeddingService(), args.batch_size)))
    finally:
        db.close()


if __name__ == '__main__':
    main()
