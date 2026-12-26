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


def _seed_synthetic_database(db_path: Path, encoder: FakeSmokeEncoder, extra_issues=0) -> dict:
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

    for index in range(extra_issues):
        py_issues.append(dict(py_issues[0], id=9300+index, number=300+index,
                              html_url=f'https://github.com/pallets/pytest-smoke/issues/{300+index}',
                              title=f'Extra python testing case {index}', labels=[{'name':'testing'}]))
    db = connect(db_path)
    try:
        initialize(db)
        store_repository(db, py_repo, py_issues, indexed_at='2026-11-20T12:00:00Z')
        store_repository(db, rs_repo, rs_issues, indexed_at='2026-11-20T12:00:00Z')
        indexed = index_issues(db, encoder)
    finally:
        db.close()

    if indexed['indexed'] != 4+extra_issues:
        raise RuntimeError(f'Expected 4 indexed open issues, got {indexed}')

    return {
        'open_count': 4+extra_issues,
        'recommend_count': 3+extra_issues,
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


def _wait_for_server(base_url: str, thread: threading.Thread, timeout_s: float = 10.0, expected_count=4) -> None:
    deadline = time.monotonic() + timeout_s
    last_error = None
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError('Local Uvicorn server exited before becoming healthy')
        try:
            response = httpx.get(f'{base_url}/api/v1/health', timeout=1.0)
            if response.status_code == 200 and response.json().get('issues_count') == expected_count:
                return
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(0.05)
    raise RuntimeError(f'Timed out waiting for {base_url}/api/v1/health: {last_error}')


@contextmanager
def start_smoke_server(agent_enabled=False, extra_issues=0):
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
        fixtures = _seed_synthetic_database(db_path, encoder, extra_issues)
        app = create_app(
            Settings(database_path=db_path, agent_enabled=agent_enabled,
                llm_provider='offline-test', llm_model='fake',
                agent_input_usd_per_million='1', agent_output_usd_per_million='1',
                agent_daily_usd_limit='1', agent_total_usd_limit='2',
                agent_daily_request_limit=10, agent_total_request_limit=20, _env_file=None),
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
            _wait_for_server(base_url, thread, expected_count=fixtures['open_count'])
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


def run_enabled_agent_smoke(channel=None):
    """Exercise consent and real API fallback with a deliberately failing provider factory."""
    from playwright.sync_api import sync_playwright, expect
    with start_smoke_server(agent_enabled=True) as (base_url, attempts, fixtures):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, channel=channel)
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


def run_v2_ui_smoke(channel=None):
    """Real discovery API; controlled chat HTTP responses verify browser continuity."""
    import json
    from uuid import uuid4
    from playwright.sync_api import sync_playwright, expect

    with start_smoke_server(agent_enabled=True, extra_issues=12) as (base_url, attempts, fixtures):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, channel=channel)
            try:
                context = browser.new_context(viewport={'width':1280, 'height':1000})
                blocked, errors, chat_requests, chat_replies = [], [], [], []
                _attach_safety_guards(context, base_url, blocked, errors)
                expire = [False]

                def fake_chat(route):
                    body = route.request.post_data_json
                    chat_requests.append(body)
                    if expire[0]:
                        expire[0] = False
                        route.fulfill(status=404, json={'detail':'Thread not found for selected profile'})
                        return
                    thread = body.get('thread_id') or str(uuid4())
                    chat_replies.append(thread)
                    route.fulfill(json={'thread_id':thread,'memory_enabled':True,'agent_status':'success',
                        'failure_codes':[], 'response':{'summary':'<script>window.injected=true</script> Snapshot evidence.',
                        'tools_used':[], 'citations':[], 'recommendations':[]}})

                context.route('**/api/v1/agent/chat', fake_chat)
                page = context.new_page()
                page.goto(base_url)
                expect(page.locator('#privacy')).to_contain_text('SQLite')
                expect(page.locator('#privacy')).to_contain_text('LangSmith')
                page.get_by_role('button', name='Try Python testing', exact=True).click()
                expect(page.locator('#result-count')).to_have_text('10 results')
                expect(page.locator('#next-page')).to_be_enabled()
                first_ids = page.locator('#results h3').all_text_contents()
                page.route('**/api/v1/search/*/start', lambda route: route.fulfill(json={
                    'state': 'open', 'assignees': 0,
                    'guide': 'https://github.com/pallets/pytest-smoke/blob/main/CONTRIBUTING.md'}))
                starter = page.locator('#results .starter').first
                starter.locator('summary').click()
                starter.get_by_role('button', name='Check GitHub now').click()
                expect(starter.get_by_role('status')).to_contain_text('Open · Unassigned')
                expect(starter.get_by_role('link', name='Contribution guide')).to_be_visible()
                starter.get_by_role('checkbox').first.check()
                expect(starter.locator('summary')).to_contain_text('1/3')
                page.locator('#results .save-issue').first.click()
                expect(page.locator('#saved-count')).to_contain_text('Saved issues · 1')
                page.locator('#saved-count').click()
                expect(page.locator('#saved-list .starter summary')).to_contain_text('Unassigned at last check')
                page.get_by_label('Contribution stage').select_option('In progress')
                expect(page.locator('#milestones')).to_contain_text('In progress 1')
                page.reload()
                page.locator('#saved-count').click()
                expect(page.get_by_label('Contribution stage')).to_have_value('In progress')
                saved = page.locator('#saved-list .starter')
                expect(saved.locator('summary')).not_to_contain_text('at last check')
                expect(saved.locator('summary')).to_contain_text('1/3')
                saved.locator('summary').click()
                expect(saved.get_by_role('checkbox').first).to_be_checked()
                page.get_by_role('button', name='Try Python testing', exact=True).click()
                expect(page.locator('#results .save-issue').first).to_have_text('Unsave issue')
                page.route('**/api/v1/search/*/start', lambda route: route.fulfill(json={
                    'state': 'closed', 'assignees': 0, 'guide': None}))
                saved.get_by_role('button', name='Check GitHub now').click()
                expect(starter.locator('summary')).to_contain_text('Closed at last check')
                page.route('**/api/v1/search/*/start', lambda route: route.fulfill(
                    status=503, json={'detail': 'GitHub request limit reached.'}))
                saved.get_by_role('button', name='Check GitHub now').click()
                expect(starter.locator('summary')).to_contain_text('Closed at last check · Refresh failed')
                expect(saved.get_by_role('status')).to_contain_text('GitHub request limit reached.')
                saved.get_by_role('checkbox').nth(1).check()
                expect(starter.locator('summary')).to_contain_text('2/3')
                saved.get_by_role('checkbox').nth(1).uncheck()
                page.locator('#saved-list .save-issue').click()
                expect(page.locator('#saved-count')).to_contain_text('Saved issues · 0')
                page.locator('#results .save-issue').first.click()
                page.locator('#saved-count').click()
                page.locator('#next-page').click()
                expect(page.locator('#page-status')).to_contain_text('Page 2')
                second_ids = page.locator('#results h3').all_text_contents()
                assert not set(first_ids).intersection(second_ids)
                page.locator('#previous-page').click()
                expect(page.locator('#page-status')).to_contain_text('Page 1')
                page.get_by_text('Why this score?', exact=True).first.click()
                expect(starter.locator('summary')).to_contain_text('Closed at last check')
                expect(starter.locator('summary')).to_contain_text('1/3')
                expect(page.locator('#results article').first.locator('meter')).to_have_count(5)
                expect(page.locator('#results article').first).to_contain_text('assignees · snapshot')
                page.locator('#workshop summary').click()
                collection = page.get_by_label('Repository collection')
                collection.select_option(label='Rust projects')
                page.get_by_role('button', name='Apply filters', exact=True).click()
                expect(page.locator('#result-count')).to_have_text('1 results')
                expect(page.locator('#results')).to_contain_text(fixtures['rs_title'])
                collection.select_option('')
                page.get_by_label('Repository language', exact=True).fill('Rust')
                page.get_by_label('Unassigned only', exact=True).check()
                page.get_by_label('Good first issue label only', exact=True).check()
                page.get_by_role('button', name='Apply filters', exact=True).click()
                expect(page.locator('#result-count')).to_have_text('1 results')
                expect(page.locator('#results')).to_contain_text(fixtures['rs_title'])
                expect(page.locator('#page-status')).to_contain_text('Page 1')
                expect(page.locator('#next-page')).to_be_disabled()
                page.get_by_label('Updated within', exact=True).select_option('7')
                page.get_by_role('button', name='Apply filters', exact=True).click()
                # Fixed snapshot is older than seven days on the project test date.
                expect(page.locator('#result-count')).to_have_text('0 results')
                page.get_by_role('button', name='Remove Updated within 7 days').click()
                expect(page.locator('#results')).to_contain_text(fixtures['rs_title'])
                expect(page.locator('#max-age')).to_have_value('')
                expect(page.locator('#language')).to_have_value('Rust')
                expect(page.locator('#unassigned')).to_be_checked()
                expect(page.locator('#good-first')).to_be_checked()
                page.get_by_label('Search issues', exact=True).fill('cargo')
                page.get_by_label('Search mode', exact=True).select_option('keyword')
                pending = []
                def hold_search(route):
                    pending.append(route)
                page.route('**/api/v1/search?*', hold_search)
                page.get_by_role('button', name='Search', exact=True).click()
                expect(page.locator('#busy')).to_be_visible()
                expect(page.locator('#agent-submit')).to_be_disabled()
                pending[0].continue_()
                page.unroute('**/api/v1/search?*', hold_search)
                expect(page.locator('#results-heading')).to_have_text('Search results')
                expect(page.locator('#result-count')).to_have_text('1 results')
                page.locator('#language').fill('Python')
                page.get_by_role('button', name='Apply filters', exact=True).click()
                page.get_by_role('button', name='Remove Python', exact=True).click()
                expect(page.locator('#results')).to_contain_text(fixtures['rs_title'])
                expect(page.locator('#query')).to_have_value('cargo')
                expect(page.locator('#mode')).to_have_value('keyword')

                def send(message):
                    page.locator('#message').fill(message)
                    page.locator('#credit-consent').check()
                    with page.expect_response(lambda response: '/api/v1/agent/chat' in response.url):
                        page.locator('#agent-submit').click()
                    expect(page.locator('#busy')).to_be_hidden()

                send('First question')
                expect(page.locator('#agent-answer')).to_contain_text('Snapshot evidence.')
                expect(page.locator('#credit-consent')).not_to_be_checked()
                send('Follow up')
                assert 'thread_id' not in chat_requests[0]
                assert chat_requests[1]['thread_id'] == chat_replies[0]
                assert chat_requests[1]['profile_id'] == chat_requests[0]['profile_id']
                old_profile = chat_requests[1]['profile_id']
                assert page.evaluate('window.injected') is None
                expect(page.locator('#agent-answer')).to_contain_text('<script>')
                page.locator('#new-conversation').click()
                send('Fresh conversation')
                assert 'thread_id' not in chat_requests[-1]
                expire[0] = True
                send('Expired thread')
                expect(page.locator('#notice')).to_contain_text('Thread not found')
                assert len(chat_requests) == 4  # No automatic paid retry after expiry.
                expect(page.locator('#agent-answer')).to_be_hidden()
                send('After expiry')
                assert 'thread_id' not in chat_requests[-1]
                page.get_by_role('button', name='Try Rust tools', exact=True).click()
                expect(page.locator('#profile-summary')).to_contain_text('Rust, cargo')
                send('Another profile')
                assert chat_requests[-1]['profile_id'] != old_profile
                assert 'thread_id' not in chat_requests[-1]

                output = REPO_ROOT/'data'/'browser-v2'
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output/'desktop.png'), full_page=True)
                page.set_viewport_size({'width':375,'height':812})
                _assert_no_horizontal_overflow(page, 'v2 mobile controls and results')
                page.screenshot(path=str(output/'mobile.png'), full_page=True)
                page.locator('#reset-session').click()
                expect(page.locator('#notice')).to_contain_text('Session reset')
                expect(page.locator('#saved-count')).to_contain_text('Saved issues · 0')
                expect(page.locator('#profile-summary')).to_be_hidden()
                expect(page.locator('#agent-answer')).to_be_hidden()
                assert page.request.get(f'{base_url}/api/v1/recommend/{old_profile}').status == 404
                expect(page.locator('#mode')).to_have_value('global')
                def global_page(route):
                    number = 2 if 'page=2' in route.request.url else 1
                    route.fulfill(json={'has_more': number == 1, 'results': [{
                        'github_id': 100 + number, 'number': number, 'repo': 'outside/project',
                        'html_url': f'https://github.com/outside/project/issues/{number}',
                        'title': f'Outside issue {number}', 'labels': [], 'assignee_count': 0}]})
                page.route('**/api/v1/search/global?*', global_page)
                page.locator('#query').fill('documentation')
                page.get_by_role('button', name='Search', exact=True).click()
                expect(page.locator('#results')).to_contain_text('Outside issue 1')
                expect(page.locator('#results .score')).to_have_count(0)
                page.locator('#results .save-issue').click()
                page.locator('#next-page').click()
                expect(page.locator('#results')).to_contain_text('Outside issue 2')
                page.reload()
                page.locator('#saved-count').click()
                expect(page.locator('#saved-list')).to_contain_text('Outside issue 1')
                batches = []
                def global_matches(route):
                    batches.append(route.request.url)
                    route.fulfill(json={'language': 'Python', 'topic': 'pytest', 'recommendations': [
                        {'github_id': 200+n, 'number': n, 'repo': 'outside/tests',
                         'html_url': f'https://github.com/outside/tests/issues/{n}',
                         'title': f'Improve test {n}', 'labels': [], 'explanation': 'Issue mentions pytest.',
                         'score_components': {'cosine': .8}, 'score_weights': {'cosine': .45}}
                        for n in range(1, 12)]})
                page.route('**/api/v1/recommend/*/global*', global_matches)
                page.locator('#skills').fill('Python, pytest')
                page.locator('#global-matches').click()
                expect(page.locator('#results-heading')).to_have_text('Global matches for your profile')
                expect(page.locator('#results')).to_contain_text('Issue mentions pytest.')
                page.locator('#next-page').click()
                expect(page.locator('#results')).to_contain_text('Improve test 11')
                assert len(batches) == 1
                page.locator('#unassigned').check()
                page.get_by_role('button', name='Apply filters', exact=True).click()
                expect(page.locator('#page-status')).to_contain_text('Page 1')
                assert len(batches) == 2 and 'unassigned_only=true' in batches[-1]
                assert not attempts and not blocked and not errors
            finally:
                browser.close()
    print('PASS: v2 filters, pagination, score factors, presets, privacy, chat continuity/expiry/reset; chat HTTP stub, zero paid calls')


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
                        help='Test consent/fallback using a failing fake provider')
    parser.add_argument('--check-v2-ui', action='store_true',
                        help='Test v2 discovery UI and browser chat continuity using stubbed chat HTTP')
    args = parser.parse_args()
    try:
        if args.check_v2_ui:
            run_v2_ui_smoke(args.channel)
        elif args.check_enabled_agent:
            run_enabled_agent_smoke(args.channel)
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
