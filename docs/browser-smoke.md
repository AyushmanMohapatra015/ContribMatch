# Local browser smoke checks

The opt-in runner uses actual UI/API/storage with temporary synthetic issues and
whole-token fake embeddings. Agent calls are disabled. Browser requests outside
the local server are blocked; unexpected requests and page errors fail the run.
Desktop profile/recommendation, keyword/hybrid/empty search, disabled-agent UI and
375px mobile profile/search/overflow checks are included. It does not establish
real-model quality, complete accessibility or enabled-provider UI correctness.

Run from the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m venv .venv-browser
.\.venv-browser\Scripts\python.exe -m pip install -e . -r scripts/browser_smoke/requirements.txt
.\.venv-browser\Scripts\python.exe -m playwright install chromium
.\.venv-browser\Scripts\python.exe scripts/browser_smoke/test_browser_smoke.py
```

Server-only mode needs no Playwright and is not browser verification:

```powershell
.\.venv\Scripts\python.exe scripts/browser_smoke/test_browser_smoke.py --check-server-only
```

Server-only checks passed during primary-agent review. On 2026-11-28 all four
browser scenarios passed using installed Edge, zero provider calls. Bundled
Chromium execution was blocked by its missing executable; this is not a failed
application scenario. An installed browser avoids the browser download:

```powershell
.\.venv-browser\Scripts\python.exe scripts/browser_smoke/test_browser_smoke.py --channel msedge
```

`--channel chrome` is also supported but was not exercised. Both browser runs
use fresh isolated browser contexts, not the user's normal browsing profile.
The runner creates a localhost server and closes its browser/server/database.
It exits nonzero on failure. Browser binaries are an explicit download, never
a paid LLM call. Run without Python optimization flags (assertions are used).

## Enabled-agent consent and fallback (zero paid calls)

```powershell
.\.venv-browser\Scripts\python.exe scripts/browser_smoke/test_browser_smoke.py --check-enabled-agent --channel msedge
```

This scenario starts a separate synthetic app with agent_enabled=true
and a deliberately failing provider factory. It checks issue-button prompt IDs,
required consent (no provider attempt before consent), real HTTP 503 partial
response rendering, local fallback cards and consent reset. Passed locally.
It does not test generated success content from a live paid provider.
The real GitHub-username UI path also passed separately against the rebuilt
container with the cached CPU model and copied database; that online check is
not part of the offline harness.


## V2-10 discovery and browser chat continuity

Using the existing browser environment and installed Edge requires no download:

```powershell
.\.venv-browser\Scripts\python.exe scripts/browser_smoke/test_browser_smoke.py --check-v2-ui --channel msedge
```

This opt-in scenario uses actual local search/profile/recommendation/session APIs
with synthetic data and fake embeddings. It verifies all four filter controls,
pagination, weighted meters, cloned profile samples, loading controls, privacy
text, and reset. Chat HTTP responses are stubbed to test exact thread continuity,
profile changes, expiry without automatic retry, consent reset, and escaped text.
The server provider factory is never invoked in this scenario. Existing
`--check-enabled-agent` still covers the real HTTP 503 partial/fallback path.
Both passed locally alongside the four baseline desktop/mobile scenarios.
Ignored screenshots are written to `data/browser-v2/`; they contain synthetic
data and are local verification artifacts. No live-provider success is claimed.


## V2-12 browser integration CI

`.github/workflows/browser.yml` runs on pull requests, main pushes and manual
requests. Python 3.12 runs Chromium on Linux and installed Edge on Windows.
All three executable modes run in each job: baseline desktop/mobile discovery,
real API consent/fallback with a failing fake provider, and V2 controls/chat
lifecycle with stubbed chat responses. `--channel` applies to all modes;
omitting it selects Playwright Chromium.

Each runner uses temporary synthetic SQLite data and fake embeddings. Provider
keys and production data are not passed to jobs. External browser requests are
blocked, tracing is off, and no real-model download or paid inference is needed.
Only synthetic desktop/mobile PNGs are uploaded, retained for seven days.
The existing four-job API/unit-test matrix remains separate. This CI does not
verify live-provider UI success, real-model quality or hosted HTTPS behavior;
those remain pending with deferred evaluation/deployment work.


## Optional local browser cleanup

Installed Edge works with `--channel msedge` for baseline, `--check-enabled-agent`
and `--check-v2-ui` modes. Downloaded Chromium is not required for those runs,
the application, or Docker. CI installs its own browser on its runner.

To remove the browser downloads associated with this Playwright installation:

```powershell
.\.venv-browser\Scripts\python.exe -m playwright uninstall
```

The Playwright CLI may also remove its downloaded Firefox/WebKit/FFmpeg assets
if present and unused by another installation. Do not use `--all`, which targets
other Playwright installations too. This does not uninstall installed Edge or
the Python browser-test environment. Other projects sharing this installation's
browser downloads may need to reinstall them. To restore Chromium later:
`python -m playwright install chromium` using the browser-test interpreter.
