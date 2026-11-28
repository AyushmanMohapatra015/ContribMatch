"""Resume human judgments with short previews, expansion, skip and session undo."""
import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

RUBRIC = ('0 irrelevant; 1 tangential/unclear; 2 relevant and plausibly achievable; '
          '3 strong fit with a clear starting point. Language alone is not qualification.')


def _safe(text):
    return re.sub(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', '', text or '')


def _save(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2), encoding='utf-8')
    os.replace(temporary, path)


def label(path, split, *, preview_chars=900, rater_id='local-human'):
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
                    item['judgment'] = {'source': 'human', 'rater_id': rater_id,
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
    args = parser.parse_args()
    label(args.data, args.split, preview_chars=args.preview_chars, rater_id=args.rater_id)
