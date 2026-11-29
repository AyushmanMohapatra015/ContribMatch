"""Freeze a fresh 40-42 pair final pool from an expanded index, without network."""
import argparse
import hashlib
import json
import random
import sqlite3
import struct
import platform
from importlib.metadata import PackageNotFoundError, version
from datetime import datetime, timezone
from pathlib import Path

import sqlite_vec

from contribmatch.database import connect, initialize
from contribmatch.eval.ablate import terms
from contribmatch.eval.prepare import PROFILES
from contribmatch.eval.label import batch_questions
from contribmatch.services.embeddings import DIMENSIONS, EmbeddingService, normalize
from contribmatch.services.profile import save_profile
from contribmatch.services.recommend import SCORE_WEIGHTS, is_meta_issue, recommend
from contribmatch.services.search import SearchService, literal_query

DEPTH = 3
MIN_POOL = 20
WINDOW = 1000


def digest(content):
    return hashlib.sha256(content).hexdigest()


def select_pool(sources, banned, urls):
    """Include every source's unseen top three, then round-robin fill to 20."""
    unseen = {name:[key for key in ids if urls[key] not in banned] for name,ids in sources.items()}
    pool = list(dict.fromkeys(key for ranking in unseen.values() for key in ranking[:DEPTH]))
    for position in range(max((len(ids) for ids in unseen.values()), default=0)):
        if len(pool) >= MIN_POOL:
            break
        for ids in unseen.values():
            if position < len(ids) and ids[position] not in pool:
                pool.append(ids[position])
            if len(pool) >= MIN_POOL:
                break
    if not MIN_POOL <= len(pool) <= 21:
        raise ValueError('Need 20-21 unseen candidates per profile; never silently drop required top-three items')
    return pool, unseen


def prepare_expanded(source, folder, encoder, *, exclude_paths, decision_report, seed=20261129, now=None):
    source, folder = Path(source), Path(folder)
    if not source.is_file() or folder.exists():
        raise ValueError('Source must exist and output directory must be new')
    exclusions, exclusion_files = {}, []
    for name in exclude_paths:
        path = Path(name); content = path.read_bytes()
        exclusion_files.append({'path':str(path),'sha256':digest(content)})
        for profile in json.loads(content)['profiles']:
            exclusions.setdefault(profile['skills'],set()).update(item['url'] for item in profile['candidates'])
    decision_bytes = Path(decision_report).read_bytes()
    decision = json.loads(decision_bytes)
    if (decision.get('judgments_sha256') not in {item['sha256'] for item in exclusion_files}
            or decision.get('parameters',{}).get('weights') != SCORE_WEIGHTS):
        raise ValueError('Decision report must reference an excluded dev bundle and the retained production weights')
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('Use a timezone-aware freeze timestamp')
    implementation = Path(__file__).resolve().parents[1]
    paths = ['services/search.py','services/recommend.py','services/profile.py',
             'services/embeddings.py','services/filters.py','eval/ablate.py',
             'eval/prepare_expanded.py','eval/metrics.py','eval/run.py']
    packages = {}
    for package in ['sqlite-vec','sentence-transformers','torch']:
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = None
    freeze = {'timestamp':now.isoformat(),'selection':'retain current production; reject tested H2/H3 variants',
              'weights':dict(SCORE_WEIGHTS),'retrieval_window':WINDOW,
              'personalized_candidate_limit':50,'experimental_h1':'candidate comparison only; not promoted',
              'decision_report_sha256':digest(decision_bytes),
              'implementation_sha256':{name:digest((implementation/name).read_bytes()) for name in paths},
              'model_name':encoder.model_name,'dimensions':DIMENSIONS,'model_revision':None,
              'runtime':{'python':platform.python_version(),'sqlite':sqlite3.sqlite_version,
                         'packages':packages,'encoder_class':type(encoder).__module__+'.'+type(encoder).__name__},
              'model_limitation':'Cached model revision is not pinned; stored vectors/probes freeze this run only.'}
    folder.mkdir(parents=True)
    status_path = folder/'preparation-status.json'

    def status(state, **details):
        status_path.write_text(json.dumps({'status':state,**details},indent=2),encoding='utf-8')

    status('snapshotting')
    db = connect(folder/'snapshot.db')
    try:
        original = sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)
        try:
            original.backup(db)
        finally:
            original.close()
        initialize(db)
        rows = {row['id']:dict(row) for row in db.execute('''SELECT i.*,r.language,r.full_name
            FROM issues i JOIN repositories r ON r.id=i.repo_id
            JOIN issue_vectors v ON v.rowid=i.id JOIN issue_embeddings e ON e.issue_id=i.id
            WHERE i.state='open' AND i.is_pull_request=0''')}
        vector_count = db.execute('SELECT COUNT(*) FROM issue_vectors').fetchone()[0]
        open_count = db.execute("SELECT COUNT(*) FROM issues WHERE state='open' AND is_pull_request=0").fetchone()[0]
        if not rows or len(rows) != vector_count or len(rows) != open_count:
            raise ValueError('Every open issue needs compatible vector/metadata; reindex a working copy first')
        if db.execute('SELECT 1 FROM issue_embeddings WHERE model_name != ? LIMIT 1',(encoder.model_name,)).fetchone():
            raise ValueError('Embedding model mismatch; do not mix vector spaces')
        source_hash = digest(db.serialize())
        counts = {'stored_issues':db.execute('SELECT COUNT(*) FROM issues').fetchone()[0],
                  'open_indexed_issues':len(rows),'repositories':len({row['repo_id'] for row in rows.values()})}
        status('preparing_profiles',corpus=counts,completed_profiles=0)
        bundle = {'protocol_version':3,'created_at':now.isoformat(),'seed':seed,'model':encoder.model_name,
            'scope':'Fresh post-freeze fixed-pool reranking and bounded candidate-retrieval evaluation; not full-index recall',
            'sampling':{'union_unseen_top_k':DEPTH,'minimum_per_profile':MIN_POOL,
                        'fill':'round-robin source order','exclusion_unit':'exact skills string and GitHub URL',
                        'independence':'Fresh pairs, not unseen profiles or an authenticated independent rater'},
            'source_snapshot_sha256':source_hash,'corpus':counts,'ranking_freeze':freeze,
            'excluded_bundles':exclusion_files,'label_provenance':'unlabeled','profiles':[]}
        urls = {key:row['html_url'] for key,row in rows.items()}
        for profile_number,(name,skills,split) in enumerate([p for p in PROFILES if p[2]=='held_out'],1):
            profile = save_profile(db,encoder,manual_skills=skills)
            query_vector = normalize(encoder.encode([skills])[0])
            blob = db.execute('SELECT embedding FROM profile_vectors WHERE rowid=?',(profile['id'],)).fetchone()[0]
            profile_vector = struct.unpack('<384f',blob)

            class ProfileEncoder:
                model_name = encoder.model_name

                def encode(self, texts):
                    return [profile_vector for _ in texts]

            search = SearchService(db,encoder)
            window = min(WINDOW,len(rows))
            sources = {mode:[item['id'] for item in search.search(skills,mode=mode,limit=window,candidate_k=window)]
                       for mode in ('keyword','semantic','hybrid')}
            sources['personalized'] = [item['issue_id'] for item in recommend(db,encoder,profile['id'],
                limit=50,now=now,record_history=False)['recommendations']]
            label_order = sorted(rows,key=lambda key:(
                -int(any(label.lower()=='good first issue' for label in json.loads(rows[key]['labels'] or '[]'))),
                -int(bool(rows[key]['language']) and rows[key]['language'].lower() in skills.lower()),key))
            sources['label_only'] = label_order
            clean = ' '.join(sorted(terms([profile.get('manual_skills') or '',*profile['languages'],*profile['topics']])))[:2000]
            for method,query in [('profile_candidates',profile['profile_summary'][:2000]),('h1_clean_candidates',clean)]:
                found = SearchService(db,ProfileEncoder()).search(query,limit=window,candidate_k=window)
                sources[method] = [item['id'] for item in found if not is_meta_issue(item['title'])][:50]
            banned = exclusions.get(skills,set())
            pool,unseen = select_pool(sources,banned,urls)
            placeholders = ','.join('?' for _ in pool)
            keyword = [row[0] for row in db.execute('SELECT rowid FROM issues_fts WHERE issues_fts MATCH ? '
                f'AND rowid IN ({placeholders}) ORDER BY rank,rowid',(literal_query(skills),*pool))]
            semantic = [row[0] for row in db.execute(f'SELECT rowid FROM issue_vectors WHERE rowid IN ({placeholders}) '
                'ORDER BY vec_distance_cosine(embedding,?),rowid',(*pool,sqlite_vec.serialize_float32(query_vector)))]
            kr = {key:n for n,key in enumerate(keyword,1)}
            vr = {key:n for n,key in enumerate(semantic,1)}
            rankings = {'keyword':keyword+sorted(set(pool)-set(keyword)),'semantic':semantic,
                        'hybrid':sorted(pool,key=lambda key:(-(1/(60+vr[key])+(1/(60+kr[key]) if key in kr else 0)),key)),
                        'label_only':[key for key in label_order if key in pool]}
            ordered = [item['issue_id'] for item in recommend(db,encoder,profile['id'],limit=len(pool),now=now,
                candidate_ids=pool,record_history=False)['recommendations']]
            rankings['personalized'] = ordered+sorted(set(pool)-set(ordered))
            candidates = [{'id':key,'title':rows[key]['title'],'body':rows[key]['body'],'url':urls[key],'label':None,
                'source_ranks':{method:order.index(key)+1 for method,order in sources.items() if key in order}}
                for key in pool]
            random.Random(seed+profile_number).shuffle(candidates)
            bundle['profiles'].append({'name':name,'skills':skills,'split':split,'candidates':candidates,
                'rankings':rankings,'random_orders':[random.Random(seed+n).sample(pool,len(pool)) for n in range(20)],
                'query_vector':query_vector,'query_vector_sha256':digest(sqlite_vec.serialize_float32(query_vector)),
                'profile_vector_sha256':digest(blob),
                'retrieval_sources':{method:{'original_top10':order[:10],'unseen_top3':unseen[method][:DEPTH],
                    'candidate_count':len(order),'excluded_candidates':len(order)-len(unseen[method])}
                    for method,order in sources.items()},
                'full_index_top10_pool_coverage':{method:len(set(order[:10]) & set(pool))/min(10,len(order))
                    if order else 0 for method,order in sources.items()}})
            status('preparing_profiles',corpus=counts,completed_profiles=profile_number)
        path = folder/'judgments.json'
        with path.open('x',encoding='utf-8') as stream:
            json.dump(bundle,stream,indent=2)
        questions,_ = batch_questions(bundle,'held_out')
        (folder/'questions-held-out.txt').write_text(questions+'\n',encoding='utf-8')
        total = sum(len(p['candidates']) for p in bundle['profiles'])
        status('ready_unlabeled',corpus=counts,total_pairs=total,judgments_sha256=digest(path.read_bytes()))
        print(f'Frozen {total} unlabeled final pairs from {len(rows)} open indexed issues: {path}')
    except Exception as exc:
        status('failed',error_type=type(exc).__name__,recovery='Preserve this folder; fix the cause and retry with a NEW output directory.')
        raise
    finally:
        db.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--exclude',action='append',required=True)
    parser.add_argument('--decision-report',required=True)
    parser.add_argument('--seed',type=int,default=20261129)
    args = parser.parse_args()
    prepare_expanded(args.source,args.output,EmbeddingService(),exclude_paths=args.exclude,
                     decision_report=args.decision_report,seed=args.seed)
