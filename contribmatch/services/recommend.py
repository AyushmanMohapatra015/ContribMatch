"""Transparent heuristic reranking; scores are not success probabilities."""
import json
import math
import re
import struct
from datetime import datetime, timezone

from contribmatch.services.profile import get_profile
from contribmatch.services.search import SearchService


def recommend(db, encoder, profile_id, limit=10, now=None):
    profile = get_profile(db, profile_id)
    stored = db.execute('''SELECT v.embedding,e.model_name FROM profile_vectors v
      JOIN profile_embeddings e ON e.profile_id=v.rowid WHERE v.rowid=?''', (profile_id,)).fetchone()
    if stored is None or stored['model_name'] != encoder.model_name:
        raise ValueError('Profile embedding missing or incompatible; recreate profile')
    blob = stored['embedding']

    class ProfileEncoder:
        model_name = encoder.model_name

        def encode(self, texts):
            return [struct.unpack('<384f', blob)]

    candidates = SearchService(db, ProfileEncoder()).search(profile['profile_summary'][:2000],
                                                          limit=50, candidate_k=50)
    now = now or datetime.now(timezone.utc)
    skills = {value.lower() for value in profile['languages']}
    skills.update(re.findall(r'[\w+#.-]+', (profile['manual_skills'] or '').lower()))
    results = []
    for candidate in candidates:
        row = db.execute('''SELECT i.*,r.language,v.embedding FROM issues i
          JOIN repositories r ON r.id=i.repo_id JOIN issue_vectors v ON v.rowid=i.id
          WHERE i.id=? AND i.state='open' AND i.is_pull_request=0''', (candidate['id'],)).fetchone()
        if row is None:
            continue
        cosine = 1 - db.execute('SELECT vec_distance_cosine(?,?)', (blob, row['embedding'])).fetchone()[0]
        labels = json.loads(row['labels'] or '[]')
        requirements = {label.lower() for label in labels}
        if row['language']:
            requirements.add(row['language'].lower())
        overlap = len(skills & requirements) / len(skills | requirements) if skills | requirements else 0
        easy = any(label.lower() == 'good first issue' for label in labels)
        difficulty = 'beginner' if easy else 'unknown'
        difficulty_score = (1.0 if profile['experience_level'] == 'beginner' else 0.7) if easy else 0.5
        updated = datetime.fromisoformat(row['updated_at'].replace('Z', '+00:00'))
        age = max(0, (now-updated).total_seconds()/86400)
        recency = math.exp(-math.log(2)*age/30)
        assigned = json.loads(row['assignees'] or '[]')
        engagement = (0.5 + 0.5*min(row['comments_count'] or 0, 5)/5)/(1+len(assigned))
        components = {'cosine': max(0.0, min(1.0, cosine)), 'skill_overlap': overlap,
                      'difficulty_match': difficulty_score, 'recency': recency, 'engagement': engagement}
        score = sum(components[key]*weight for key, weight in zip(components, (.45,.25,.15,.10,.05)))
        results.append({'issue_id': row['id'], 'repo': candidate['repository'], 'number': row['number'],
                        'title': row['title'], 'html_url': row['html_url'], 'labels': labels,
                        'indexed_at': row['indexed_at'],
                        'match_score': score, 'score_components': components, 'difficulty': difficulty,
                        'estimated_effort': None,
                        'explanation': f"Repository language: {row['language'] or 'unknown'}. "
                        f"Explicit overlapping skills/labels: {', '.join(sorted(skills & requirements)) or 'none'}. "
                        'Ranking also uses semantic similarity, label-based difficulty, recency and availability.'})
    results.sort(key=lambda item: (-item['match_score'], item['issue_id']))
    ranked = [dict(item, rank=rank) for rank,item in enumerate(results[:limit],1)]
    generated = now.isoformat()
    with db:
        for item in ranked:
            db.execute('''INSERT INTO recommendations(profile_id,issue_id,score,rank,explanation,created_at)
              VALUES(?,?,?,?,?,?)''', (profile_id,item['issue_id'],item['match_score'],item['rank'],item['explanation'],generated))
    return {'profile': profile, 'recommendations': ranked, 'generated_at': generated}
