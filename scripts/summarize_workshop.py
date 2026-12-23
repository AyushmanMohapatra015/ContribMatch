"""Summarize anonymous workshop rounds without counting timeouts as times."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median


TOOLS = ('contribmatch', 'github')
OUTCOMES = ('selected', 'timeout', 'no_choice')
ATTEMPTS = ('yes', 'no', 'unknown')
COLUMNS = ('participant', 'tool', 'order', 'outcome', 'seconds', 'issue_url', 'first_action', 'blocker', 'attempted')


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
            if outcome == 'selected':
                try:
                    seconds = float(row['seconds'])
                except ValueError:
                    raise ValueError(f'{prefix}: enter the time in seconds for a selected issue.') from None
                if not math.isfinite(seconds) or seconds <= 0 or not row['issue_url'] or not row['first_action']:
                    raise ValueError(f'{prefix}: a selected issue needs a positive time, URL, and first action.')
                if attempted not in ATTEMPTS:
                    raise ValueError(f'{prefix}: set attempted to yes, no, or unknown.')
            elif row['seconds'] or row['issue_url'] or row['first_action'] or attempted:
                raise ValueError(f'{prefix}: leave selection and follow-up fields blank for an unsuccessful round.')
            attempts[tool] = dict(order=order, outcome=outcome, seconds=seconds, attempted=attempted)
    if not participants:
        raise ValueError('No workshop rounds were recorded.')
    return participants


def summarize(participants):
    results = {}
    for tool in TOOLS:
        records = [rounds[tool] for rounds in participants.values() if tool in rounds]
        selections = [record for record in records if record['outcome'] == 'selected']
        results[tool] = {
            'first_rounds': sum(record['order'] == '1' for record in records),
            'missing_rounds': len(participants) - len(records),
            'outcomes': {outcome: sum(record['outcome'] == outcome for record in records) for outcome in OUTCOMES},
            'median_seconds_among_selections': median(record['seconds'] for record in selections) if selections else None,
            'follow_up_among_selections': {value: sum(record['attempted'] == value for record in selections)
                                           for value in ATTEMPTS},
        }

    paired = [rounds for rounds in participants.values() if len(rounds) == 2]
    differences = [rounds['contribmatch']['seconds'] - rounds['github']['seconds'] for rounds in paired
                   if all(record['outcome'] == 'selected' for record in rounds.values())]
    return {
        'participants': len(participants),
        'participants_with_both_rounds_recorded': len(paired),
        'participants_who_selected_with_both_tools': len(differences),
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
