> Historical MVP audit. For current V2 status use
> [the release checklist](final-acceptance-checklist.md). The original ownership,
> single-turn and shared-profile descriptions below are superseded by V2
> session ownership, spend controls and bounded conversation memory.

# Reviewed MVP readiness audit

Primary-agent review of Agent 2's draft, 2026-11-28. The original draft remains
in its isolated worktree; this document contains accepted conclusions only.

## Deployment boundary

The local application has no individual-user ownership/isolation or per-user
quotas. Recommendation responses include profile data; sequential profile IDs
can be enumerated by callers with access. Recommendation history is not exposed
by that endpoint. Unrestricted public deployment is not ready.

Optional restricted-demo mode now requires a shared Basic-auth password of at
least 32 characters and forces the paid agent off. It protects UI, static files,
API data and docs; GET/HEAD /api/v1/health remains available for health probes.
This is a trusted-reviewer gate over HTTPS, not multi-user authentication or
per-profile privacy. Anyone with the password shares access to demo profiles.
Use synthetic/public demo data only. No cloud deployment is performed yet.

## Corrections to the original audit

- Conservative llm_available=false is documented, not a confirmed regression.
- Single-turn agent requests deliberately reject thread_id; memory is deferred.
- total_results deliberately counts returned rows.
- Python dict insertion order is guaranteed in supported versions; explicit
  weight naming would be a maintainability improvement, not a runtime defect.
- Docker urlopen checks fail on HTTP errors; internal 0.0.0.0 binding is correct.
- Docker restart policies do not restart a merely unhealthy running process.
- The 752-issue/index gate already passed; do not repeat ingestion to prove it.
- Live Nebius CLI and HTTP success were recorded. Browser agent flow is distinct.
- Render native Basic-auth support was not established; use application gating.
- Allowed-host/origin checks alone do not authenticate users.
- AI-assisted metrics remain a diagnostic, not independent human validation.

## Accepted remaining work

The four opt-in Edge browser scenarios passed locally. Verify real GitHub-profile and enabled-agent
browser flows separately if those are included in release claims. Final hosting,
persistent disk permissions, restart persistence and billing remain unverified.
The user has explicitly deferred deployment until the local MVP is finished.

## V2-06 implementation supersedes the original ownership finding

Session-bound profiles, recommendation access and agent tools are implemented
locally with expiry/reset and bounded per-IP quotas. V2-07 adds a persistent
SQLite allowance for HTTP agent calls; see docs/sessions.md and
docs/agent-spend-controls.md. Hosted verification and provider-side billing
behavior remain outstanding; unrestricted public operation is not claimed ready.
