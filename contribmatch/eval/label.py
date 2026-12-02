"""Resume human judgments with short previews, expansion, skip and session undo."""
import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

RUBRIC = ('0 irrelevant; 1 tangential/unclear; 2 relevant and plausibly achievable; '
          '3 strong fit with a clear starting point. Language alone is not qualification.')


def _safe(text):
    return re.sub(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', '', text or '')


def _save(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2), encoding='utf-8')
    os.replace(temporary, path)


def batch_questions(data, split):
    """Render the numbered unrated pairs, omitting retrieval scores and methods."""
    pairs = [(profile, item) for profile in data['profiles'] if profile['split'] == split
             for item in profile['candidates'] if item['label'] is None]
    sections = [RUBRIC, f'{len(pairs)} unrated questions. Answer in this exact order; s skips.']
    for number, (profile, item) in enumerate(pairs, 1):
        sections.append(f"\nQUESTION {number}\nProfile: {_safe(profile['skills'])}\n"
                        f"{_safe(item['title'])}\n{_safe(item['url'])}\n"
                        f"{_safe(item.get('body')) or '[No issue body supplied]'}")
    return '\n'.join(sections), pairs


def label_batch(path, split, *, rater_id='local-human', assisted=False):
    if not rater_id.strip():
        raise ValueError('Rater ID must be nonempty')
    path = Path(path)
    original = path.read_bytes()
    data = json.loads(original.decode('utf-8'))
    if not any(profile['split'] == split for profile in data['profiles']):
        raise ValueError('No profiles in requested split')
    questions, pairs = batch_questions(data, split)
    print(questions)
    if not pairs:
        print('All questions in this split are already rated; nothing changed.')
        return
    source = 'human_ai_assisted' if assisted else 'human'
    print(f'Judgment source: {source}. No ratings are saved until you confirm yes.')
    try:
        while True:
            values = []
            while len(values) < len(pairs):
                remaining = len(pairs) - len(values)
                answer = input(f'Enter {remaining} remaining ratings ({len(values)}/{len(pairs)} collected; '
                               '0-3 or s; spaces/commas or one per line; q cancels): ').strip().lower()
                if answer == 'q':
                    print('No ratings changed.')
                    return
                incoming = re.split(r'[\s,]+', answer) if answer else []
                if not incoming or any(value not in ('0','1','2','3','s') for value in incoming):
                    print('Invalid line: use only 0, 1, 2, 3 or s. This line was not added; no ratings saved.')
                    continue
                if len(incoming) > remaining:
                    print(f'Too many values: received {len(incoming)}, need {remaining}. '
                          'This line was not added; no ratings saved.')
                    continue
                values.extend(incoming)
                print(f'Collected {len(values)}/{len(pairs)} ratings; not saved yet.')
            print('\nReview question-to-rating mapping:')
            for number, ((profile, item), value) in enumerate(zip(pairs, values), 1):
                print(f"{number}: {value} | {_safe(profile['skills'])} | {_safe(item['title'])}")
            confirmation = input('Save these ratings? Type yes; edit re-enters ratings; anything else cancels: ').strip().lower()
            if confirmation == 'edit':
                continue
            if confirmation != 'yes':
                print('No ratings changed.')
                return
            if all(value == 's' for value in values):
                print('All questions skipped; no ratings changed.')
                return
            if path.read_bytes() != original:
                raise RuntimeError('Judgments changed while reviewing. Nothing saved; restart to refresh question order.')
            backup = path.with_name(f'{path.stem}.pre-batch-{uuid4().hex}.json')
            with backup.open('xb') as stream:
                stream.write(original)
            stamp = datetime.now(timezone.utc).isoformat()
            for (_, item), value in zip(pairs, values):
                if value != 's':
                    item['label'] = int(value)
                    item['judgment'] = {'source':source, 'rater_id':rater_id, 'rated_at':stamp}
            data['label_provenance'] = 'per-candidate judgment metadata; legacy labels may be unattributed'
            _save(path, data)
            print(f'Saved {sum(value != "s" for value in values)} ratings; backup: {backup}')
            print('Skipped questions remain unlabeled; rerun to resume. Keep the displayed question order with your draft answers.')
            return
    except (EOFError, KeyboardInterrupt):
        print('\nStopped. If confirmation was not completed, no ratings were changed.')


def label(path, split, *, preview_chars=900, rater_id='local-human', assisted=False):
    if preview_chars < 100 or not rater_id.strip():
        raise ValueError('Preview must be >=100 characters and rater ID must be nonempty')
    path = Path(path)
    data = json.loads(path.read_text(encoding='utf-8'))
    pairs = [(profile, item) for profile in data['profiles'] if profile['split'] == split
             for item in profile['candidates']]
    if not pairs:
        raise ValueError('No profiles in requested split')
    print(RUBRIC)
    print('0-3 saves immediately; f full frozen text; s skip; u undo last rating this session; q quit; ? rubric.')
    print('Methods, ranks and scores are hidden. Fresh means unseen skill/issue pairs, not unseen repositories.')
    history = []
    position = 0
    try:
        while position < len(pairs):
            profile, item = pairs[position]
            if item['label'] is not None:
                position += 1
                continue
            completed = sum(value['label'] is not None for _, value in pairs)
            body = _safe(item.get('body'))
            # Prefer substantive issue sections over long submission checklists.
            section = re.search(r'^#{1,6}\s+(?:Summary|Description|Reproduction Steps)[^\n]*',
                                body, re.IGNORECASE | re.MULTILINE)
            preview = body[section.start():] if section else body
            print(f"\n[{completed}/{len(pairs)} rated; item {position+1}] Profile: {_safe(profile['skills'])}")
            print(f"{_safe(item['title'])}\n{_safe(item['url'])}\n{preview[:preview_chars]}")
            if len(preview) > preview_chars or section and section.start() > 0:
                print('[Preview excerpt. f shows the full frozen issue; no network request.]')
            while True:
                answer = input('Relevance [0-3/f/s/u/q/?]: ').strip().lower()
                if answer == 'q':
                    print('Saved ratings preserved. Run the same command to resume.')
                    return
                if answer == '?':
                    print(RUBRIC)
                elif answer == 'f':
                    print(body or '[No issue body supplied]')
                elif answer == 's':
                    position += 1
                    break
                elif answer == 'u':
                    if not history:
                        print('No rating to undo in this session.')
                        continue
                    position = history.pop()
                    undone = pairs[position][1]
                    undone['label'] = None
                    undone.pop('judgment', None)
                    _save(path, data)
                    print('Previous rating removed and saved; revisiting it.')
                    break
                elif answer in ('0', '1', '2', '3'):
                    item['label'] = int(answer)
                    item['judgment'] = {'source': 'human_ai_assisted' if assisted else 'human', 'rater_id': rater_id,
                                        'rated_at': datetime.now(timezone.utc).isoformat()}
                    data['label_provenance'] = 'per-candidate judgment metadata; legacy labels may be unattributed'
                    _save(path, data)
                    history.append(position)
                    position += 1
                    break
                else:
                    print('Enter 0-3, f, s, u, q, or ?. No rating changed.')
    except (EOFError, KeyboardInterrupt):
        print('\nStopped. Every accepted rating was saved; rerun to resume.')
        return
    remaining = sum(item['label'] is None for _, item in pairs)
    print(f'{split}: {len(pairs)-remaining}/{len(pairs)} rated; {remaining} remaining.')
    if remaining:
        print('Skipped items remain unlabeled; rerun to revisit. Metrics require complete labels.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', default='data/evaluation-v1/judgments.json')
    parser.add_argument('--split', choices=['dev', 'held_out'], default='dev')
    parser.add_argument('--preview-chars', type=int, default=900)
    parser.add_argument('--rater-id', default='local-human')
    parser.add_argument('--batch', action='store_true', help='Show all unrated full questions, then enter all ratings and confirm before saving')
    parser.add_argument('--assisted', action='store_true', help='Record ratings as human_ai_assisted when AI helped judge relevance')
    args = parser.parse_args()
    if args.batch:
        label_batch(args.data, args.split, rater_id=args.rater_id, assisted=args.assisted)
    else:
        label(args.data, args.split, preview_chars=args.preview_chars, rater_id=args.rater_id, assisted=args.assisted)
