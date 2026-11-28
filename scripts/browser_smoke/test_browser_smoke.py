"""Reproducible, offline Playwright smoke-test runner for ContribMatch."""
from __future__ import annotations

import argparse
import re
import socket
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

import httpx
import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import contribmatch  # noqa: E402
from contribmatch.config import Settings  # noqa: E402
from contribmatch.database import connect, initialize  # noqa: E402
from contribmatch.main import create_app  # noqa: E402
from contribmatch.services.embeddings import DIMENSIONS, index_issues, normalize  # noqa: E402
from contribmatch.services.ingest import store_repository  # noqa: E402


class FakeSmokeEncoder:
    """Deterministic whole-token encoder avoiding model downloads or CPU weights."""

    AXES = (
        ('python', 'pytest', 'fixture', 'fastapi', 'testing', 'async'),
        ('rust', 'cargo', 'borrow', 'crate', 'compiler'),
        ('go', 'golang', 'goroutine', 'channel', 'concurrency'),
        ('typescript', 'react', 'frontend', 'dom'),
    )

    def __init__(self, model_name: str = 'synthetic-browser-smoke-v1'):
        self.model_name = model_name

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            words = set(re.findall(r'\w+', text.lower()))
            vec = [0.0] * DIMENSIONS
            for idx, keywords in enumerate(self.AXES):
                if words.intersection(keywords):
                    vec[idx] = 1.0
            if not any(vec):
                vec[len(self.AXES)] = 1.0
            vectors.append(normalize(vec))
        return vectors


class BackgroundUvicornServer(uvicorn.Server):
    """Uvicorn server safe to run in a worker thread with explicit shutdown."""

    def install_signal_handlers(self) -> None:
        return None


def _seed_synthetic_database(db_path: Path, encoder: FakeSmokeEncoder) -> dict:
    py_repo = {
        'id': 9101,
        'full_name': 'pallets/pytest-smoke',
        'description': 'Synthetic Python testing repository',
        'language': 'Python',
        'topics': ['python', 'testing'],
        'stargazers_count': 250,
        'updated_at': '2026-11-20T00:00:00Z',
    }
    rs_repo = {
        'id': 9102,
        'full_name': 'rust-lang/cargo-smoke',
        'description': 'Synthetic Rust CLI repository',
        'language': 'Rust',
        'topics': ['rust', 'cli'],
        'stargazers_count': 250,
        'updated_at': '2026-11-20T00:00:00Z',
    }
    py_issues = [
        {
            'id': 9201,
            'number': 101,
            'title': 'Add async pytest fixture scoping',
            'body': 'Support async fixture teardown in test suites.',
            'state': 'open',
            'labels': [{'name': 'good first issue'}, {'name': 'testing'}],
            'assignees': [],
            'comments': 2,
            'created_at': '2026-11-10T00:00:00Z',
            'updated_at': '2026-11-20T10:00:00Z',
            'closed_at': None,
            'html_url': 'https://github.com/pallets/pytest-smoke/issues/101',
        },
        {
            'id': 9202,
            'number': 102,
            'title': 'Refactor plugin hook discovery',
            'body': 'Improve plugin loading speed in Python.',
            'state': 'open',
            'labels': [{'name': 'enhancement'}],
            'assignees': [{'login': 'maintainer'}],
            'comments': 0,
            'created_at': '2026-11-10T00:00:00Z',
            'updated_at': '2026-11-20T10:00:00Z',
            'closed_at': None,
            'html_url': 'https://github.com/pallets/pytest-smoke/issues/102',
        },
        {
            'id': 9203,
            'number': 103,
            'title': 'Roadmap',
            'body': '2026 python testing roadmap and release notes.',
            'state': 'open',
            'labels': [{'name': 'planning'}],
            'assignees': [],
            'comments': 0,
            'created_at': '2026-11-10T00:00:00Z',
            'updated_at': '2026-11-20T10:00:00Z',
            'closed_at': None,
            'html_url': 'https://github.com/pallets/pytest-smoke/issues/103',
        },
        {
            'id': 9204,
            'number': 104,
            'title': 'Closed python fixture bug',
            'body': 'Already resolved before snapshot.',
            'state': 'closed',
            'labels': [{'name': 'bug'}],
            'assignees': [],
            'comments': 1,
            'created_at': '2026-11-10T00:00:00Z',
            'updated_at': '2026-11-19T00:00:00Z',
            'closed_at': '2026-11-19T00:00:00Z',
            'html_url': 'https://github.com/pallets/pytest-smoke/issues/104',
        },
    ]
    rs_issues = [
        {
            'id': 9205,
            'number': 201,
            'title': 'Improve cargo lockfile error message',
            'body': 'Clarify borrow checker and crate dependency output.',
            'state': 'open',
            'labels': [{'name': 'good first issue'}, {'name': 'compiler'}],
            'assignees': [],
            'comments': 1,
            'created_at': '2026-11-10T00:00:00Z',
            'updated_at': '2026-11-20T10:00:00Z',
            'closed_at': None,
            'html_url': 'https://github.com/rust-lang/cargo-smoke/issues/201',
        },
    ]

    db = connect(db_path)
    try:
        initialize(db)
        store_repository(db, py_repo, py_issues, indexed_at='2026-11-20T12:00:00Z')
        store_repository(db, rs_repo, rs_issues, indexed_at='2026-11-20T12:00:00Z')
        indexed = index_issues(db, encoder)
    finally:
        db.close()

    if indexed['indexed'] != 4:
        raise RuntimeError(f'Expected 4 indexed open issues, got {indexed}')

    return {
        'open_count': 4,
        'recommend_count': 3,
        'py_top_title': 'Add async pytest fixture scoping',
        'py_top_url': 'https://github.com/pallets/pytest-smoke/issues/101',
        'py_second_title': 'Refactor plugin hook discovery',
        'rs_title': 'Improve cargo lockfile error message',
        'rs_url': 'https://github.com/rust-lang/cargo-smoke/issues/201',
        'closed_title': 'Closed python fixture bug',
        'meta_title': 'Roadmap',
    }


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return int(sock.getsockname()[1])


def _wait_for_server(base_url: str, thread: threading.Thread, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_error = None
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError('Local Uvicorn server exited before becoming healthy')
        try:
            response = httpx.get(f'{base_url}/api/v1/health', timeout=1.0)
            if response.status_code == 200 and response.json().get('issues_count') == 4:
                return
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(0.05)
    raise RuntimeError(f'Timed out waiting for {base_url}/api/v1/health: {last_error}')


@contextmanager
def start_smoke_server(agent_enabled=False):
    """Start the real FastAPI app with a temp SQLite DB, fake encoder, and disabled agent."""
    resolved_pkg = Path(contribmatch.__file__).resolve()
    if not resolved_pkg.is_relative_to(REPO_ROOT):
        raise RuntimeError(f'contribmatch resolved outside worktree: {resolved_pkg}')

    encoder = FakeSmokeEncoder()
    provider_attempts: list[str] = []

    def recording_factory():
        provider_attempts.append('attempted')
        raise AssertionError('Paid agent provider must not be constructed while agent is disabled')

    with tempfile.TemporaryDirectory(prefix='contribmatch-smoke-') as tmpdir:
        db_path = Path(tmpdir) / 'browser_smoke.db'
        fixtures = _seed_synthetic_database(db_path, encoder)
        app = create_app(
            Settings(database_path=db_path, agent_enabled=agent_enabled, _env_file=None),
            encoder=encoder,
            model_factory=recording_factory,
        )
        port = _find_free_port()
        base_url = f'http://127.0.0.1:{port}'
        config = uvicorn.Config(
            app,
            host='127.0.0.1',
            port=port,
            log_level='warning',
            access_log=False,
        )
        server = BackgroundUvicornServer(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            _wait_for_server(base_url, thread)
            yield base_url, provider_attempts, fixtures
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)
            if thread.is_alive():
                server.force_exit = True
                thread.join(timeout=5.0)
                if thread.is_alive():
                    raise RuntimeError('Smoke server failed to stop; cleanup is incomplete')


def run_server_self_check() -> None:
    """Verify server startup, UI assets, synthetic API flows, and cleanup without Playwright."""
    with start_smoke_server() as (base_url, provider_attempts, fixtures):
        with httpx.Client(base_url=base_url, timeout=10.0) as client:
            home = client.get('/')
            assert home.status_code == 200, f'Expected 200 on /, got {home.status_code}'
            assert 'data-agent-enabled="false"' in home.text
            assert client.get('/static/app.js').status_code == 200
            assert client.get('/static/app.css').status_code == 200

            health = client.get('/api/v1/health')
            assert health.status_code == 200
            assert health.json()['issues_count'] == fixtures['open_count']
            assert health.json()['indexed_issues_count'] == fixtures['open_count']
            assert not health.json()['llm_available']

            prof = client.post(
                '/api/v1/profiles',
                json={'manual_skills': 'Python, pytest, testing', 'experience_level': 'beginner'},
            )
            assert prof.status_code == 200, prof.text
            recs = client.get(f"/api/v1/recommend/{prof.json()['id']}?limit=10")
            assert recs.status_code == 200, recs.text
            items = recs.json()['recommendations']
            assert len(items) == fixtures['recommend_count']
            assert items[0]['title'] == fixtures['py_top_title']
            assert items[0]['html_url'] == fixtures['py_top_url']

            kw = client.get('/api/v1/search', params={'q': 'fixture', 'mode': 'keyword', 'limit': 10})
            assert kw.status_code == 200
            assert [r['title'] for r in kw.json()['results']] == [fixtures['py_top_title']]

            empty = client.get('/api/v1/search', params={'q': 'nonexistentunmatchedtoken', 'mode': 'keyword'})
            assert empty.status_code == 200
            assert empty.json()['results'] == []

            disabled_agent = client.post('/api/v1/agent/chat', json={'message': 'Help'})
            assert disabled_agent.status_code == 503
            assert provider_attempts == []
    print('PASS: server-only smoke check (UI assets, health, profile, recommend, search, disabled agent, cleanup)')


def _attach_safety_guards(context, allowed_origin: str, blocked_requests: list[str], page_errors: list[str]) -> None:
    def route_handler(route):
        url = route.request.url
        parsed = urlparse(url)
        is_allowed = (
            url.startswith(allowed_origin + '/')
            or url == allowed_origin
            or parsed.scheme in ('data', 'about', 'blob')
        )
        if is_allowed:
            route.continue_()
        else:
            blocked_requests.append(url)
            route.abort()

    context.route('**/*', route_handler)
    context.on('page', lambda page: page.on('pageerror', lambda exc: page_errors.append(str(exc))))


def _assert_no_horizontal_overflow(page, label: str) -> None:
    metrics = page.evaluate(
        '() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})'
    )
    if metrics['scrollWidth'] > metrics['clientWidth']:
        raise AssertionError(
            f'Horizontal overflow detected ({label}): scrollWidth={metrics["scrollWidth"]} > clientWidth={metrics["clientWidth"]}'
        )


def run_browser_smoke(channel=None) -> None:
    """Execute all required Playwright browser smoke scenarios against the local app."""
    try:
        from playwright.sync_api import expect, sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            'Playwright is not installed in this environment. '
            'See docs/browser-smoke.md to set up an isolated browser-test venv.'
        ) from exc

    with start_smoke_server() as (base_url, provider_attempts, fixtures):
        blocked_requests: list[str] = []
        page_errors: list[str] = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, channel=channel)
            try:
                # Scenarios 1-3: Desktop viewport
                desktop_ctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                desktop_ctx.set_default_timeout(15000)
                _attach_safety_guards(desktop_ctx, base_url, blocked_requests, page_errors)
                try:
                    page = desktop_ctx.new_page()
                    page.goto(base_url, wait_until='domcontentloaded')

                    # Wait for /api/v1/health hydration on initial page load.
                    expect(page.locator('#index-status')).to_contain_text(
                        f"{fixtures['open_count']} open issues · {fixtures['open_count']} embeddings"
                    )

                    # Scenario 3 (initial): verify disabled agent state in UI.
                    assert page.locator('body').get_attribute('data-agent-enabled') == 'false'
                    expect(page.locator('#agent-availability')).to_contain_text(
                        'Agent disabled. Restart the local server with AGENT_ENABLED=true'
                    )
                    expect(page.get_by_role('button', name='Ask assistant · uses credits')).to_be_disabled()

                    # Scenario 1: Main workflow (manual profile -> recommendations -> links & ordering).
                    page.get_by_label('Skills & interests').fill('Python, pytest, testing')
                    page.get_by_label('Experience').select_option('beginner')
                    page.get_by_role('button', name='Find my matches').click()

                    expect(page.locator('#results-heading')).to_have_text('Matches for your profile')
                    expect(page.locator('#result-count')).to_have_text(f"{fixtures['recommend_count']} results")
                    expect(page.locator('#profile-summary')).to_be_visible()
                    expect(page.locator('#profile-summary')).to_contain_text('Python, pytest, testing')

                    cards = page.locator('#results article.card')
                    expect(cards).to_have_count(fixtures['recommend_count'])
                    expect(cards.nth(0)).to_contain_text(fixtures['py_top_title'])
                    expect(
                        cards.nth(0).get_by_role('link', name=fixtures['py_top_title'])
                    ).to_have_attribute('href', fixtures['py_top_url'])

                    results_text = page.locator('#results').inner_text()
                    assert fixtures['py_second_title'] in results_text
                    assert fixtures['rs_title'] in results_text
                    assert fixtures['closed_title'] not in results_text
                    assert fixtures['meta_title'] not in results_text
                    expect(
                        cards.nth(0).get_by_role('button', name='Ask about this issue')
                    ).to_be_disabled()

                    # Scenario 2: Search (keyword, hybrid, empty keyword state).
                    page.get_by_label('Search issues').fill('fixture')
                    page.get_by_label('Search mode').select_option('keyword')
                    page.get_by_role('button', name='Search', exact=True).click()
                    expect(page.locator('#results-heading')).to_have_text('Search results')
                    expect(page.locator('#result-count')).to_have_text('1 results')
                    expect(
                        page.locator('#results article.card').nth(0).get_by_role('link', name=fixtures['py_top_title'])
                    ).to_have_attribute('href', fixtures['py_top_url'])

                    page.get_by_label('Search issues').fill('pytest fixture')
                    page.get_by_label('Search mode').select_option('hybrid')
                    page.get_by_role('button', name='Search', exact=True).click()
                    expect(page.locator('#result-count')).to_have_text(f"{fixtures['open_count']} results")
                    expect(
                        page.locator('#results article.card').nth(0).get_by_role('link', name=fixtures['py_top_title'])
                    ).to_have_attribute('href', fixtures['py_top_url'])

                    page.get_by_label('Search issues').fill('nonexistentunmatchedtoken')
                    page.get_by_label('Search mode').select_option('keyword')
                    page.get_by_role('button', name='Search', exact=True).click()
                    expect(page.locator('#result-count')).to_have_text('0 results')
                    expect(page.locator('#results .empty')).to_contain_text('No results yet.')
                finally:
                    desktop_ctx.close()

                # Scenario 4: Narrow mobile-sized viewport.
                mobile_ctx = browser.new_context(viewport={'width': 375, 'height': 812})
                mobile_ctx.set_default_timeout(15000)
                _attach_safety_guards(mobile_ctx, base_url, blocked_requests, page_errors)
                try:
                    mpage = mobile_ctx.new_page()
                    mpage.goto(base_url, wait_until='domcontentloaded')
                    expect(mpage.locator('#index-status')).to_contain_text(f"{fixtures['open_count']} open issues")
                    _assert_no_horizontal_overflow(mpage, 'mobile initial load')

                    mpage.get_by_label('Skills & interests').fill('Rust, cargo')
                    mpage.get_by_label('Experience').select_option('beginner')
                    mpage.get_by_role('button', name='Find my matches').click()
                    expect(mpage.locator('#results-heading')).to_have_text('Matches for your profile')
                    expect(mpage.locator('#results article.card').nth(0)).to_contain_text(fixtures['rs_title'])
                    _assert_no_horizontal_overflow(mpage, 'mobile after profile recommendations')

                    mpage.get_by_label('Search issues').fill('cargo')
                    mpage.get_by_label('Search mode').select_option('keyword')
                    mpage.get_by_role('button', name='Search', exact=True).click()
                    expect(mpage.locator('#results-heading')).to_have_text('Search results')
                    expect(
                        mpage.locator('#results article.card').nth(0).get_by_role('link', name=fixtures['rs_title'])
                    ).to_have_attribute('href', fixtures['rs_url'])
                    _assert_no_horizontal_overflow(mpage, 'mobile after search')
                finally:
                    mobile_ctx.close()
            finally:
                browser.close()

        if blocked_requests:
            raise AssertionError(f'Unexpected non-local browser requests attempted: {blocked_requests}')
        if page_errors:
            raise AssertionError(f'Uncaught browser page errors occurred: {page_errors}')
        if provider_attempts:
            raise AssertionError(f'Agent provider factory was unexpectedly invoked: {provider_attempts}')

    print('PASS: all 4 Playwright browser smoke scenarios passed (offline, zero provider calls)')


def run_enabled_agent_smoke():
    """Exercise consent and real API fallback with a deliberately failing provider factory."""
    from playwright.sync_api import sync_playwright, expect
    with start_smoke_server(agent_enabled=True) as (base_url, attempts, fixtures):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, channel='msedge')
            try:
                context = browser.new_context()
                blocked, errors = [], []
                _attach_safety_guards(context, base_url, blocked, errors)
                page = context.new_page()
                page.goto(base_url)
                page.get_by_label('Skills & interests').fill('Python testing')
                page.get_by_role('button', name='Find my matches').click()
                expect(page.locator('#results-heading')).to_have_text('Matches for your profile')
                page.get_by_role('button', name='Ask about this issue').first.click()
                assert 'local issue_id' in page.locator('#message').input_value()
                submit = page.get_by_role('button', name='Ask assistant · uses credits')
                submit.click()
                assert page.locator('#credit-consent').evaluate('(e) => e.validity.valueMissing')
                assert attempts == []
                page.locator('#credit-consent').check()
                with page.expect_response(lambda response: '/api/v1/agent/chat' in response.url) as response:
                    submit.click()
                assert response.value.status == 503
                expect(page.locator('#agent-answer')).to_contain_text('Status: partial')
                expect(page.locator('#results-heading')).to_have_text('Local fallback recommendations')
                expect(page.locator('#credit-consent')).not_to_be_checked()
                assert len(attempts) == 1 and not blocked and not errors
            finally:
                browser.close()
    print('PASS: enabled-agent consent, issue prompt and partial/fallback UI; fake provider only, zero paid calls')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--check-server-only',
        action='store_true',
        help='Verify local server, UI assets, synthetic DB, and API flows without launching a browser.',
    )
    parser.add_argument('--channel', choices=('chrome', 'msedge'),
                        help='Use an already installed browser instead of downloaded Chromium')
    parser.add_argument('--check-enabled-agent', action='store_true',
                        help='Test consent/fallback using installed Edge and a failing fake provider')
    args = parser.parse_args()
    try:
        if args.check_enabled_agent:
            run_enabled_agent_smoke()
        elif args.check_server_only:
            run_server_self_check()
        else:
            run_browser_smoke(args.channel)
        return 0
    except Exception as exc:
        print(f'FAIL: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
