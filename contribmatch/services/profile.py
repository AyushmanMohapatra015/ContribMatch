"""Public-repository signals and manual skills, without inferring expertise."""
import json
from collections import Counter
from datetime import datetime, timezone

import sqlite_vec

from contribmatch.services.embeddings import normalize


async def github_signals(client, username):
    user = await client.get_user(username)
    repos = await client.get_user_repos(username, limit=50)
    owned = [repo for repo in repos if not repo.get('fork')]
    counts = Counter(repo['language'] for repo in owned if repo.get('language'))
    total = sum(counts.values()) or 1
    return {'github_username': user['login'], 'display_name': user.get('name') or user['login'],
            'languages': {key: count/total for key, count in sorted(counts.items())},
            'topics': sorted({topic for repo in owned for topic in repo.get('topics', [])})}


def save_profile(db, encoder, *, signals=None, manual_skills=None, experience_level='intermediate',
                 owner_session_id=None):
    signals = signals or {'github_username': None, 'display_name': None, 'languages': {}, 'topics': []}
    summary = (f"{experience_level} developer. Public repository languages: "
               + ', '.join(signals['languages']) + '. Topics: ' + ', '.join(signals['topics'])
               + '. Stated skills: ' + (manual_skills or ''))
    vector = None if encoder is None else sqlite_vec.serialize_float32(normalize(encoder.encode([summary])[0]))
    now = datetime.now(timezone.utc).isoformat()
    with db:
        target = ('(owner_session_id,github_username)' if owner_session_id is not None else
                  '(github_username) WHERE owner_session_id IS NULL')
        row = db.execute(f'''INSERT INTO developer_profiles
          (github_username,display_name,languages,topics,experience_level,manual_skills,profile_summary,created_at,updated_at,owner_session_id)
          VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT{target} DO UPDATE SET
          display_name=excluded.display_name,languages=excluded.languages,topics=excluded.topics,
          experience_level=excluded.experience_level,manual_skills=excluded.manual_skills,
          profile_summary=excluded.profile_summary,updated_at=excluded.updated_at RETURNING id''',
          (signals['github_username'], signals['display_name'], json.dumps(signals['languages']),
           json.dumps(signals['topics']), experience_level, manual_skills, summary, now, now,owner_session_id)).fetchone()
        profile_id = row[0]
        if vector is not None:
            db.execute('DELETE FROM profile_vectors WHERE rowid=?', (profile_id,))
            db.execute('INSERT INTO profile_vectors(rowid,embedding) VALUES(?,?)', (profile_id, vector))
            db.execute('''INSERT INTO profile_embeddings(profile_id,model_name,embedded_text,created_at)
              VALUES(?,?,?,?) ON CONFLICT(profile_id) DO UPDATE SET model_name=excluded.model_name,
              embedded_text=excluded.embedded_text,created_at=excluded.created_at''',
              (profile_id, encoder.model_name, summary, now))
    return get_profile(db, profile_id)


def get_profile(db, profile_id, *, owner_session_id=None):
    # Unscoped calls are trusted local CLI/evaluation operations, never HTTP access.
    row = db.execute('SELECT * FROM developer_profiles WHERE id=?'
                     + (' AND owner_session_id=?' if owner_session_id is not None else ''),
                     (profile_id,owner_session_id) if owner_session_id is not None else (profile_id,)).fetchone()
    if row is None:
        raise LookupError('Profile not found')
    result = dict(row)
    result['languages'] = json.loads(result['languages'] or '{}')
    result['topics'] = json.loads(result['topics'] or '[]')
    return result
