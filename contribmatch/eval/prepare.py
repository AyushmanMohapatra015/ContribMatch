"""Freeze local evaluation pools; optionally make compact dev-only batches."""
import argparse
import hashlib
import json
import random
from datetime import datetime, timezone
from pathlib import Path

from contribmatch.database import connect, initialize
from contribmatch.services.embeddings import EmbeddingService
from contribmatch.services.profile import save_profile
from contribmatch.services.recommend import recommend
from contribmatch.services.search import SearchService

PROFILES = [('python-backend','Python FastAPI Django testing','dev'),
            ('typescript-frontend','TypeScript React Next.js frontend','dev'),
            ('rust-systems','Rust CLI compilers systems','dev'),
            ('full-stack','Python JavaScript web APIs','held_out'),
            ('ml-data','Python PyTorch pandas machine learning','held_out')]


def prepare(source, folder, encoder, *, pool_size=30, dev_only=False, seed=42,
            exclude_paths=(), now=None):
    source, folder = Path(source), Path(folder)
    if not source.is_file() or folder.exists():
        raise ValueError('Source must exist and output directory must be new')
    if not 10 <= pool_size <= 30:
        raise ValueError('Pool size must be 10..30')
    exclusions = {}
    exclusion_files = []
    for value in exclude_paths:
        path = Path(value)
        content = path.read_bytes()
        previous = json.loads(content)
        exclusion_files.append({'path': str(path), 'sha256': hashlib.sha256(content).hexdigest()})
        for profile in previous['profiles']:
            exclusions.setdefault(profile['skills'], set()).update(
                item['url'] for item in profile['candidates'])
    folder.mkdir(parents=True)
    db=connect(source)
    snapshot=connect(folder/'snapshot.db')
    try:
        db.backup(snapshot)
    finally:
        db.close()
    try:
        initialize(snapshot)
        count=snapshot.execute('SELECT count(*) FROM issue_vectors').fetchone()[0]
        if not 30 <= count <= 1000:
            raise ValueError('This bounded evaluation requires 30..1000 indexed issues')
        now=now or datetime.now(timezone.utc)
        bundle={'created_at':now.isoformat(),'model':encoder.model_name,
                'scope':f'{pool_size}-candidate pool ranking, not full-index recall',
                'protocol_version':2, 'seed':seed, 'pool_size':pool_size,
                'sampling':'round-robin keyword, semantic, hybrid, label/language, seeded random',
                'excluded_bundles':exclusion_files, 'label_provenance':'unlabeled',
                'profiles':[]}
        all_ids=[row[0] for row in snapshot.execute('SELECT rowid FROM issue_vectors ORDER BY rowid')]
        # Hash the frozen source before adding evaluation-only profiles.
        snapshot.commit()
        bundle['source_snapshot_sha256']=hashlib.sha256(snapshot.serialize()).hexdigest()
        for name,skills,split in PROFILES:
            if dev_only and split != 'dev':
                continue
            profile=save_profile(snapshot,encoder,manual_skills=skills)
            search=SearchService(snapshot,encoder)
            global_rank={mode:[item['id'] for item in search.search(skills,mode=mode,limit=count,candidate_k=count)]
                         for mode in ('keyword','semantic','hybrid')}
            rows={row['id']:dict(row) for row in snapshot.execute('''SELECT i.*,r.language FROM issues i
                  JOIN repositories r ON r.id=i.repo_id WHERE i.state='open' AND i.is_pull_request=0''')}
            label_rank=sorted(all_ids,key=lambda key:(
                -int('good first issue' in json.loads(rows[key]['labels'] or '[]')),
                -int((rows[key]['language'] or '').lower() in skills.lower()),key))
            rng=random.Random(seed)
            random_rank=rng.sample(all_ids,len(all_ids))
            # Round-robin source contribution avoids one method monopolizing the pool.
            pool=[]
            selected_by={}
            banned=exclusions.get(skills,set())
            sources=dict(global_rank, label_only=label_rank, random=random_rank)
            for position in range(count):
                for method,ranking in sources.items():
                    if (position<len(ranking) and ranking[position] not in pool
                            and rows[ranking[position]]['html_url'] not in banned):
                        pool.append(ranking[position])
                        selected_by[ranking[position]]={'method':method,'rank':position+1}
                    if len(pool)==pool_size:
                        break
                if len(pool)==pool_size:
                    break
            if len(pool) != pool_size:
                raise ValueError(f'Not enough unseen candidates for {name}; use a larger corpus')
            # Recompute ranks within the same pool. BM25 order uses the fixed corpus.
            restricted={mode:sorted(pool,key=lambda key:(ranking.index(key) if key in ranking else count+1,key))
                        for mode,ranking in global_rank.items()}
            # Semantic global KNN covers the corpus; recompute restricted RRF ranks.
            kr={key:index+1 for index,key in enumerate(restricted['keyword'])
                if key in global_rank['keyword']}
            vr={key:index+1 for index,key in enumerate(restricted['semantic'])}
            restricted['hybrid']=sorted(pool,key=lambda key:(-(1/(60+vr[key])+
                (1/(60+kr[key]) if key in kr else 0)),key))
            for policy in (False,True):
                ranked=recommend(snapshot,encoder,profile['id'],limit=pool_size,now=now,
                    candidate_ids=pool,record_history=False,exclude_meta=policy)['recommendations']
                ids=[item['issue_id'] for item in ranked]
                restricted['personalized' if policy else 'personalized_before'] = ids+sorted(set(pool)-set(ids))
            restricted['label_only']=[key for key in label_rank if key in pool]
            random_orders=[random.Random(seed).sample(pool,len(pool)) for seed in range(20)]
            candidates=[{'id':key,'title':rows[key]['title'],'body':rows[key]['body'],
                         'url':rows[key]['html_url'],'label':None,
                         'selected_by':selected_by[key],
                         'source_ranks':{method:order.index(key)+1 for method,order in sources.items()
                                         if key in order}} for key in pool]
            rng.shuffle(candidates)
            bundle['profiles'].append({'name':name,'skills':skills,'split':split,
                'candidates':candidates,'rankings':restricted,'random_orders':random_orders,
                'full_index_top10_pool_coverage':{mode:len(set(order[:10]) & set(pool))/min(10,len(order))
                    if order else 0 for mode,order in global_rank.items()}})
        path=folder/'judgments.json'
        path.write_text(json.dumps(bundle,indent=2),encoding='utf-8')
        total=sum(len(profile['candidates']) for profile in bundle['profiles'])
        print(f'Frozen {total} unlabeled pairs: {path}. Human labels are required; no quality metrics claimed.')
    finally:
        snapshot.close()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',default='data/contribmatch.db')
    parser.add_argument('--output',default='data/evaluation-v1')
    parser.add_argument('--pool-size',type=int,default=30)
    parser.add_argument('--dev-only',action='store_true')
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--exclude',action='append',default=[],help='Prior judgments.json; exclude matching skill/URL pairs')
    args=parser.parse_args()
    prepare(args.source,args.output,EmbeddingService(),pool_size=args.pool_size,
            dev_only=args.dev_only,seed=args.seed,exclude_paths=args.exclude)
