"""Summarize independent reviewer CSVs for a mixed-language live capture."""

import argparse
import csv
import json
from itertools import combinations
from pathlib import Path


def read_answers(path, review_order):
    columns = {'reviewer_id', 'question', 'relevance', 'feasible_first_step', 'action_or_blocker'}
    answers = {}
    reviewers = set()
    seen = set()
    with path.open(newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        if not columns <= set(reader.fieldnames or []):
            raise ValueError(f'{path.name} is missing required answer columns.')
        for row in reader:
            try:
                if None in row:
                    raise ValueError
                question = int(row['question'])
                if not 1 <= question <= len(review_order) or question in seen:
                    raise ValueError
                seen.add(question)
                relevance = row['relevance'].strip()
                step = row['feasible_first_step'].strip().lower()
                if not relevance and not step:
                    continue
                reviewer = row['reviewer_id'].strip()
                note = row['action_or_blocker'].strip()
                if (not reviewer or relevance not in {'0', '1', '2', '?'}
                        or step not in {'yes', 'no', '?'} or (step != '?' and not note)):
                    raise ValueError
            except (AttributeError, TypeError, ValueError):
                raise ValueError(f'{path.name}, line {reader.line_num} has an invalid answer.') from None
            reviewers.add(reviewer.casefold())
            answers[review_order[question - 1]] = {
                'relevance': relevance, 'feasible_first_step': step,
                'action_or_blocker': note,
                'evidence_or_state_change': (row.get('evidence_or_state_change') or '').strip(),
            }
    if len(reviewers) != 1:
        raise ValueError(f'{path.name} must contain answers from exactly one reviewer.')
    return reviewers.pop(), answers


def summarize(ids, answers):
    rows = [answers[issue_id] for issue_id in ids if issue_id in answers]
    return {
        'issues': len(ids),
        'missing': len(ids) - len(rows),
        'clear_fit': sum(row['relevance'] == '2' for row in rows),
        'uncertain_fit': sum(row['relevance'] == '?' for row in rows),
        'feasible_first_step': sum(row['feasible_first_step'] == 'yes' for row in rows),
        'uncertain_first_step': sum(row['feasible_first_step'] == '?' for row in rows),
        'clear_fit_with_feasible_first_step': sum(
            row['relevance'] == '2' and row['feasible_first_step'] == 'yes' for row in rows
        ),
        'clear_fit_without_feasible_first_step': sum(
            row['relevance'] == '2' and row['feasible_first_step'] == 'no' for row in rows
        ),
    }


def report(capture, sheets):
    if capture.get('kind') != 'global_live_mixed_language' or capture.get('protocol_version') != 1:
        raise ValueError('Expected a version 1 mixed-language live capture.')
    review_order = capture['review_order']
    ranked_ids = [item['github_id'] for item in capture['endpoint']['recommendations']]
    groups_to_validate = {
        'review_order': review_order,
        'ranked issues': ranked_ids,
        'GitHub baseline': capture['github_primary_top_five'],
        'secondary issues': capture['secondary_only_ids'],
    }
    for name, ids in groups_to_validate.items():
        if (not isinstance(ids, list) or any(type(issue_id) is not int or issue_id <= 0 for issue_id in ids)
                or len(ids) != len(set(ids))):
            raise ValueError(f'Invalid or duplicate IDs in {name}.')
        if not set(ids) <= set(review_order):
            raise ValueError(f'{name} contains an issue absent from the review packet.')
    if not review_order:
        raise ValueError('The capture has no review questions.')
    ranks = {issue_id: rank for rank, issue_id in enumerate(ranked_ids, start=1)}
    groups = {
        'all_captured_issues': review_order,
        'github_primary_top_five': capture['github_primary_top_five'],
        'contribmatch_top_five': ranked_ids[:5],
        'rust_query_only': capture['secondary_only_ids'],
    }
    reviewers = {}
    for path in sheets:
        reviewer, answers = read_answers(path, review_order)
        if reviewer in reviewers:
            raise ValueError(f'Duplicate reviewer ID in {path.name}.')
        reviewers[reviewer] = answers
    if not reviewers:
        raise ValueError('At least one reviewer sheet is required.')
    questions = {issue_id: number for number, issue_id in enumerate(review_order, start=1)}
    comparisons = []
    for left, right in combinations(reviewers, 2):
        shared = [issue_id for issue_id in review_order
                  if issue_id in reviewers[left] and issue_id in reviewers[right]]
        disagreements = []
        for issue_id in shared:
            fields = [field for field in ('relevance', 'feasible_first_step')
                      if reviewers[left][issue_id][field] != reviewers[right][issue_id][field]]
            if fields:
                disagreements.append({'question': questions[issue_id], 'github_id': issue_id, 'fields': fields})
        comparisons.append({
            'reviewers': [left, right], 'jointly_answered': len(shared),
            'not_jointly_answered': len(review_order) - len(shared),
            'disagreements': disagreements,
        })
    return {
        'captured_at': capture['captured_at'],
        'reviewer_count': len(reviewers),
        'all_reviewers_complete': all(len(answers) == len(review_order) for answers in reviewers.values()),
        'reviewer_comparisons': comparisons,
        'by_reviewer': {
            reviewer: {group: summarize(ids, answers) for group, ids in groups.items()}
            for reviewer, answers in reviewers.items()
        },
        'issues': [
            {'question': questions[issue_id], 'github_id': issue_id, 'contribmatch_rank': ranks.get(issue_id),
             'ratings': {reviewer: answers[issue_id] for reviewer, answers in reviewers.items()
                         if issue_id in answers}}
            for issue_id in review_order
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='Private capture.json for this review packet')
    parser.add_argument('sheets', type=Path, nargs='+', help='Completed CSV copy from each independent reviewer')
    args = parser.parse_args()
    try:
        result = report(json.loads(args.capture.read_text(encoding='utf-8')), args.sheets)
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
