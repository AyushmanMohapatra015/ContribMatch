# Restricted deployment preparation — deployment deferred

Finish local acceptance first. No cloud resources have been provisioned, no host
or billing tier is selected, and no hosting charges are authorized by this
document. Review actual service and persistent-disk pricing, available credits,
and post-credit charges directly with your chosen provider before creating
anything.

## Local Compose vs. hosted restricted demo

Do not treat `compose.yaml` as a hosted configuration:

- **Local `compose.yaml`:** binds `127.0.0.1:8002:8000` (localhost-only), mounts
  `./data/docker-seed:/data`, sets `HF_HUB_OFFLINE=1`, and leaves
  `RESTRICTED_DEMO`, `HOSTED_MODE`, `SESSION_SECRET`, and `COOKIE_SECURE` unset
  (dev defaults).
- **Hosted restricted demo:** runs a single container instance (`--workers 1`)
  behind HTTPS ingress with persistent storage at `/data` and the full
  restricted-demo + hosted-mode environment set below.

## Required hosted restricted-demo environment

Enter secrets only in the host's secret store (never Git, Docker build
arguments, logs, or chat). Use placeholders below; never use example values:

- `DATABASE_PATH=/data/contribmatch.db`
- `RESTRICTED_DEMO=true` (enforces `DEMO_ACCESS_PASSWORD` >= 32 chars and
  `AGENT_ENABLED=false` at startup)
- `DEMO_ACCESS_PASSWORD=<host-secret-min-32-chars>`
- `HOSTED_MODE=true` (operator-set flag; not auto-detected from `--host 0.0.0.0`;
  enforces `SESSION_SECRET` >= 32 chars and `COOKIE_SECURE=true` at startup)
- `SESSION_SECRET=<persistent-host-secret-min-32-chars>` (without a persistent
  value, every restart generates an ephemeral key and invalidates cookies with `401`)
- `COOKIE_SECURE=true` (requires HTTPS)
- `AGENT_ENABLED=false` (keep all LLM provider API keys unset)
- `LANGSMITH_TRACING=false`
- `HF_HUB_OFFLINE=1` (`Dockerfile` does not set this by default; pair it with
  runtime `local_files_only=True` as defense-in-depth against runtime Hub calls)
- `EMBEDDING_PREPARE_ON_STARTUP=false` (default lazy loading) or `true` (opt-in
  startup preparation; see startup-preparation requirements below)

Use HTTPS and sign in with username `demo` and the configured password. The
shared password is an entry gate only, not per-user identity; anonymous V2
sessions (`cm_session`) separately scope profiles, recommendations,
  contributions, and agent history (see [sessions](sessions.md)). Use synthetic/public
demo profiles only; never upload a personal database.

## Pre-deployment blockers and runtime boundaries

1. **HTTPS reverse-proxy trust (`Origin` and client IP):** `Dockerfile` starts
   Uvicorn with `--host 0.0.0.0 --port ${PORT:-8000} --workers 1` without explicit
   proxy-trust flags. This does not establish that proxy handling is disabled:
   inspect the deployed Uvicorn version, defaults and `FORWARDED_ALLOW_IPS`.
   If a TLS-terminating proxy is not trusted, an HTTPS browser `Origin` can
   disagree with the HTTP scheme seen by `session_boundary`, causing mutation
   requests to return `403`. Missing trusted client-IP forwarding can also group
   clients under the proxy IP. Configure trust only for known proxy peers and
   verify forwarded scheme, preserved public Host and client IP on the chosen
   deployment. Do not use unrestricted trust on a directly reachable backend.
2. **Health probe method (`GET` only):** `admin.py` registers `GET /api/v1/health`
   only (no `HEAD` route, even though `demo_access` exempts `GET`/`HEAD` for that
   path). Configure host health probes to send `GET /api/v1/health` (unauthenticated,
   aggregate status only), or add a `HEAD` handler in a separate runtime change.
   `embedding_model_loaded` reports actual `encoder._model` presence, not a
   separate readiness flag.
3. **Opt-in `EMBEDDING_PREPARE_ON_STARTUP=true`:** Awaits one fixed-string CPU
   encode and finite 384-d vector validation in a worker thread before ASGI
   `yield`. This shifts model import and construction to startup; it does not
   reduce total compute or prove hosted performance. `/api/v1/health` is
   unreachable until `yield`, and `Dockerfile`'s `HEALTHCHECK --start-period=30s`
   does not alone determine the failure deadline: interval, retries and any host
   probe policy also matter. Docker healthchecks mark health status; a host or
   orchestrator may separately act on failures. Slow startup can exceed that
   policy (local recorded runs varied from ~8.2s to ~54.0s; do not treat those as
   a universal hosted grace period). Failed preparation fails startup closed
   with a fixed safe error rather than falling back to heuristic mode; process
   cancellation closes caches but Python cannot forcibly kill a running
   model-loading thread.
4. **Build-time vs. runtime model cache:** `Dockerfile` downloads the public
   `sentence-transformers/all-MiniLM-L6-v2` model into `/opt/models` during image
   build (`chown -R app:app /data /opt/models`, `uid 10001`). Runtime model
   downloads are prohibited (`local_files_only=True` and `HF_HUB_OFFLINE=1`).
   `.dockerignore` uses an allowlist so `.env`, `.git`, local DBs, and `.venv`
   stay out of the build context.
5. **Single worker, memory, and `/data` volume lifecycle:** Keep `--workers 1`
   and a single instance (`RateLimiter` and `GitHubReadCache` are process-local;
   SQLite WAL is local-disk storage; each worker loads its own model copy).
   Verify `uid 10001` can create and write `/data/contribmatch.db` and SQLite
   WAL sidecars on the runtime mount (image-time `chown` does not apply to a
   mounted host volume).
   - **New empty `/data` volume:** startup initializes an empty schema
     (`issues_count=0`, `indexed_issues_count=0`); run public demo ingestion and
     embedding at runtime from the host shell (never copy local private data into
     the image).
   - **Already-initialized `/data` volume:** startup preserves existing issues,
     profiles, and unexpired sessions if `SESSION_SECRET` is unchanged, and
     prunes expired sessions.
   - **Backups:** use WAL-safe SQLite backups (e.g., SQLite backup API); never
     treat raw file copying during active SQLite writes as a safe backup.

## Evidence required before selecting a host or tier

Historical local offline container results (`2 GiB` offline gate passed at
`904.63 MiB` peak; `512 MiB` headroom gate failed; see
[container memory](v2-container-memory.md) and [memory results](memory-results.md))
do not establish hosted capacity, startup-prepared RAM usage, or pricing.
Review pricing and obtain approval before provisioning anything. Before claiming
the chosen deployment is ready, collect the following in an approved isolated
hosted trial:

- Measured container RAM and startup duration with the chosen
  `EMBEDDING_PREPARE_ON_STARTUP` setting and `--workers 1`.
- Confirmed `GET /api/v1/health` probe compatibility and startup grace window.
- Confirmed trusted HTTPS reverse-proxy forwarding (`Origin` mutation check and
  per-client IP behavior).
- Confirmed `/data` write permissions for `uid 10001`, restart persistence, and
  WAL-safe backup/restore procedure.
- Verified provider pricing, credits, and hard spend limits.

Hosting execution, billing selection, proxy verification, mounted-volume
permissions, and restart verification are PENDING.

Historical provider references recorded on 2026-11-28 (not revalidated by this
audit and not a host recommendation):

- https://render.com/docs/docker
- https://render.com/docs/disks
- https://render.com/docs/health-checks
- https://render.com/docs/configure-environment-variables

## V2-06 session ownership

The shared-demo gate remains available, with the paid agent disabled in
restricted mode. Anonymous per-session ownership additionally protects profiles,
contributions, and profile-based recommendations/agent evidence (see
[sessions](sessions.md)). Hosted operators must set `HOSTED_MODE=true`, a persistent
random `SESSION_SECRET` of at least 32 characters, and `COOKIE_SECURE=true`
behind HTTPS before serving real data. This does not verify GitHub identity or
make paid public access deployment-ready.
