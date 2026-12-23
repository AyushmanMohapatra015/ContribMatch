"""Rank a bounded public search result locally, without importing it."""
import math
import re
from datetime import datetime, timezone

from contribmatch.services.embeddings import normalize
from contribmatch.services.recommend import SCORE_WEIGHTS, is_meta_issue


# Only fixed vocabulary may leave the server automatically.
LANGUAGES = {name.lower(): name for name in (
    'Python JavaScript TypeScript Rust Go Java Kotlin Swift Ruby PHP C++ C# Dart Scala Lua '
    'Elixir Haskell Julia Racket Solidity HTML CSS Shell C').split()}
TOPICS = set('pytest fastapi flask django react vue angular docker kubernetes pandas numpy '
             'documentation accessibility testing frontend backend nodejs graphql android linux '
             'nextjs expressjs svelte vite springboot tensorflow pytorch mongodb postgresql redis '
             'sqlite flutter tailwindcss jest webpack'.split())
ALIASES = {
    'js': 'javascript', 'ts': 'typescript', 'golang': 'go', 'csharp': 'c#', 'cpp': 'c++',
    'node.js': 'nodejs', 'node-js': 'nodejs', 'react.js': 'react', 'reactjs': 'react',
    'vue.js': 'vue', 'vuejs': 'vue', 'next.js': 'nextjs', 'express.js': 'expressjs',
    'postgres': 'postgresql', 'k8s': 'kubernetes', 'tailwind': 'tailwindcss',
    'spring-boot': 'springboot', 'python3': 'python',
}


def tokens(text):
    text = re.sub(r'\bspring[ -]boot\b', 'springboot', text.lower())
    text = re.sub(r'\bnode-js\b', 'nodejs', text)
    words = re.findall(r'[\w+#]+(?:\.[\w+#]+)*', text)
    return [ALIASES.get(word, word) for word in words]


def discovery_terms(profile, language, good_first):
    words = tokens(profile['manual_skills'] or '')
    languages = sorted(profile['languages'], key=profile['languages'].get, reverse=True)
    if not language:
        language = next((LANGUAGES[w] for w in words + [s.lower() for s in languages]
                         if w in LANGUAGES), '')
    public_topics = [ALIASES.get(t.lower(), t.lower()) for t in profile['topics']]
    topic = next((w for w in words + public_topics if w in TOPICS), '')
    if not language and not topic and not good_first:
        topic = 'label:"good first issue"' if profile['experience_level'] == 'beginner' else 'label:"help wanted"'
    query = {'nextjs': 'next.js', 'nodejs': 'node.js', 'expressjs': 'express.js',
             'springboot': '"spring boot"'}.get(topic, topic)
    return language, query


def rank_public(profile, items, encoder, language, now=None):
    now = now or datetime.now(timezone.utc)
    candidates = []
    seen = set()
    for item in items:
        url = item['html_url'].lower()
        if url in seen or is_meta_issue(item['title']):
            continue
        if re.match(r'mirrored from https://github\.com/[^/]+/[^/]+/issues/\d+', item['snippet'], re.I):
            continue
        seen.add(url)
        candidates.append(item)
    if not candidates:
        return []
    texts = [' '.join([i['title'], *i['labels'], i['snippet']])[:1200] for i in candidates]
    vectors = encoder.encode([profile['profile_summary'], *texts])
    user = normalize(vectors[0])
    skills = set(tokens(profile['manual_skills'] or '')) & (TOPICS | LANGUAGES.keys())
    skills.update(ALIASES.get(s.lower(), s.lower()) for s in [*profile['languages'], *profile['topics']])
    ranked = []
    for item, text, vector in zip(candidates, texts, vectors[1:], strict=True):
        similarity = sum(a*b for a, b in zip(user, normalize(vector)))
        matches = sorted(skills.intersection(tokens(text)))
        easy = any(label.lower() == 'good first issue' for label in item['labels'])
        beginner = profile['experience_level'] == 'beginner'
        try:
            updated = datetime.fromisoformat(item['updated_at'].replace('Z', '+00:00'))
            age = max(0, (now - updated).total_seconds()/86400)
            recency = math.exp(-math.log(2)*age/30)
        except (KeyError, AttributeError, ValueError, TypeError):
            recency = 0
        components = dict(cosine=max(0, min(1, similarity)),
                          skill_overlap=min(1, len(matches)/max(1, min(len(skills), 3))),
                          difficulty_match=(1 if beginner else .7) if easy else .5,
                          recency=recency,
                          engagement=(.5 + .1*min(item['comments_count'], 5))/(1+item['assignee_count']))
        evidence = ['Issue mentions ' + ', '.join(matches[:5]) + '.' if matches else
                    'No exact skill found in the title, labels or excerpt. Review the description for fit.',
                    'Labeled good first issue.' if easy else 'Difficulty unknown.']
        if item['assignee_count']:
            evidence.append('Already assigned. Ask before joining.')
        ranked.append(dict(item, language=language, difficulty='beginner' if easy else 'unknown',
                           explanation=' '.join(evidence), score_components=components,
                           score_weights=SCORE_WEIGHTS,
                           match_score=sum(components[k]*w for k, w in SCORE_WEIGHTS.items())))
    return sorted(ranked, key=lambda i: (-i['match_score'], i['github_id']))
