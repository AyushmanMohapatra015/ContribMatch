"""Interpret explicit repository labels as evidence about issue difficulty."""

import re


LEVELS = {
    'good first issue': 'beginner', 'beginner friendly': 'beginner', 'difficulty beginner': 'beginner',
    'difficulty easy': 'beginner', 'difficulty intermediate': 'intermediate',
    'difficulty medium': 'intermediate', 'difficulty advanced': 'advanced', 'difficulty hard': 'advanced',
}
BLOCKERS = {'blocked', 'status blocked', 'needs design', 'status needs design'}
FIT = {
    'beginner': {'beginner': 1., 'intermediate': .5, 'advanced': .25},
    'intermediate': {'beginner': .7, 'intermediate': 1., 'advanced': .5},
    'advanced': {'beginner': .7, 'intermediate': .7, 'advanced': 1.},
}


def assess_difficulty(labels, experience=None):
    normalized = {re.sub(r'[\s:_-]+', ' ', label.strip().lower()) for label in labels}
    matched = {label: LEVELS[label] for label in sorted(normalized & LEVELS.keys())}
    levels = set(matched.values())
    if len(levels) > 1:
        return 'unknown', .5, 'Difficulty unknown. Conflicting project labels: ' + ', '.join(matched) + '.'
    if normalized & BLOCKERS:
        blockers = ', '.join(sorted(normalized & BLOCKERS))
        return 'unknown', .5, f'Difficulty unknown. Check prerequisites flagged by the project: {blockers}.'
    if not levels:
        return 'unknown', .5, 'Difficulty unknown. No explicit project difficulty label.'
    level = next(iter(levels))
    fit = FIT.get(experience, {}).get(level, .5)
    return level, fit, f'Project labels suggest {level} difficulty: {", ".join(matched)}.'
