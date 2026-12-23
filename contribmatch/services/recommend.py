"""Transparent heuristic reranking; scores are not success probabilities."""
import json
import math
import re
import struct
from datetime import datetime, timezone

from contribmatch.services.profile import get_profile
from contribmatch.services.search import SearchService
from contribmatch.services.filters import IssueFilters

SCORE_WEIGHTS = {'cosine': .45, 'skill_overlap': .25, 'difficulty_match': .15,
                 'recency': .10, 'engagement': .05}


def is_meta_issue(title):
    """Conservative title-only policy; do not exclude actionable roadmap work."""
    normalized = re.sub(r'^[^\w]+', '', title.lower()).strip(' []:!')
    return normalized in {'roadmap', 'project roadmap', 'release tracking', 'release checklist'}


def recommend(db, encoder, profile_id, limit=10, now=None, *, candidate_ids=None,
              record_history=True, exclude_meta=True, owner_session_id=None, filters=None, offset=0):
    filters = filters or IssueFilters()
    now = now or datetime.now(timezone.utc)
    predicate, filter_params = filters.sql(now)
    profile = get_profile(db, profile_id,owner_session_id=owner_session_id)
    stored = db.execute('''SELECT v.embedding,e.model_name FROM profile_vectors v
      JOIN profile_embeddings e ON e.profile_id=v.rowid WHERE v.rowid=?''', (profile_id,)).fetchone()
    if stored is None or stored['model_name'] != encoder.model_name:
        raise ValueError('Profile embedding missing or incompatible; recreate profile')
    blob = stored['embedding']

    class ProfileEncoder:
        model_name = encoder.model_name

        def encode(self, texts):
            return [struct.unpack('<384f', blob)]

    if candidate_ids is None:
        # Retrieve the full small index so policy exclusions cannot consume top-50 slots.
        count = db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0]
        k = min(max(count,50),1000)
        candidates = SearchService(db, ProfileEncoder()).search(profile['profile_summary'][:2000],
                                                              limit=k, candidate_k=k, filters=filters, now=now)
        if exclude_meta:
            candidates = [item for item in candidates if not is_meta_issue(item['title'])]
        candidate_ids = [item['id'] for item in candidates[:50]]
    else:
        candidate_ids = list(candidate_ids)

    rows = db.execute('''SELECT i.id,i.title,i.html_url,i.number,i.labels,i.indexed_at,
      i.updated_at,i.assignees,i.comments_count,r.language,r.full_name,
      vec_distance_cosine(:profile_vector,v.embedding) AS cosine_distance
      FROM json_each(:candidate_ids) AS candidate
      CROSS JOIN issues i ON i.id=candidate.value
      JOIN repositories r ON r.id=i.repo_id JOIN issue_vectors v ON v.rowid=i.id
      WHERE ''' + predicate, dict(filter_params, candidate_ids=json.dumps(candidate_ids),
                                  profile_vector=blob))
    skills = {value.lower() for value in profile['languages']}
    skills.update(re.findall(r'[\w+#.-]+', (profile['manual_skills'] or '').lower()))
    results = []
    for row in rows:
        if exclude_meta and is_meta_issue(row['title']):
            continue
        cosine = 1 - row['cosine_distance']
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
        score = sum(components[key]*weight for key, weight in SCORE_WEIGHTS.items())
        title_terms = {term.rstrip('.') for term in re.findall(r'[\w+#.-]+', row['title'].lower())}
        title_matches = sorted(skills & title_terms)
        evidence = []
        if title_matches:
            evidence.append(f"Your skills mentioned in the title: {', '.join(title_matches)}.")
        if skills & requirements:
            evidence.append(f"Matching language or labels: {', '.join(sorted(skills & requirements))}.")
        if not evidence:
            evidence.append('No exact skill match in the title, repository language or labels. Review the issue description for fit.')
        evidence.append('The project labels this a good first issue. Check the setup instructions before starting.'
                        if easy else 'Difficulty is unknown. Check the expected change and ask about prerequisites.')
        results.append({'issue_id': row['id'], 'repo': row['full_name'], 'number': row['number'],
                        'title': row['title'], 'html_url': row['html_url'], 'labels': labels,
                        'indexed_at': row['indexed_at'],
                        'updated_at': row['updated_at'],
                        'language': row['language'],
                        'freshness_bucket': 'active' if age <= 30 else 'quiet' if age <= 90 else 'stale',
                        'assignee_count': len(assigned),
                        'comments_count': row['comments_count'] or 0,
                        'match_score': score, 'score_components': components,
                        'score_weights': dict(SCORE_WEIGHTS), 'difficulty': difficulty,
                        'estimated_effort': None,
                        'explanation': ' '.join(evidence)})
    results.sort(key=lambda item: (-item['match_score'], item['issue_id']))
    ranked = [dict(item, rank=rank) for rank,item in enumerate(results[offset:offset+limit],offset+1)]
    generated = now.isoformat()
    if record_history:
        with db:
            for item in ranked:
                db.execute('''INSERT INTO recommendations(profile_id,issue_id,score,rank,explanation,created_at)
                  VALUES(?,?,?,?,?,?)''', (profile_id,item['issue_id'],item['match_score'],item['rank'],item['explanation'],generated))
    return {'profile': profile, 'recommendations': ranked, 'generated_at': generated,
            'offset': offset, 'has_more': offset+limit < len(results)}
