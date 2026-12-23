"""Report per-profile and mean ranking metrics only for complete human labels."""
import argparse
import json
import statistics
from pathlib import Path

from contribmatch.eval.metrics import metrics


def retrieval_diagnostics(profile, labels):
    results = {}
    for name, source in profile['retrieval_sources'].items():
        original = source['original_top10']
        unseen = source['unseen_top3']
        judged = sum(key in labels for key in original)
        results[name] = {
            'original_top10_count':len(original), 'judged_original_top10':judged,
            'top10_pool_coverage':judged/len(original) if original else None,
            'original_precision_at_10':sum(labels[key]>=2 for key in original)/10
                if len(original)==10 and judged==10 else None,
            'unseen_top3_count':len(unseen),
            'conditional_unseen_precision_at_3':sum(labels[key]>=2 for key in unseen)/3
                if len(unseen)==3 and all(key in labels for key in unseen) else None,
            'candidate_count':source['candidate_count'],
            'excluded_candidates':source['excluded_candidates']}
    return results


def evaluate(data,split):
    reports=[]
    global_pool = data.get('kind') == 'global_fixed_pool'
    for profile in data['profiles']:
        if profile['split']!=split:
            continue
        labels={item['id']:item['label'] for item in profile['candidates']}
        if any(value is None for value in labels.values()):
            raise ValueError(f"Missing human judgments for {profile['name']}; no metrics reported")
        if global_pool and any(item.get('judgment', {}).get('source') != 'human'
                               or not item.get('judgment', {}).get('rater_id', '').strip()
                               for item in profile['candidates']):
            raise ValueError(f"Independent human judgments are required for {profile['name']}; no metrics reported")
        scores={name:metrics(order,labels) for name,order in profile['rankings'].items()}
        random_scores=[metrics(order,labels) for order in profile['random_orders']]
        scores['random']={key:statistics.mean(result[key] for result in random_scores) for key in random_scores[0]}
        row = {'profile':profile['name'],'scores':scores,
                        'judgment_sources':{source:sum(
                            item.get('judgment',{}).get('source','unattributed')==source
                            for item in profile['candidates']) for source in sorted({
                                item.get('judgment',{}).get('source','unattributed')
                                for item in profile['candidates']})},
            'pool_coverage':profile['full_index_top10_pool_coverage']}
        if data.get('protocol_version',1) >= 3:
            row['fixed_pool_precision_at_5'] = {name:sum(labels[key]>=2 for key in order[:5])/5
                                               for name,order in profile['rankings'].items()}
            row['retrieval_evaluation'] = retrieval_diagnostics(profile,labels)
        if global_pool:
            row['candidate_count'] = len(labels)
            row['discovery'] = profile['discovery']
        reports.append(row)
    if not reports:
        raise ValueError('No profiles in requested split')
    mean={method:{key:statistics.mean(row['scores'][method][key] for row in reports)
                  for key in next(iter(reports[0]['scores'].values()))}
          for method in reports[0]['scores']}
    report = {'split':split,'profiles':reports,'mean':mean,
            'protocol_version':data.get('protocol_version',1),
            'scope':data.get('scope'), 'seed':data.get('seed'),
            'source_snapshot_sha256':data.get('source_snapshot_sha256'),
            'provenance_note':'Rater provenance is self-reported, not independently authenticated.',
            'limitation':'Small curated candidate pools; not full-index recall or statistical proof.'}
    if data.get('protocol_version',1) >= 3:
        report.update({'corpus':data['corpus'],'ranking_freeze':data['ranking_freeze'],
                       'sampling':data['sampling'],'excluded_bundles':data['excluded_bundles'],
                       'retrieval_limitation':'Conditional unseen precision excludes previously sampled pairs; '
                       'not full-corpus precision or recall. Unjudged original top-ten items leave precision null.'})
    if global_pool:
        report['limitation'] = ('Same-pool comparison within one GitHub result page per profile. '
                                'Does not measure global retrieval recall or student outcomes.')
        report['capture'] = {'created_at': data['created_at'], 'model': data['model']}
    return report


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',default='data/evaluation-v1/judgments.json')
    parser.add_argument('--split',choices=['dev','held_out'],default='dev')
    parser.add_argument('--output',help='Write UTF-8 JSON report (avoids PowerShell redirection encoding differences)')
    args=parser.parse_args()
    report=json.dumps(evaluate(json.loads(Path(args.data).read_text(encoding='utf-8')),args.split),indent=2)
    if args.output:
        Path(args.output).write_text(report,encoding='utf-8')
    print(report)
