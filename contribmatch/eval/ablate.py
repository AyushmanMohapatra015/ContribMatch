"""Offline development diagnostics; never change production weights or labels."""
import argparse
import hashlib
import json
import re
import sqlite3
import statistics
import struct
from datetime import datetime
from pathlib import Path

from contribmatch.database import connect
from contribmatch.eval.metrics import metrics
from contribmatch.eval.run import evaluate
from contribmatch.services.profile import get_profile
from contribmatch.services.recommend import SCORE_WEIGHTS, is_meta_issue, recommend
from contribmatch.services.search import SearchService

DIVERSITY_PENALTY = 0.05  # One predeclared candidate, not a parameter sweep.
ALIASES = {'tests':'testing', 'test':'testing', 'docs':'documentation',
           'doc':'documentation', 'ts':'typescript', 'js':'javascript',
           'next.js':'nextjs'}


def terms(values):
    return {ALIASES.get(token, token) for value in values
            for token in re.findall(r'[a-z0-9][a-z0-9.+#]*', value.lower())}


def skill_overlap(profile, language, labels, topics):
    """H2: coverage of explicit profile terms, with no cross-language exclusion."""
    skills = terms([profile.get('manual_skills') or '', *profile['languages'], *profile['topics']])
    evidence = terms([language or '', *labels, *topics])
    return len(skills & evidence)/len(skills) if skills else 0.0


def order_rows(rows, *, diversity=False):
    remaining = list(rows)
    selected, counts = [], {}
    while remaining:
        winner = min(remaining, key=lambda row: (
            -(row['score'] - (DIVERSITY_PENALTY*counts.get(row['repo'], 0) if diversity else 0)),
            row['issue_id']))
        selected.append(winner['issue_id'])
        counts[winner['repo']] = counts.get(winner['repo'], 0)+1
        remaining.remove(winner)
    return selected


def diagnose(folder, *, split='dev'):
    if split != 'dev':
        raise ValueError('Ablations are development-only; never tune on the final sample')
    folder = Path(folder)
    judgments = (folder/'judgments.json').read_bytes()
    bundle = json.loads(judgments)
    # Validation rejects incomplete or invalid judgments before accessing storage.
    frozen_report = evaluate(bundle, split)
    source_path = folder/'snapshot.db'
    if not source_path.is_file():
        raise ValueError('Frozen snapshot.db is required')
    source = sqlite3.connect(source_path.resolve().as_uri()+'?mode=ro', uri=True)
    db = connect(':memory:')
    try:
        source.backup(db)
    finally:
        source.close()
    try:
        db.execute('PRAGMA query_only=ON')
        count = db.execute('SELECT COUNT(*) FROM issue_vectors').fetchone()[0]
        if not 1 <= count <= 1000:
            raise ValueError('Use the original bounded dev snapshot (at most 1000 vectors)')
        now = datetime.fromisoformat(bundle['created_at'])
        results = []
        for frozen in bundle['profiles']:
            if frozen['split'] != split:
                continue
            stored = db.execute('SELECT id FROM developer_profiles WHERE manual_skills=? ORDER BY id DESC',
                                (frozen['skills'],)).fetchone()
            if stored is None:
                raise ValueError('Frozen evaluation profile missing')
            profile = get_profile(db, stored['id'])
            vector = db.execute('SELECT embedding FROM profile_vectors WHERE rowid=?', (stored['id'],)).fetchone()
            if vector is None:
                raise ValueError('Frozen profile vector missing')
            embedding = struct.unpack('<384f', vector[0])

            class FrozenEncoder:
                model_name = bundle['model']

                def encode(self, texts):
                    return [embedding for _ in texts]

            encoder = FrozenEncoder()
            labels = {item['id']:item['label'] for item in frozen['candidates']}
            baseline = recommend(db, encoder, stored['id'], limit=len(labels), now=now,
                                 candidate_ids=list(labels), record_history=False)['recommendations']
            base_order = [row['issue_id'] for row in baseline]
            base_order += sorted(set(labels)-set(base_order))
            if base_order != frozen['rankings']['personalized']:
                raise ValueError('Baseline replay differs from frozen ranking; do not compare changed baselines')
            rows, changed = [], []
            for row in baseline:
                rows.append({'issue_id':row['issue_id'], 'repo':row['repo'], 'score':row['match_score']})
                metadata = db.execute('SELECT r.topics FROM issues i JOIN repositories r ON r.id=i.repo_id WHERE i.id=?',
                                      (row['issue_id'],)).fetchone()
                overlap = skill_overlap(profile,row['language'],row['labels'],json.loads(metadata[0] or '[]'))
                score = row['match_score'] + SCORE_WEIGHTS['skill_overlap']*(overlap-row['score_components']['skill_overlap'])
                changed.append({'issue_id':row['issue_id'], 'repo':row['repo'], 'score':score})
            excluded = sorted(set(labels)-{row['issue_id'] for row in baseline})
            variants = {'baseline':base_order,
                        'h2_skill_coverage':order_rows(changed)+excluded,
                        'h3_diversity':order_rows(rows,diversity=True)+excluded,
                        'h2_h3':order_rows(changed,diversity=True)+excluded}
            queries = {'baseline':profile['profile_summary'][:2000],
                       'h1_clean_query':' '.join(sorted(terms([
                           profile.get('manual_skills') or '', *profile['languages'], *profile['topics']])))[:2000]}
            retrieval = {}
            for name, query in queries.items():
                found = SearchService(db,encoder).search(query,limit=count,candidate_k=count)
                ids = [item['id'] for item in found if not is_meta_issue(item['title'])][:50]
                retrieval[name] = {'candidate_count':len(ids),'top10_ids':ids[:10],
                                  'judged_in_top10':len(set(ids[:10]) & set(labels)),
                                  'judged_in_top50':len(set(ids) & set(labels))}
            source_counts = next(row['judgment_sources'] for row in frozen_report['profiles'] if row['profile']==frozen['name'])
            results.append({'profile':frozen['name'],'judgment_sources':source_counts,
                'scores':{name:metrics(order,labels) for name,order in variants.items()},
                'rankings':variants,
                'unique_repositories_at_10':{name:len({db.execute('SELECT repo_id FROM issues WHERE id=?',(key,)).fetchone()[0]
                    for key in order[:10] if key not in excluded}) for name,order in variants.items()},
                'h1_candidate_diagnostic':retrieval})
        means = {name:{metric:statistics.mean(row['scores'][name][metric] for row in results)
                       for metric in results[0]['scores'][name]} for name in results[0]['scores']}
        provenance = {}
        for row in results:
            for name, amount in row['judgment_sources'].items():
                provenance[name] = provenance.get(name, 0)+amount
        return {'scope':'Development diagnostics on fixed judged pools; no production change',
            'judgment_sources':provenance,
            'provenance_note':'Sources are self-reported; AI-assisted ratings are not independent human validation.',
            'judgments_sha256':hashlib.sha256(judgments).hexdigest(),
            'source_snapshot_sha256':bundle.get('source_snapshot_sha256'),
            'source_snapshot_file_sha256':hashlib.sha256(source_path.read_bytes()).hexdigest(),
            'parameters':{'weights':SCORE_WEIGHTS,'diversity_penalty':DIVERSITY_PENALTY,
                          'aliases':ALIASES,'h2_evidence':'repository language/topics and issue labels'},
            'profiles':results,'mean':means,
            'limitations':['All relevance metrics use the same small fixed pools and retain their rater provenance.',
                'H1 changes candidate retrieval, not the fixed-pool personalized scores; no H1 relevance gain is measured.',
                'H1 judged counts are annotation overlap, not recall, precision or quality; unjudged results are unknown.',
                'No full-index recall, independent human validation, final sample or statistical proof.']}
    finally:
        db.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',default='data/evaluation-v2-dev',help='Frozen dev bundle directory')
    parser.add_argument('--output',required=True,help='New JSON report path; existing files are never overwritten')
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        parser.error('Output already exists; preserve it and choose a new path')
    report = diagnose(args.data)
    with output.open('x',encoding='utf-8') as stream:
        json.dump(report,stream,indent=2)
    print(json.dumps(report['mean'],indent=2))
