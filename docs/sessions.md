# Anonymous sessions and profile ownership

Saved contribution progress, next-step notes and linked submissions can resume
after an application restart when the database, `SESSION_SECRET` and browser
session cookie are retained. An unset key is generated anew at startup. Changing
the key rejects existing cookies with `401`; it does not recover or transfer
their saved progress to a fresh session. Resetting a session invalidates its old
cookie across restarts. Preserve the key in an ignored `.env` file for local
demos; see [demo setup](demo.md). Anonymous sessions have no account recovery.

V2-06 adds a session ownership boundary, not verified user accounts or GitHub
OAuth. Users may describe any public GitHub profile; their saved preferences
belong to their browser session. Keep paid public-agent access disabled until
spending controls and hosted release verification are complete.

## Contract

- The first profile/recommendation/agent request issues a random256-bit session
  identifier authenticated with HMAC-SHA256 in cm_session. Cookie flags are
  HttpOnly, SameSite=Lax and Path=/; COOKIE_SECURE=true adds Secure over HTTPS.
- Server-side sessions expire after7 idle days or30 absolute days. Activity renews
  only the idle deadline. Expired records are pruned at startup and during session
  requests; related profiles/vectors/history are removed transactionally. Invalid,
  expired or tampered cookies return401 and clear the cookie; retry starts a new
  session. No cookies or secret values are logged by this feature.
- Profile creation binds the session owner. GitHub username uniqueness is scoped
  to the session (case-insensitive). Different sessions using the same GitHub
  username get distinct private preferences and profile rows. Cached-signal
  fallback is restricted to the caller's own profile.
- Recommendation and agent routes return404 for foreign or legacy unowned
  profile IDs. Each web agent request receives a session-bound tool instance:
  model-supplied explain_match arguments cannot bypass ownership. Public issue
  search/status tools remain public-data operations.
- POST /api/v1/session/reset removes the caller's profiles, vectors, embeddings,
  recommendation/evaluation history and session, and clears the cookie. It does
  not delete other sessions or the issue corpus. Multi-turn storage is not
  implemented yet; future turn tables must participate in this lifecycle.
- Cross-origin mutation Origin headers and cross-site Fetch Metadata are rejected.
  Headerless local CLI clients remain supported. Private routes use no-store.
  Cookies are bearer credentials: don't share them. Browser cookie deletion/secret
  rotation can make profiles inaccessible; there is no account recovery yet.

## Contribution progress API

Students can revisit issue and pull request links in the same browser while their
anonymous session is active. Links from any GitHub repository can be recorded
without indexing the repository. The API stores the link and the student's own
status without contacting GitHub. The current website still uses its existing
temporary shortlist.

| Request | Result |
| --- | --- |
| `GET /api/v1/contributions` | The session's entries, most recently updated first. |
| `POST /api/v1/contributions` | Takes `url` and `status` (`saved`, `in_progress`, or `submitted`). Saving the same link updates its entry. Each response includes `source: self_reported`. |
| `GET /api/v1/contributions/{entry_id}/status` | Checks the saved link anonymously on GitHub and returns the unchanged self-reported entry plus the public resource state and time checked. |
| `POST /api/v1/contributions/export` | Takes `entry_ids` from the current session and returns a copyable plain-text shortlist. Set `include_github_status` to `true` to add current GitHub evidence. |
| `DELETE /api/v1/contributions/{entry_id}` | Removes an entry in the current session. |

Select one or more entries to prepare a shortlist for a mentor. The API returns
the text to the current session so the student can choose where to share it.
If any selected entry was removed or belongs to another session, the export
returns `404`.

The export can check up to five selected entries on GitHub within eight seconds.
It keeps the full shortlist and labels unavailable or unverified entries if
GitHub cannot confirm every status. With `include_github_status` omitted, the
export makes no GitHub requests.

An issue can be open or closed. A pull request can be open, draft, closed, or
merged. An unavailable result means the public link could not be found or an
issue URL points to a pull request. Verify the current link on GitHub if it has
moved. A GitHub status describes the linked item and does not verify who did the
work. The check leaves the saved entry and its self-reported status unchanged.

The API accepts up to 50 entries per session. Session expiry and reset remove
these entries along with the session. Schema v6 adds the progress table and keeps
existing session records.

## Configuration and local behavior

Without SESSION_SECRET, local development generates an ephemeral secret per app
startup: existing cookies stop working on restart. To preserve sessions across
restarts, configure a persistent random secret locally. Never commit it or use
example/test strings. Hosted operation must explicitly set HOSTED_MODE=true,
SESSION_SECRET (>=32 characters), and COOKIE_SECURE=true. Startup rejects hosted
settings without those controls. HOSTED_MODE is an operator setting, not automatic
network-binding detection; default dev mode is intended for localhost only.

HTTPS/proxy termination must provide the correct trusted scheme/client address.
Configure Uvicorn proxy trust only for known proxy peers; arbitrary forwarded
headers are not trusted by application code. A proxy misconfiguration may group
all users under the same IP and/or reject legitimate HTTPS Origin headers.
Cloud configuration and real hosted behavior remain unverified.

Request limits use a bounded process-local sliding60-second window, keyed by the
server-observed client IP and group. Defaults: search120, profile/recommend/reset60,
agent10 requests/minute. Responses include429 and Retry-After. The map allows at
most10,000 active keys and refuses new keys while full. Expired keys are pruned.
These are request quotas, not financial caps, not persistent across restarts, and
not distributed. NAT users share limits. Health/static/docs remain exempt. Keep
one worker; separate workers would each have an independent allowance.

## Schema v3 and existing data

Back up any database before running a new server or ingestion CLI: initialization
migrates schema1/2 to3. Existing issue/profile IDs, vectors, embedding metadata,
recommendations and evaluation labels are preserved. The profile table is rebuilt
to remove global username uniqueness and add owner_session_id. Foreign-key checks
must pass before commit; failures roll back, with foreign-key enforcement restored.
Case-colliding legacy usernames or invalid references require operator review;
they are not silently dropped. Downgrading old code against schema3 is unsupported;
restore a pre-migration backup to roll back.

Existing profiles get NULL ownership and are inaccessible through user routes;
recreate them from the same browser to get an owned profile. Trusted local CLI and
evaluation services may still operate on legacy profiles without an HTTP session.
This is an intentional local-admin boundary, not a web bypass. Evaluation
preparation migrates its copied DB only; existing frozen bundles are untouched.
Do not attach arbitrary legacy profiles to the next anonymous visitor.

A safe first migration can be exercised on a NEW backup destination:

```powershell
.\.venv\Scripts\python.exe scripts/backup_database.py --source data/corpus-v2.db --destination data/session-v3-check/contribmatch.db
.\.venv\Scripts\python.exe -m contribmatch.database --path data/session-v3-check/contribmatch.db
```

The primary agent may already have created/tested that copy; do not overwrite it.
No reindex, new models, package installation or paid API calls are required.

## Validation and remaining gates

Offline tests exercise distinct sessions with the same GitHub username, foreign
profile/tool denial, cached-signal isolation, cookie forgery, idle/absolute expiry,
restart behavior, reset cascades, quota windows/capacity and safe DB errors.
Real v2 schema fixtures test migration data/vector preservation and rollback.
Desktop/mobile Edge and enabled-agent consent/fallback tests use synthetic data
and a fake provider. This does not establish hosted security, global spending
limits, individual-user accounts or multi-turn isolation (not yet implemented).
