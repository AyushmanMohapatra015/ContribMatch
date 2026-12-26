"""Capture the mixed-language live comparison and export a blind review packet."""

import argparse
import copy
import csv
import inspect
import json
import random
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

from contribmatch.api import recommend
from contribmatch.config import Settings
from contribmatch.eval.report_global_live import ANSWER_COLUMNS, compute_capture_id, is_valid_capture_id
from contribmatch.eval.replay_global import REPLAY_KIND, REPLAY_SCHEMA_VERSION
from contribmatch.main import create_app
from contribmatch.services.embeddings import EmbeddingService
from contribmatch.services.global_matches import CANDIDATE_LIMIT, HEURISTIC_WEIGHTS, select_public_candidates


PROFILE = {'manual_skills': 'Python Rust pytest', 'experience_level': 'beginner'}


def _snapshot_profile(profile):
    return {
        'manual_skills': profile.get('manual_skills'),
        'languages': copy.deepcopy(profile.get('languages', {})),
        'topics': copy.deepcopy(profile.get('topics', [])),
        'experience_level': profile.get('experience_level'),
        'profile_summary': profile.get('profile_summary'),
    }


def capture(encoder, *, search=recommend.public_candidates, seed=42, record_replay=False):
    captured_at = datetime.now(timezone.utc)
    queries = []
    rank_invocations = []
    post_health_rows = None
    post_diversity_rows = None

    async def record(topic, page, language, max_age_days, unassigned_only, good_first_issue_only,
                     *, per_page, cooldown):
        started = perf_counter()
        result = await search(topic, page, language, max_age_days, unassigned_only, good_first_issue_only,
                              per_page=per_page, cooldown=cooldown)
        queries.append(dict(topic=topic, page=page, language=language, per_page=per_page,
                            elapsed_seconds=round(perf_counter() - started, 3), **result))
        return result

    with TemporaryDirectory() as directory:
        settings = Settings(database_path=Path(directory) / 'capture.db', _env_file=None,
                            restricted_demo=False, hosted_mode=False, cookie_secure=False,
                            agent_enabled=False, session_secret=None)
        with ExitStack() as stack:
            stack.enter_context(patch.object(recommend, 'public_candidates', record))
            if record_replay:
                orig_rank_public = recommend.rank_public
                orig_apply_health = recommend.apply_repository_health
                orig_diversify = recommend.diversify_top_repositories

                def record_rank(profile_obj, items, enc, language, now=None, *,
                                learning_target='', allow_heuristic_fallback=False):
                    scoring_now = now if now is not None else datetime.now(timezone.utc)
                    _, selection_trace = select_public_candidates(items)
                    ranked = orig_rank_public(
                        profile_obj, items, enc, language, now=scoring_now,
                        learning_target=learning_target,
                        allow_heuristic_fallback=allow_heuristic_fallback,
                    )
                    pre_health_snapshot = copy.deepcopy(ranked)
                    ranking_mode = (
                        'semantic' if pre_health_snapshot and 'cosine' in pre_health_snapshot[0].get('score_components', {})
                        else ('heuristic' if pre_health_snapshot else None)
                    )
                    rank_invocations.append({
                        'invocation_index': len(rank_invocations),
                        'profile': _snapshot_profile(profile_obj),
                        'language': language,
                        'learning_target': learning_target,
                        'allow_heuristic_fallback': allow_heuristic_fallback,
                        'scoring_now': scoring_now.isoformat(),
                        'input_count': len(items),
                        'input_items': copy.deepcopy(items),
                        'selection_trace': selection_trace,
                        'ranking_mode': ranking_mode,
                        'pre_health_ranked': pre_health_snapshot,
                    })
                    return ranked

                async def record_health(ranked, *, cache=None):
                    nonlocal post_health_rows
                    result_rows = orig_apply_health(ranked, cache=cache)
                    if inspect.isawaitable(result_rows):
                        result_rows = await result_rows
                    post_health_rows = copy.deepcopy(result_rows)
                    return result_rows

                def record_diversify(ranked):
                    nonlocal post_diversity_rows
                    result_rows = orig_diversify(ranked)
                    post_diversity_rows = copy.deepcopy(result_rows)
                    return result_rows

                stack.enter_context(patch.object(recommend, 'rank_public', record_rank))
                stack.enter_context(patch.object(recommend, 'apply_repository_health', record_health))
                stack.enter_context(patch.object(recommend, 'diversify_top_repositories', record_diversify))

            client = stack.enter_context(TestClient(create_app(settings, encoder=encoder)))
            profile = client.post('/api/v1/profiles', params={'global_only': 'true'}, json=PROFILE)
            profile.raise_for_status()
            started = perf_counter()
            response = client.get(f"/api/v1/recommend/{profile.json()['id']}/global")
            elapsed = round(perf_counter() - started, 3)
            if response.is_error:
                raise ValueError(f"Recommendation endpoint returned {response.status_code}: "
                                 f"{response.json().get('detail', 'No details provided')}")
            result = response.json()

    if result['incomplete']:
        raise ValueError('Incomplete GitHub discovery. Retry the capture with a fresh output directory.')
    if [query['language'] for query in queries] != ['Python', 'Rust']:
        raise ValueError('Expected one Python query and one Rust query for this comparison.')
    if result.get('ranking_mode') != 'semantic':
        raise ValueError('Semantic ranking unavailable. Check the cached CPU embedding model.')

    primary, secondary = queries
    candidates = {item['github_id']: item for query in reversed(queries) for item in query['results']}
    baseline_ids = list(dict.fromkeys(item['github_id'] for item in primary['results']))[:5]
    if len(baseline_ids) < 5 or len(result['recommendations']) < 5:
        raise ValueError('Fewer than five issues in one of the compared lists.')
    review_order = sorted(candidates)
    random.Random(seed).shuffle(review_order)
    primary_ids = {item['github_id'] for item in primary['results']}
    secondary_ids = {item['github_id'] for item in secondary['results']}
    bundle = dict(kind='global_live_mixed_language', protocol_version=2, captured_at=captured_at.isoformat(),
                  profile=PROFILE, model=encoder.model_name, elapsed_seconds=elapsed, queries=queries,
                  github_primary_top_five=baseline_ids, secondary_only_ids=sorted(secondary_ids - primary_ids),
                  endpoint=result, review_seed=seed, review_order=review_order)
    bundle['capture_id'] = compute_capture_id(bundle)
    if not record_replay:
        return bundle
    if not rank_invocations or post_health_rows is None:
        raise ValueError('Replay recording did not capture required ranking stages.')
    replay = {
        'kind': REPLAY_KIND,
        'replay_version': REPLAY_SCHEMA_VERSION,
        'capture_protocol_version': bundle['protocol_version'],
        'capture_id': bundle['capture_id'],
        'captured_at': bundle['captured_at'],
        'candidate_limit': CANDIDATE_LIMIT,
        'metadata_weights': dict(HEURISTIC_WEIGHTS),
        'rank_invocations': rank_invocations,
        'stages': {
            'pre_health_ranked': copy.deepcopy(rank_invocations[-1]['pre_health_ranked']),
            'post_health_ranked': post_health_rows,
            'post_diversity_ranked': post_diversity_rows,
        },
    }
    return bundle, replay


def review_packet(bundle):
    by_id = {item['github_id']: item for query in reversed(bundle['queries']) for item in query['results']}
    sections = ['Blind issue review']
    if bundle.get('capture_id'):
        sections.append(f"Capture ID: {bundle['capture_id']}")
    sections.extend([
        f"Profile: beginner developer. Stated skills: {bundle['profile']['manual_skills']}.",
        'Work independently. For each numbered issue, record:',
        '  Relevance: 0 = unrelated, 1 = partial fit, 2 = clear fit, ? = insufficient evidence.',
        '  Feasible first step: yes, no, or ?. If yes, name one concrete action and its evidence.',
        '  If no, record the visible blocker. Use ? when evidence is insufficient.',
        'Consult the linked issue or repository docs when needed. Note any changes since capture.',
        'Use a pseudonymous reviewer ID, keep the capture_id column unchanged, and return your answers by question number.',
        '',
    ])
    for number, issue_id in enumerate(bundle['review_order'], start=1):
        item = by_id[issue_id]
        sections.extend([
            f"{number}. {item['title']}",
            item['html_url'],
            f"Labels: {', '.join(item['labels']) or '(none)'}",
            f"Assignees at capture: {item['assignee_count']}",
            item['snippet'] or '(No captured excerpt.)',
            '',
        ])
    return '\n'.join(sections)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New directory for the capture and review packet')
    parser.add_argument(
        '--record-replay',
        action='store_true',
        help='Write a private replay.json sidecar with recorded ranking stages (never share with blind reviewers)',
    )
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error('Use a new output directory inside an existing parent.')
    try:
        if args.record_replay:
            bundle, replay = capture(EmbeddingService(), record_replay=True)
        else:
            bundle = capture(EmbeddingService())
            replay = None
    except ValueError as exc:
        parser.error(str(exc))
    capture_id = bundle.get('capture_id')
    if not is_valid_capture_id(capture_id):
        parser.error('Captured bundle is missing a valid capture_id.')
    args.output.mkdir()
    (args.output / 'capture.json').write_text(json.dumps(bundle, indent=2) + '\n', encoding='utf-8')
    if replay is not None:
        (args.output / 'replay.json').write_text(json.dumps(replay, indent=2) + '\n', encoding='utf-8')
    (args.output / 'review.txt').write_text(review_packet(bundle), encoding='utf-8')
    with (args.output / 'review-answers.csv').open('x', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(ANSWER_COLUMNS))
        writer.writeheader()
        writer.writerows(
            {'capture_id': capture_id, 'question': number}
            for number in range(1, len(bundle['review_order']) + 1)
        )
    sidecar_note = ' Replay sidecar written to replay.json (private).' if replay is not None else ''
    print(f"Captured {len(bundle['review_order'])} unique issues, including "
          f"{len(bundle['secondary_only_ids'])} from the Rust query alone. Ratings pending.{sidecar_note}")


if __name__ == '__main__':
    main()
