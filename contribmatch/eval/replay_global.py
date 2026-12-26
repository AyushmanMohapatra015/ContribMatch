"""Offline stage-by-stage diagnostic replay for global mixed-language captures."""

import argparse
import json
import math
import os
from collections import Counter
from datetime import datetime
from pathlib import Path

from contribmatch.eval.report_global_live import compute_capture_id, is_valid_capture_id
from contribmatch.services.global_matches import CANDIDATE_LIMIT, select_public_candidates


REPLAY_KIND = 'global_live_mixed_language_replay'
REPLAY_SCHEMA_VERSION = 1
TRACE_DECISIONS = frozenset({'accepted', 'excluded', 'not_examined_after_cap'})
TRACE_REASONS = frozenset({
    'accepted',
    'duplicate_url',
    'duplicate_id',
    'duplicate_url_and_id',
    'meta_title',
    'mirror_snippet',
    'not_examined_after_cap',
})
LIMITATION_NOTE = (
    'Offline structural diagnostic only. Rank movement, overlap, language counts, and stage '
    'deltas do not prove relevance gains or beginner success; independent human judgments are required.'
)
SCORE_TOLERANCE = 1e-9


def _is_pos_int(value):
    return type(value) is int and value > 0


def _is_finite_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _validate_id_list(ids, name):
    if not isinstance(ids, list) or any(not _is_pos_int(item) for item in ids):
        raise ValueError(f'Invalid github_id list in {name}.')
    if len(ids) != len(set(ids)):
        raise ValueError(f'Duplicate github_id in {name}.')
    return ids


def _validate_ranked_rows(rows, name, *, require_components=True):
    if not isinstance(rows, list):
        raise ValueError(f'{name} must be a list of ranked rows.')
    seen = set()
    validated = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f'{name}[{index}] must be a JSON object.')
        issue_id = row.get('github_id')
        if not _is_pos_int(issue_id):
            raise ValueError(f'{name}[{index}] has an invalid github_id.')
        if issue_id in seen:
            raise ValueError(f'Duplicate github_id {issue_id} in {name}.')
        seen.add(issue_id)
        score = row.get('match_score')
        if not _is_finite_number(score) or not 0 <= score <= 1:
            raise ValueError(f'{name}[{index}] has a nonfinite or invalid match_score.')
        if require_components:
            components = row.get('score_components')
            weights = row.get('score_weights')
            if not isinstance(components, dict) or not isinstance(weights, dict) or not weights:
                raise ValueError(f'{name}[{index}] is missing valid score_components or score_weights.')
            for key, value in components.items():
                if not isinstance(key, str) or not _is_finite_number(value):
                    raise ValueError(f'{name}[{index}] has a nonfinite score_components value for {key!r}.')
            for key, value in weights.items():
                if not isinstance(key, str) or not _is_finite_number(value) or value < 0:
                    raise ValueError(f'{name}[{index}] has a nonfinite score_weights value for {key!r}.')
            if any(key not in components for key in weights):
                raise ValueError(f'{name}[{index}] has weights without matching components.')
            reconstructed = sum(components[key] * weight for key, weight in weights.items())
            if not math.isclose(score, reconstructed, rel_tol=SCORE_TOLERANCE, abs_tol=SCORE_TOLERANCE):
                raise ValueError(f'{name}[{index}] match_score does not match weighted components.')
        validated.append(row)
    return validated


def _validate_score_order(rows, name):
    expected = sorted(rows, key=lambda row: (-row['match_score'], row['github_id']))
    if [row['github_id'] for row in rows] != [row['github_id'] for row in expected]:
        raise ValueError(f'{name} is not ordered by descending match_score and ascending github_id.')


def _validate_capture(capture):
    if not isinstance(capture, dict) or capture.get('kind') != 'global_live_mixed_language':
        raise ValueError('Expected a global_live_mixed_language capture.')
    version = capture.get('protocol_version')
    if type(version) is not int or version != 2:
        raise ValueError(f'Unsupported capture protocol_version: {version!r}. Expected 2.')
    stored_id = capture.get('capture_id')
    if not is_valid_capture_id(stored_id):
        raise ValueError('Version 2 capture is missing a valid capture_id.')
    computed_id = compute_capture_id(capture)
    if stored_id != computed_id:
        raise ValueError('Capture capture_id does not match the canonical capture contents.')

    queries = capture.get('queries')
    if not isinstance(queries, list) or not queries:
        raise ValueError('Capture is missing queries.')
    all_query_ids = set()
    for q_idx, query in enumerate(queries):
        if not isinstance(query, dict) or not isinstance(query.get('language'), str):
            raise ValueError(f'Capture queries[{q_idx}] is invalid.')
        results = query.get('results')
        if not isinstance(results, list):
            raise ValueError(f'Capture queries[{q_idx}].results must be a list.')
        for r_idx, item in enumerate(results):
            if not isinstance(item, dict) or not _is_pos_int(item.get('github_id')):
                raise ValueError(f'Capture queries[{q_idx}].results[{r_idx}] has an invalid github_id.')
            all_query_ids.add(item['github_id'])

    review_order = _validate_id_list(capture.get('review_order'), 'review_order')
    if not review_order:
        raise ValueError('Capture review_order cannot be empty.')
    baseline_ids = _validate_id_list(capture.get('github_primary_top_five'), 'github_primary_top_five')
    endpoint = capture.get('endpoint')
    if not isinstance(endpoint, dict):
        raise ValueError('Capture is missing endpoint object.')
    final_rows = _validate_ranked_rows(endpoint.get('recommendations'), 'endpoint.recommendations', require_components=False)
    final_ids = [row['github_id'] for row in final_rows]

    review_set = set(review_order)
    if not set(baseline_ids) <= review_set:
        raise ValueError('github_primary_top_five contains an issue absent from review_order.')
    if not set(final_ids) <= review_set:
        raise ValueError('endpoint.recommendations contains an issue absent from review_order.')
    if review_set != all_query_ids:
        raise ValueError('review_order must cover exactly the issues in recorded queries.')
    primary_ids = list(dict.fromkeys(item['github_id'] for item in queries[0]['results']))
    if baseline_ids != primary_ids[:5]:
        raise ValueError('github_primary_top_five does not match the primary query order.')
    if endpoint.get('order', 'diverse') not in ('score', 'diverse'):
        raise ValueError('Unsupported endpoint order mode.')
    if endpoint.get('incomplete') is True:
        raise ValueError('Incomplete captures cannot support complete replay diagnostics.')
    return computed_id, final_rows


def _validate_selection_trace(trace):
    if not isinstance(trace, list):
        raise ValueError('Replay selection_trace must be a list.')
    accepted_ids = []
    seen_accepted = set()
    for expected_pos, entry in enumerate(trace):
        if not isinstance(entry, dict):
            raise ValueError(f'selection_trace[{expected_pos}] must be an object.')
        if type(entry.get('input_position')) is not int or entry['input_position'] != expected_pos:
            raise ValueError(f'selection_trace[{expected_pos}] has contradictory input_position.')
        issue_id = entry.get('github_id')
        if not _is_pos_int(issue_id):
            raise ValueError(f'selection_trace[{expected_pos}] has an invalid github_id.')
        if not isinstance(entry.get('html_url'), str) or not entry['html_url']:
            raise ValueError(f'selection_trace[{expected_pos}] has an invalid html_url.')
        decision = entry.get('decision')
        reason = entry.get('reason')
        if (not isinstance(decision, str) or not isinstance(reason, str)
                or decision not in TRACE_DECISIONS or reason not in TRACE_REASONS):
            raise ValueError(f'selection_trace[{expected_pos}] has an invalid decision or reason.')
        if decision == 'accepted':
            if (reason != 'accepted' or type(entry.get('accepted_rank')) is not int
                    or entry['accepted_rank'] != len(accepted_ids) + 1):
                raise ValueError(f'selection_trace[{expected_pos}] has inconsistent accepted_rank.')
            if issue_id in seen_accepted:
                raise ValueError(f'selection_trace[{expected_pos}] accepted duplicate github_id {issue_id}.')
            seen_accepted.add(issue_id)
            accepted_ids.append(issue_id)
        else:
            if entry.get('accepted_rank') is not None:
                raise ValueError(f'selection_trace[{expected_pos}] must have accepted_rank=None when not accepted.')
            if decision == 'not_examined_after_cap' and reason != 'not_examined_after_cap':
                raise ValueError(f'selection_trace[{expected_pos}] has inconsistent post-cap reason.')
            if decision == 'excluded' and reason in ('accepted', 'not_examined_after_cap'):
                raise ValueError(f'selection_trace[{expected_pos}] has inconsistent exclusion reason.')
    return accepted_ids


def _validate_replay(replay, expected_capture_id, final_rows, endpoint_order, capture):
    if not isinstance(replay, dict) or replay.get('kind') != REPLAY_KIND:
        raise ValueError(f'Expected a {REPLAY_KIND} sidecar.')
    version = replay.get('replay_version')
    if type(version) is not int or version != REPLAY_SCHEMA_VERSION:
        raise ValueError(f'Unsupported replay_version: {version!r}. Expected {REPLAY_SCHEMA_VERSION}.')
    if replay.get('capture_protocol_version') != 2:
        raise ValueError('Replay sidecar capture_protocol_version must be 2.')
    sidecar_capture_id = replay.get('capture_id')
    if not is_valid_capture_id(sidecar_capture_id) or sidecar_capture_id != expected_capture_id:
        raise ValueError('Replay sidecar capture_id does not match the capture.')

    invocations = replay.get('rank_invocations')
    if not isinstance(invocations, list) or not invocations:
        raise ValueError('Replay sidecar is missing rank_invocations.')
    # Successful mixed-language captures currently have exactly two searches and
    # one rank call. Broadened/fallback captures are rejected by the capture tool.
    if len(invocations) != 1 or len(capture['queries']) != 2:
        raise ValueError('Replay currently requires one rank invocation and two query pages.')
    if type(replay.get('candidate_limit')) is not int or replay['candidate_limit'] != CANDIDATE_LIMIT:
        raise ValueError('Unsupported replay candidate_limit.')
    last_rank = invocations[0]
    if not isinstance(last_rank, dict):
        raise ValueError('Replay rank_invocations entry must be an object.')
    if not isinstance(last_rank.get('scoring_now'), str) or not last_rank['scoring_now']:
        raise ValueError('Replay rank invocation is missing scoring_now.')
    try:
        scoring_now = datetime.fromisoformat(last_rank['scoring_now'].replace('Z', '+00:00'))
        if scoring_now.tzinfo is None or scoring_now.utcoffset() is None:
            raise ValueError
    except ValueError:
        raise ValueError('Replay scoring_now must be a timezone-aware ISO timestamp.') from None
    if last_rank.get('ranking_mode') != 'semantic' or capture['endpoint'].get('ranking_mode') != 'semantic':
        raise ValueError('Complete replay requires recorded semantic ranking.')
    if not isinstance(last_rank.get('profile'), dict) or not isinstance(capture.get('profile'), dict):
        raise ValueError('Replay is missing the captured profile.')
    if any(last_rank['profile'].get(key) != capture['profile'].get(key)
           for key in ('manual_skills', 'experience_level')):
        raise ValueError('Replay profile does not match the capture.')
    primary, secondary = capture['queries']
    merged = (primary['results'][:20]
              + [dict(item, language=secondary['language']) for item in secondary['results']]
              + primary['results'][20:])
    if last_rank.get('input_items') != merged:
        raise ValueError('Replay input_items do not match the recorded query merge.')
    if type(last_rank.get('input_count')) is not int or last_rank['input_count'] != len(merged):
        raise ValueError('Replay input_count does not match its input_items.')
    try:
        selected, expected_trace = select_public_candidates(merged)
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError('Recorded query items cannot support candidate selection.') from exc
    accepted_ids = _validate_selection_trace(last_rank.get('selection_trace'))
    if last_rank['selection_trace'] != expected_trace:
        raise ValueError('Replay selection_trace contradicts the recorded input_items.')

    stages = replay.get('stages')
    if not isinstance(stages, dict):
        raise ValueError('Replay sidecar is missing stages.')
    pre_health = _validate_ranked_rows(stages.get('pre_health_ranked'), 'stages.pre_health_ranked')
    post_health = _validate_ranked_rows(stages.get('post_health_ranked'), 'stages.post_health_ranked')
    post_diversity = stages.get('post_diversity_ranked')
    if endpoint_order == 'diverse':
        if post_diversity is None:
            raise ValueError('Replay sidecar is missing stages.post_diversity_ranked for diverse order.')
        post_diversity = _validate_ranked_rows(post_diversity, 'stages.post_diversity_ranked')
    elif post_diversity is not None:
        post_diversity = _validate_ranked_rows(post_diversity, 'stages.post_diversity_ranked')

    _validate_score_order(pre_health, 'stages.pre_health_ranked')
    _validate_score_order(post_health, 'stages.post_health_ranked')
    if last_rank.get('pre_health_ranked') != pre_health:
        raise ValueError('Replay invocation and stage pre-health snapshots disagree.')

    metadata_weights = replay.get('metadata_weights')
    if (not isinstance(metadata_weights, dict) or not metadata_weights
            or 'cosine' in metadata_weights
            or any(not _is_finite_number(weight) or weight < 0 for weight in metadata_weights.values())
            or not math.isclose(sum(metadata_weights.values()), 1.0, abs_tol=SCORE_TOLERANCE)):
        raise ValueError('Replay metadata_weights must be recorded normalized non-cosine weights.')
    selected_by_id = {item['github_id']: item for item in selected}

    # Verify pre-health scores reconstruct cleanly from recorded base components and weights.
    for index, row in enumerate(pre_health):
        if 'repository_health' in row or 'repository_activity' in row['score_weights']:
            raise ValueError(f'stages.pre_health_ranked[{index}] unexpectedly contains repository health mutations.')
        if 'cosine' not in row['score_components'] or 'cosine' not in row['score_weights']:
            raise ValueError('Semantic base snapshot is missing cosine evidence.')
        base_weights = {key: weight for key, weight in row['score_weights'].items() if key != 'cosine'}
        total = sum(base_weights.values())
        if (total <= 0 or set(base_weights) != set(metadata_weights)
                or any(not math.isclose(weight / total, metadata_weights[key],
                                        rel_tol=SCORE_TOLERANCE, abs_tol=SCORE_TOLERANCE)
                       for key, weight in base_weights.items())):
            raise ValueError('Replay metadata_weights disagree with the recorded base weights.')
        source = selected_by_id.get(row['github_id'])
        if source is None or any(row.get(key) != value for key, value in source.items()):
            raise ValueError('Pre-health row contradicts its admitted input item.')

    final_ids = [row['github_id'] for row in final_rows]
    pre_ids = [row['github_id'] for row in pre_health]
    post_ids = [row['github_id'] for row in post_health]
    expected_set = set(final_ids)
    if set(accepted_ids) != expected_set:
        raise ValueError('Replay selection_trace accepted IDs do not match final endpoint recommendations.')
    if set(pre_ids) != expected_set or set(post_ids) != expected_set:
        raise ValueError('Replay stage IDs do not match final endpoint recommendations.')
    if post_diversity is not None:
        health_by_id = {row['github_id']: row for row in post_health}
        if any(row != health_by_id.get(row['github_id']) for row in post_diversity):
            raise ValueError('Diversity stage must preserve post-health rows and scores.')

    authoritative_stage = post_diversity if endpoint_order == 'diverse' else post_health
    authoritative_ids = [row['github_id'] for row in authoritative_stage]
    if authoritative_ids != final_ids:
        raise ValueError('Replay final stage order does not match capture endpoint recommendations.')
    for final_row, stage_row in zip(final_rows, authoritative_stage, strict=True):
        if not math.isclose(final_row['match_score'], stage_row['match_score'],
                            rel_tol=SCORE_TOLERANCE, abs_tol=SCORE_TOLERANCE):
            raise ValueError(
                f"Replay final stage score for github_id {final_row['github_id']} does not match capture."
            )
        if final_row != stage_row:
            raise ValueError('Replay final stage row does not match capture endpoint evidence.')
    return last_rank, accepted_ids, pre_health, post_health, authoritative_stage


def _query_membership(capture):
    queries = capture['queries']
    by_query = []
    membership_by_id = {}
    for query in queries:
        lang = query['language']
        ids = list(dict.fromkeys(item['github_id'] for item in query['results']))
        by_query.append({'language': lang, 'topic': query.get('topic', ''), 'unique_issues': len(ids),
                         'raw_occurrences': len(query['results'])})
        for issue_id in ids:
            membership_by_id.setdefault(issue_id, []).append(lang)
    primary_ids = set(item['github_id'] for item in queries[0]['results'])
    secondary_ids = set(item['github_id'] for query in queries[1:] for item in query['results'])
    return {
        'queries': by_query,
        'primary_only_ids': sorted(primary_ids - secondary_ids),
        'secondary_only_ids': sorted(secondary_ids - primary_ids),
        'both_queries_ids': sorted(primary_ids & secondary_ids),
        'total_unique_issues': len(membership_by_id),
    }, membership_by_id


def _top_five_transition(from_order, to_order):
    from_top = from_order[:5]
    to_top = to_order[:5]
    from_pos = {issue_id: rank for rank, issue_id in enumerate(from_order, start=1)}
    to_pos = {issue_id: rank for rank, issue_id in enumerate(to_order, start=1)}
    focus_ids = list(dict.fromkeys([*from_top, *to_top]))
    return {
        'from_top_five': from_top,
        'to_top_five': to_top,
        'entered_top_five': [issue_id for issue_id in to_top if issue_id not in from_top],
        'exited_top_five': [issue_id for issue_id in from_top if issue_id not in to_top],
        'shared_top_five_count': len(set(from_top) & set(to_top)),
        'rank_changes': [
            {
                'github_id': issue_id,
                'from_rank': from_pos.get(issue_id),
                'to_rank': to_pos.get(issue_id),
                'delta': (from_pos[issue_id] - to_pos[issue_id])
                if issue_id in from_pos and issue_id in to_pos else None,
            }
            for issue_id in focus_ids
        ],
    }


def _membership_counts(ids, primary_only, secondary_only, both_queries):
    id_set = set(ids)
    return {
        'primary_only': len(id_set & primary_only),
        'secondary_only': len(id_set & secondary_only),
        'both_queries': len(id_set & both_queries),
    }


def diagnose_capture(capture, replay=None):
    """Produce a deterministic offline stage diagnostic for a v2 global live capture."""
    capture_id, final_rows = _validate_capture(capture)
    membership, membership_by_id = _query_membership(capture)
    primary_full_order = list(dict.fromkeys(item['github_id'] for item in capture['queries'][0]['results']))
    final_ids = [row['github_id'] for row in final_rows]
    endpoint = capture['endpoint']
    endpoint_order = endpoint.get('order', 'diverse')

    primary_only_set = set(membership['primary_only_ids'])
    secondary_only_set = set(membership['secondary_only_ids'])
    both_set = set(membership['both_queries_ids'])

    base_summary = {
        'capture_id': capture_id,
        'capture_protocol_version': capture['protocol_version'],
        'captured_at': capture.get('captured_at'),
        'github_primary_baseline': {
            'scope': 'Primary query only (first GitHub search page); GitHub did not rank both languages jointly.',
            'top_five': list(capture['github_primary_top_five']),
            'full_order': primary_full_order,
        },
        'query_membership': {
            **membership,
            'final_top_five_by_membership': _membership_counts(
                final_ids[:5], primary_only_set, secondary_only_set, both_set
            ),
        },
        'final_endpoint_output': {
            'order_mode': endpoint_order,
            'ranking_mode': endpoint.get('ranking_mode'),
            'discovery_queries': endpoint.get('discovery_queries', []),
            'order': final_ids,
            'top_five': final_ids[:5],
        },
        'limitation': LIMITATION_NOTE,
    }

    if replay is None:
        return {
            'diagnostic_status': 'limited_no_replay_sidecar',
            'replay_sidecar_present': False,
            'unavailable_stages': [
                'candidate_selection_trace',
                'same_pool_github_response_order',
                'metadata_only_counterfactual',
                'recorded_semantic_base',
                'recorded_post_health',
                'diversity_delta',
            ],
            'unavailable_reason': (
                'No replay sidecar was supplied. Intermediate selection traces, pre-health score '
                'components, and exact scoring time are absent from capture.json, and final endpoint '
                'components may already contain repository_health adjustments. Run '
                '`python -m contribmatch.eval.capture_global_live --output <NEW_DIR> --record-replay` '
                'to record a fresh sidecar.'
            ),
            **base_summary,
        }

    last_rank, accepted_ids, pre_health, post_health, final_stage = _validate_replay(
        replay, capture_id, final_rows, endpoint_order, capture
    )
    metadata_weights = replay['metadata_weights']

    # Metadata-only counterfactual on the exact same admitted pool and recorded base components.
    metadata_rows = []
    for row in pre_health:
        components = row['score_components']
        for key in metadata_weights:
            if key not in components:
                raise ValueError(f"Pre-health row for github_id {row['github_id']} is missing component {key!r}.")
        contributions = {key: components[key] * weight for key, weight in metadata_weights.items()}
        score = sum(contributions.values())
        if not math.isfinite(score):
            raise ValueError(f"Nonfinite metadata score for github_id {row['github_id']}.")
        metadata_rows.append({
            'github_id': row['github_id'],
            'repo': row.get('repo'),
            'match_score': score,
            'weighted_contributions': contributions,
        })
    metadata_rows.sort(key=lambda row: (-row['match_score'], row['github_id']))
    metadata_order = [row['github_id'] for row in metadata_rows]

    semantic_order = [row['github_id'] for row in pre_health]
    post_health_order = [row['github_id'] for row in post_health]
    pre_by_id = {row['github_id']: row for row in pre_health}

    decision_counts = Counter(entry['decision'] for entry in last_rank['selection_trace'])
    reason_counts = Counter(entry['reason'] for entry in last_rank['selection_trace'])
    enriched_occurrences = [
        {**entry, 'source_queries': list(membership_by_id.get(entry['github_id'], []))}
        for entry in last_rank['selection_trace']
    ]

    semantic_rows_summary = [
        {
            'github_id': row['github_id'],
            'repo': row.get('repo'),
            'match_score': row['match_score'],
            'score_components': dict(row['score_components']),
            'score_weights': dict(row['score_weights']),
            'weighted_contributions': {
                key: row['score_components'][key] * weight
                for key, weight in row['score_weights'].items()
            },
        }
        for row in pre_health
    ]

    health_deltas = []
    health_adjusted_ids = []
    for row in post_health:
        issue_id = row['github_id']
        base_score = pre_by_id[issue_id]['match_score']
        adjusted = 'repository_health' in row
        if adjusted:
            health_adjusted_ids.append(issue_id)
        health_deltas.append({
            'github_id': issue_id,
            'repo': row.get('repo'),
            'base_score': base_score,
            'post_health_score': row['match_score'],
            'delta': row['match_score'] - base_score,
            'health_applied': adjusted,
        })

    return {
        'diagnostic_status': 'complete_recorded_replay',
        'replay_sidecar_present': True,
        'replay_version': replay['replay_version'],
        'scoring_now': last_rank['scoring_now'],
        'candidate_limit': replay.get('candidate_limit'),
        'rank_invocation_count': len(replay['rank_invocations']),
        **base_summary,
        'selection': {
            'input_occurrence_count': len(enriched_occurrences),
            'decision_counts': dict(sorted(decision_counts.items())),
            'reason_counts': dict(sorted(reason_counts.items())),
            'capped_unexamined_count': decision_counts.get('not_examined_after_cap', 0),
            'admitted_by_membership': _membership_counts(
                accepted_ids, primary_only_set, secondary_only_set, both_set
            ),
            'occurrences': enriched_occurrences,
        },
        'same_pool_github_response_order': {
            'definition': (
                'Admitted candidates ordered by first appearance in the merged endpoint input '
                '(primary[:20] + secondary + primary[20:]); reflects mixed-pool concatenation order, '
                'not a joint GitHub ranking.'
            ),
            'order': accepted_ids,
            'top_five': accepted_ids[:5],
        },
        'metadata_only_counterfactual': {
            'definition': (
                'Counterfactual ordering on the same admitted pool using recorded pre-health '
                'non-cosine components and capture-time metadata weights; not a rerun of discovery or repository health.'
            ),
            'weights': dict(metadata_weights),
            'order': metadata_order,
            'top_five': metadata_order[:5],
            'rows': metadata_rows,
        },
        'recorded_semantic_base': {
            'ranking_mode': last_rank.get('ranking_mode'),
            'order': semantic_order,
            'top_five': semantic_order[:5],
            'rows': semantic_rows_summary,
        },
        'recorded_post_health': {
            'order': post_health_order,
            'top_five': post_health_order[:5],
            'health_adjusted_ids': health_adjusted_ids,
            'score_deltas': health_deltas,
        },
        'recorded_diversity_stage': {
            'diversity_applied': endpoint_order == 'diverse',
            'order': [row['github_id'] for row in final_stage],
            'top_five': [row['github_id'] for row in final_stage[:5]],
            'promoted_into_top_five': [
                issue_id for issue_id in final_ids[:5] if issue_id not in post_health_order[:5]
            ],
            'displaced_from_top_five': [
                issue_id for issue_id in post_health_order[:5] if issue_id not in final_ids[:5]
            ],
        },
        'stage_top_five_changes': {
            'github_primary_to_same_pool_github': _top_five_transition(primary_full_order, accepted_ids),
            'same_pool_github_to_metadata_only': _top_five_transition(accepted_ids, metadata_order),
            'metadata_only_to_semantic_base': _top_five_transition(metadata_order, semantic_order),
            'semantic_base_to_post_health': _top_five_transition(semantic_order, post_health_order),
            'post_health_to_final': _top_five_transition(post_health_order, final_ids),
        },
    }


def _paths_alias(output_path: Path, input_paths: list[Path]) -> bool:
    resolved_output = output_path.resolve()
    for input_path in input_paths:
        if resolved_output == input_path.resolve():
            return True
        try:
            if output_path.exists() and input_path.exists() and os.path.samefile(output_path, input_path):
                return True
        except OSError:
            continue
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='Private capture.json for a protocol v2 global live capture')
    parser.add_argument('--replay', type=Path, default=None, help='Optional private replay.json sidecar')
    parser.add_argument('--output', type=Path, default=None, help='New UTF-8 JSON file to write the diagnostic report')
    args = parser.parse_args()

    input_paths = [args.capture] + ([args.replay] if args.replay is not None else [])
    if args.output is not None:
        if not args.output.parent.is_dir():
            parser.error('Output parent directory must exist.')
        if args.output.exists() or args.output.is_symlink():
            parser.error('Output path already exists. Use a new filename to avoid overwriting artifacts.')
        if _paths_alias(args.output, input_paths):
            parser.error('Output path must not alias any input file.')

    try:
        capture_data = json.loads(args.capture.read_text(encoding='utf-8'))
        replay_data = json.loads(args.replay.read_text(encoding='utf-8')) if args.replay is not None else None
        result = diagnose_capture(capture_data, replay=replay_data)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))

    try:
        serialized = json.dumps(result, indent=2, allow_nan=False) + '\n'
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))
    if args.output is not None:
        try:
            with args.output.open('x', encoding='utf-8') as handle:
                handle.write(serialized)
        except OSError as exc:
            parser.error(str(exc))
    else:
        print(serialized, end='')


if __name__ == '__main__':
    main()
