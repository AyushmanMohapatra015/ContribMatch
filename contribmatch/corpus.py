"""Versioned opt-in corpus selections; repository language is not issue skill fit."""
from contribmatch.github_probe import SEED_REPOS
from contribmatch.services.github_client import _repository

ADDITIONAL_REPOS = (
    'pytest-dev/pytest',
    'encode/httpx',
    'pallets/click',
    'psf/requests',
    'vitejs/vite',
    'microsoft/TypeScript',
    'rust-lang/rust-analyzer',
    'gin-gonic/gin',
    'spring-projects/spring-boot',
    'dotnet/aspnetcore',
)
CORPUS_VERSION = '2026-11-28-v2'


def select_repositories(repos=None, repo_set=None):
    if repos is not None and repo_set is not None:
        raise ValueError('Choose explicit repositories OR a named set')
    if repo_set not in (None, 'baseline', 'additional', 'expanded'):
        raise ValueError('Unknown repository set')
    baseline = SEED_REPOS.split(',')
    values = repos.split(',') if repos is not None else (
        list(ADDITIONAL_REPOS) if repo_set == 'additional' else
        baseline + list(ADDITIONAL_REPOS) if repo_set == 'expanded' else baseline)
    result = []
    for value in values:
        value = value.strip()
        value = _repository(value)
        if value.lower() not in {item.lower() for item in result}:
            result.append(value)
    if not result:
        raise ValueError('Provide at least one repository')
    return result
