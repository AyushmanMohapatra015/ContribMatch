"""Summarize anonymous workshop rounds without counting timeouts as times."""
import argparse
import csv
import json
import math
import re
from pathlib import Path
from statistics import median


TOOLS = ('contribmatch', 'github')
OUTCOMES = ('selected', 'timeout', 'no_choice')
ATTEMPTS = ('yes', 'no', 'unknown')
COLUMNS = ('participant', 'tool', 'order', 'outcome', 'seconds', 'issue_url', 'first_action', 'blocker', 'attempted')
ISSUE_LINK = re.compile(
    r'https://github\.com/([a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?)/'
    r'([a-z0-9_.-]{1,100})/issues/([1-9][0-9]{0,18})/?(?:[?#]\S*)?',
    re.IGNORECASE | re.ASCII,
)


def issue_identity(value):
    match = ISSUE_LINK.fullmatch(value)
    if match is None or match[2] in ('.', '..'):
        raise ValueError('use an HTTPS github.com issue URL, not a pull request or other link.')
    return tuple(part.casefold() for part in match.groups())


def outcome_summary(records):
    selections = [record for record in records if record['outcome'] == 'selected']
    return {
        'recorded_rounds': len(records),
        'outcomes': {outcome: sum(record['outcome'] == outcome for record in records) for outcome in OUTCOMES},
        'selection_rate': len(selections) / len(records) if records else None,
        'median_seconds_among_selections': median(record['seconds'] for record in selections) if selections else None,
        'rounds_with_recorded_blocker': sum(record['has_blocker'] for record in records),
    }


def read_rounds(source):
    participants = {}
    with source.open(encoding='utf-8-sig', newline='') as handle:
        rows = csv.DictReader(handle)
        if tuple(rows.fieldnames or ()) != COLUMNS:
            raise ValueError('The CSV header must match the workshop template.')
        for row in rows:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f'Line {rows.line_num}: fill each column or leave its field blank.')
            row = {key: value.strip() for key, value in row.items()}
            participant, tool = row['participant'], row['tool']
            order, outcome, attempted = row['order'], row['outcome'], row['attempted']
            prefix = f'Line {rows.line_num}'
            if not participant or tool not in TOOLS or order not in ('1', '2') or outcome not in OUTCOMES:
                raise ValueError(f'{prefix}: enter a participant code and valid tool, order, and outcome.')
            attempts = participants.setdefault(participant, {})
            if tool in attempts or any(record['order'] == order for record in attempts.values()):
                raise ValueError(f'{prefix}: each participant needs distinct tools and round numbers.')
            seconds = None
            identity = None
            if outcome == 'selected':
                try:
                    seconds = float(row['seconds'])
                except ValueError:
                    raise ValueError(f'{prefix}: enter the time in seconds for a selected issue.') from None
                if not math.isfinite(seconds) or seconds <= 0 or not row['issue_url'] or not row['first_action']:
                    raise ValueError(f'{prefix}: a selected issue needs a positive time, URL, and first action.')
                if attempted not in ATTEMPTS:
                    raise ValueError(f'{prefix}: set attempted to yes, no, or unknown.')
                try:
                    identity = issue_identity(row['issue_url'])
                except ValueError as exc:
                    raise ValueError(f'{prefix}: {exc}') from None
                if any(record['issue_identity'] == identity for record in attempts.values()):
                    raise ValueError(f'{prefix}: choose a different issue in each tool round; the same issue was recorded twice.')
            elif row['seconds'] or row['issue_url'] or row['first_action'] or attempted:
                raise ValueError(f'{prefix}: leave selection and follow-up fields blank for an unsuccessful round.')
            attempts[tool] = dict(order=order, outcome=outcome, seconds=seconds, attempted=attempted,
                                  issue_identity=identity, has_blocker=bool(row['blocker']))
    if not participants:
        raise ValueError('No workshop rounds were recorded.')
    return participants


def summarize(participants):
    results = {}
    for tool in TOOLS:
        records = [rounds[tool] for rounds in participants.values() if tool in rounds]
        selections = [record for record in records if record['outcome'] == 'selected']
        results[tool] = {
            **outcome_summary(records),
            'first_rounds': sum(record['order'] == '1' for record in records),
            'missing_rounds': len(participants) - len(records),
            'by_order': {order: outcome_summary([record for record in records if record['order'] == order])
                         for order in ('1', '2')},
            'follow_up_among_selections': {value: sum(record['attempted'] == value for record in selections)
                                           for value in ATTEMPTS},
        }

    paired = [rounds for rounds in participants.values() if len(rounds) == 2]
    differences = [rounds['contribmatch']['seconds'] - rounds['github']['seconds'] for rounds in paired
                   if all(record['outcome'] == 'selected' for record in rounds.values())]
    paired_outcomes = {key: 0 for key in ('both_selected', 'contribmatch_only', 'github_only', 'neither_selected')}
    for rounds in paired:
        selected = {tool for tool in TOOLS if rounds[tool]['outcome'] == 'selected'}
        key = ('both_selected' if len(selected) == 2 else 'neither_selected' if not selected
               else next(iter(selected)) + '_only')
        paired_outcomes[key] += 1
    return {
        'participants': len(participants),
        'participants_with_both_rounds_recorded': len(paired),
        'participants_who_selected_with_both_tools': len(differences),
        'paired_selection_outcomes': paired_outcomes,
        'median_paired_seconds_contribmatch_minus_github': median(differences) if differences else None,
        'tools': results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rounds', type=Path, help='Workshop rounds CSV')
    args = parser.parse_args()
    try:
        participants = read_rounds(args.rounds)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f'Cannot summarize workshop: {exc}\n')
    print(json.dumps(summarize(participants), indent=2))


if __name__ == '__main__':
    main()
