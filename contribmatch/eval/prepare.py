"""Freeze a local DB snapshot, five synthetic profiles and 150 judgments to label."""
import argparse
import json
import random
from datetime import datetime, timezone
from pathlib import Path

from contribmatch.database import connect
from contribmatch.services.embeddings import EmbeddingService
from contribmatch.services.profile import save_profile
from contribmatch.services.recommend import recommend
from contribmatch.services.search import SearchService

PROFILES = [('python-backend','Python FastAPI Django testing','dev'),
            ('typescript-frontend','TypeScript React Next.js frontend','dev'),
            ('rust-systems','Rust CLI compilers systems','dev'),
            ('full-stack','Python JavaScript web APIs','held_out'),
            ('ml-data','Python PyTorch pandas machine learning','held_out')]


def prepare(source, folder, encoder):
    source, folder = Path(source), Path(folder)
    if not source.is_file() or folder.exists():
        raise ValueError('Source must exist and output directory must be new')
    folder.mkdir(parents=True)
    db=connect(source)
    snapshot=connect(folder/'snapshot.db')
    try:
        db.backup(snapshot)
    finally:
        db.close()
    try:
        count=snapshot.execute('SELECT count(*) FROM issue_vectors').fetchone()[0]
        if not 30 <= count <= 1000:
            raise ValueError('This bounded evaluation requires 30..1000 indexed issues')
        now=datetime.now(timezone.utc)
        bundle={'created_at':now.isoformat(),'model':encoder.model_name,
                'scope':'30-candidate pool ranking, not full-index recall','profiles':[]}
        all_ids=[row[0] for row in snapshot.execute('SELECT rowid FROM issue_vectors ORDER BY rowid')]
        for name,skills,split in PROFILES:
            profile=save_profile(snapshot,encoder,manual_skills=skills)
            search=SearchService(snapshot,encoder)
            global_rank={mode:[item['id'] for item in search.search(skills,mode=mode,limit=count,candidate_k=count)]
                         for mode in ('keyword','semantic','hybrid')}
            rows={row['id']:dict(row) for row in snapshot.execute('''SELECT i.*,r.language FROM issues i
                  JOIN repositories r ON r.id=i.repo_id WHERE i.state='open' AND i.is_pull_request=0''')}
            label_rank=sorted(all_ids,key=lambda key:(
                -int('good first issue' in json.loads(rows[key]['labels'] or '[]')),
                -int((rows[key]['language'] or '').lower() in skills.lower()),key))
            rng=random.Random(42)
            random_rank=rng.sample(all_ids,len(all_ids))
            # Round-robin source contribution avoids one method monopolizing the pool.
            pool=[]
            for position in range(count):
                for ranking in [*global_rank.values(),label_rank,random_rank]:
                    if position<len(ranking) and ranking[position] not in pool:
                        pool.append(ranking[position])
                    if len(pool)==30:
                        break
                if len(pool)==30:
                    break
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
                ranked=recommend(snapshot,encoder,profile['id'],limit=30,now=now,
                    candidate_ids=pool,record_history=False,exclude_meta=policy)['recommendations']
                ids=[item['issue_id'] for item in ranked]
                restricted['personalized' if policy else 'personalized_before'] = ids+sorted(set(pool)-set(ids))
            restricted['label_only']=[key for key in label_rank if key in pool]
            random_orders=[random.Random(seed).sample(pool,len(pool)) for seed in range(20)]
            candidates=[{'id':key,'title':rows[key]['title'],'body':rows[key]['body'],
                         'url':rows[key]['html_url'],'label':None} for key in pool]
            rng.shuffle(candidates)
            bundle['profiles'].append({'name':name,'skills':skills,'split':split,
                'candidates':candidates,'rankings':restricted,'random_orders':random_orders,
                'full_index_top10_pool_coverage':{mode:len(set(order[:10]) & set(pool))/min(10,len(order))
                    if order else 0 for mode,order in global_rank.items()}})
        path=folder/'judgments.json'
        path.write_text(json.dumps(bundle,indent=2),encoding='utf-8')
        print(f'Frozen 150 unlabeled pairs: {path}. Human labels are required; no quality metrics claimed.')
    finally:
        snapshot.close()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',default='data/contribmatch.db')
    parser.add_argument('--output',default='data/evaluation-v1')
    args=parser.parse_args()
    prepare(args.source,args.output,EmbeddingService())
