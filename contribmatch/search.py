"""Search the local issue index; scores are RRF values, not percentages."""
import argparse
import json
import os

from contribmatch.database import connect, initialize
from contribmatch.services.embeddings import EmbeddingService
from contribmatch.services.search import SearchService


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('query')
    parser.add_argument('--mode', choices=['hybrid', 'semantic', 'keyword'], default='hybrid')
    parser.add_argument('--limit', type=int, default=10)
    parser.add_argument('--path', default=os.getenv('DATABASE_PATH', 'data/contribmatch.db'))
    args = parser.parse_args()
    db = connect(args.path)
    try:
        initialize(db)
        print(json.dumps(SearchService(db, EmbeddingService()).search(
            args.query, limit=args.limit, candidate_k=max(50,args.limit), mode=args.mode), indent=2))
    finally:
        db.close()


if __name__ == '__main__':
    main()
