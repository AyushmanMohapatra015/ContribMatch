"""Rank a bounded public search result locally, without importing it."""
import math
import re
from collections import Counter
from datetime import datetime, timezone

from contribmatch.services.embeddings import normalize
from contribmatch.services.difficulty import assess_difficulty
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
HEURISTIC_WEIGHTS = {key: weight / (1 - SCORE_WEIGHTS['cosine']) for key, weight in SCORE_WEIGHTS.items()
                     if key != 'cosine'}
CANDIDATE_LIMIT = 30
FIRST_CHOICES = 5
FIRST_CHOICES_PER_REPOSITORY = 2
MAX_DIVERSITY_SCORE_GAP = .05
MIRROR_SNIPPET_RE = re.compile(r'mirrored from https://github\.com/[^/]+/[^/]+/issues/\d+', re.I)


def tokens(text):
    text = re.sub(r'\bspring[ -]boot\b', 'springboot', text.lower())
    text = re.sub(r'\bnode-js\b', 'nodejs', text)
    words = re.findall(r'[\w+#]+(?:\.[\w+#]+)*', text)
    return [ALIASES.get(word, word) for word in words]


def _topic_query(topic):
    return {'nextjs': 'next.js', 'nodejs': 'node.js', 'expressjs': 'express.js',
            'springboot': '"spring boot"'}.get(topic, topic)


def learning_terms(value, language):
    words = tokens(value)
    if len(words) != 1 or words[0] not in (TOPICS | LANGUAGES.keys()):
        raise ValueError('Choose a supported language or topic to learn, such as Rust, React, or testing.')
    target = words[0]
    if target in LANGUAGES:
        if language and tokens(language) != [target]:
            raise ValueError('The language filter must match the language you want to learn.')
        return target, LANGUAGES[target], ''
    return target, language, _topic_query(target)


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
    return language, _topic_query(topic)


def secondary_language(profile, primary, explicit_language):
    if explicit_language:
        return ''
    return next((LANGUAGES[word] for word in tokens(profile['manual_skills'] or '')
                 if word in LANGUAGES and LANGUAGES[word] != primary), '')


def diversify_top_repositories(ranked):
    """Promote close-scoring alternatives so one repository does not fill the first choices."""
    remaining = list(ranked)
    top = []
    counts = Counter()
    for _ in range(min(FIRST_CHOICES, len(remaining))):
        best = remaining[0]
        position = 0
        if counts[best['repo'].casefold()] >= FIRST_CHOICES_PER_REPOSITORY:
            minimum = best['match_score'] - MAX_DIVERSITY_SCORE_GAP
            for index, alternative in enumerate(remaining[1:], start=1):
                if alternative['match_score'] < minimum:
                    break
                if counts[alternative['repo'].casefold()] < FIRST_CHOICES_PER_REPOSITORY:
                    position = index
                    break
        selected = remaining.pop(position)
        top.append(selected)
        counts[selected['repo'].casefold()] += 1
    return top + remaining


def _semantic_scores(encoder, summary, texts):
    vectors = encoder.encode([summary, *texts])
    if len(vectors) != len(texts) + 1:
        raise ValueError('Encoder returned the wrong number of vectors')
    user = normalize(vectors[0])
    return [max(0, min(1, sum(a*b for a, b in zip(user, normalize(vector))))) for vector in vectors[1:]]


def select_public_candidates(items, *, limit=CANDIDATE_LIMIT, record_unexamined=True):
    """Select eligible candidates up to `limit` and return an independent per-occurrence trace."""
    candidates = []
    trace = []
    seen = set()
    seen_ids = set()
    capped = limit <= 0
    for position, item in enumerate(items):
        raw_url = item['html_url']
        issue_id = item['github_id']
        if capped:
            if not record_unexamined:
                break
            trace.append({
                'input_position': position,
                'github_id': issue_id,
                'html_url': raw_url,
                'decision': 'not_examined_after_cap',
                'reason': 'not_examined_after_cap',
                'accepted_rank': None,
            })
            continue
        url = raw_url.lower()
        if url in seen and issue_id in seen_ids:
            reason = 'duplicate_url_and_id'
        elif url in seen:
            reason = 'duplicate_url'
        elif issue_id in seen_ids:
            reason = 'duplicate_id'
        elif is_meta_issue(item['title']):
            reason = 'meta_title'
        elif MIRROR_SNIPPET_RE.match(item['snippet']):
            reason = 'mirror_snippet'
        else:
            reason = None
        if reason is not None:
            trace.append({
                'input_position': position,
                'github_id': issue_id,
                'html_url': raw_url,
                'decision': 'excluded',
                'reason': reason,
                'accepted_rank': None,
            })
            continue
        seen.add(url)
        seen_ids.add(issue_id)
        candidates.append(item)
        trace.append({
            'input_position': position,
            'github_id': issue_id,
            'html_url': raw_url,
            'decision': 'accepted',
            'reason': 'accepted',
            'accepted_rank': len(candidates),
        })
        if len(candidates) == limit:
            capped = True
            if not record_unexamined:
                break
    return candidates, trace


def rank_public(profile, items, encoder, language, now=None, *, learning_target='', allow_heuristic_fallback=False):
    now = now or datetime.now(timezone.utc)
    candidates, _ = select_public_candidates(items, record_unexamined=False)
    if not candidates:
        return []
    texts = [' '.join([i['title'], *i['labels'], i['snippet']])[:1200] for i in candidates]
    summary = profile['profile_summary']
    experience = profile['experience_level']
    skills = set(tokens(profile['manual_skills'] or '')) & (TOPICS | LANGUAGES.keys())
    skills.update(ALIASES.get(s.lower(), s.lower()) for s in [*profile['languages'], *profile['topics']])
    if learning_target:
        summary = f'First open-source contribution to practice {LANGUAGES.get(learning_target, learning_target)}.'
        experience = 'beginner'
        skills = {learning_target}
    try:
        similarities = _semantic_scores(encoder, summary, texts)
    except (OSError, ValueError, RuntimeError):
        if not allow_heuristic_fallback:
            raise
        similarities = None
    weights = HEURISTIC_WEIGHTS if similarities is None else SCORE_WEIGHTS
    ranked = []
    for index, (item, text) in enumerate(zip(candidates, texts, strict=True)):
        matches = sorted(skills.intersection(tokens(text)))
        difficulty, difficulty_fit, difficulty_evidence = assess_difficulty(item['labels'], experience)
        try:
            updated = datetime.fromisoformat(item['updated_at'].replace('Z', '+00:00'))
            age = max(0, (now - updated).total_seconds()/86400)
            recency = math.exp(-math.log(2)*age/30)
        except (KeyError, AttributeError, ValueError, TypeError):
            recency = 0
        components = dict(skill_overlap=min(1, len(matches)/max(1, min(len(skills), 3))),
                          difficulty_match=difficulty_fit,
                          recency=recency,
                          engagement=(.5 + .1*min(item['comments_count'], 5))/(1+item['assignee_count']))
        if similarities is not None:
            components['cosine'] = similarities[index]
        evidence = ['Issue mentions ' + ', '.join(matches[:5]) + '.' if matches else
                    'No exact skill found in the title, labels or excerpt. Review the description for fit.',
                    difficulty_evidence]
        if similarities is None:
            evidence.append('Semantic matching is unavailable. This ranking uses issue text and metadata.')
        if item['assignee_count']:
            evidence.append('Already assigned. Ask before joining.')
        ranked.append(dict(item, language=item.get('language', language), difficulty=difficulty,
                           explanation=' '.join(evidence), score_components=components,
                           score_weights=weights,
                           match_score=sum(components[k]*w for k, w in weights.items())))
    return sorted(ranked, key=lambda i: (-i['match_score'], i['github_id']))
