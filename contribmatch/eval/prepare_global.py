"""Freeze public GitHub candidate pools for blind human ranking evaluation."""
import argparse
import asyncio
import json
import random
from datetime import datetime, timezone
from pathlib import Path

from contribmatch.api.search import public_candidates
from contribmatch.eval.prepare import PROFILES
from contribmatch.services.embeddings import EmbeddingService
from contribmatch.services.global_matches import discovery_terms, rank_public
from contribmatch.services.repository_health import apply_repository_health


async def capture(encoder, split, seed=42):
    now = datetime.now(timezone.utc)
    rng = random.Random(seed)
    profiles = []
    for name, skills, profile_split in PROFILES:
        if profile_split != split:
            continue
        experience = 'beginner'
        profile = {'manual_skills': skills, 'languages': {}, 'topics': [],
                   'experience_level': experience,
                   'profile_summary': f'{experience} developer. Public repository languages: . '
                                      f'Topics: . Stated skills: {skills}'}
        language, topic = discovery_terms(profile, '', False)
        data = await public_candidates(topic, 1, language, None, False, False, per_page=30)
        if data['incomplete']:
            raise ValueError(f'GitHub returned incomplete results for {name}. Retry the capture.')
        reranked = rank_public(profile, data['results'], encoder, language, now)
        if not reranked and language and topic:
            topic = ''
            data = await public_candidates(topic, 1, language, None, False, False, per_page=30)
            if data['incomplete']:
                raise ValueError(f'GitHub returned incomplete results for {name}. Retry the capture.')
            reranked = rank_public(profile, data['results'], encoder, language, now)
        if len(reranked) < 5:
            raise ValueError(f'Fewer than five eligible candidates for {name}. Retry the capture.')
        reranked = await apply_repository_health(reranked)
        issue_ids = [item['github_id'] for item in reranked]
        eligible_ids = set(issue_ids)
        if len(eligible_ids) != len(issue_ids):
            raise ValueError(f'Duplicate GitHub issue IDs for {name}. Retry the capture.')
        baseline = list(dict.fromkeys(item['github_id'] for item in data['results']
                                      if item['github_id'] in eligible_ids))
        candidates = [dict(id=item['github_id'], title=item['title'], url=item['html_url'],
                           body=item['snippet'], label=None) for item in reranked]
        rng.shuffle(candidates)
        profiles.append(dict(name=name, skills=f'{experience} developer. Stated skills: {skills}',
                             split=split, candidates=candidates,
                             rankings={'github_order': baseline, 'contribmatch': issue_ids},
                             random_orders=[rng.sample(baseline, len(baseline)) for _ in range(5)],
                             discovery={'language': language, 'topic': topic},
                             full_index_top10_pool_coverage=None))
    if not profiles:
        raise ValueError('No profiles in requested split')
    return dict(kind='global_fixed_pool', created_at=now.isoformat(), model=encoder.model_name,
                protocol_version=2, seed=seed, label_provenance='unlabeled', profiles=profiles,
                scope='Reranking on identical eligible issues from the first GitHub search page')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path, help='New JSON file in an existing directory')
    parser.add_argument('--split', choices=['dev', 'held_out'], default='dev')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists. Use a new file to preserve frozen judgments.')
    try:
        bundle = asyncio.run(capture(EmbeddingService(), args.split))
    except ValueError as exc:
        parser.error(str(exc))
    serialized = json.dumps(bundle, indent=2)
    with args.output.open('x', encoding='utf-8') as handle:
        handle.write(serialized)
    print(f"Frozen {sum(len(profile['candidates']) for profile in bundle['profiles'])} unlabeled pairs.")
