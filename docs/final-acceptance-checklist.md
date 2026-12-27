# V2 release acceptance checklist

Current review: 2026-11-29 (static deployment-readiness audit addendum: 2026-12-27,
source snapshot `75216e8`; locally integrated readiness squash `5e04ca0`, PR #121).
The audit did not execute runtime or hosted checks. This table supersedes historical
MVP-only counts. Functional implementation, measured recommendation quality and
hosted operation have separate gates. Open PRs are not assumed merged.

| Check | Evidence/status | Remaining action |
|---|---|---|
| Core workflows / isolation / budgets / memory | 158 offline tests; PR #34 six-job foundation/browser CI PASS | Preserve these checks for subsequent changes |
| Expanded corpus | 3,685 stored; 3,007 open indexed in V2 workload copies; 15-repo configuration | Explicit refresh when needed; counts are snapshot evidence |
| Real CPU model | V2 Docker cold/warm search, filters and recommendations exercised | No model/runtime replacement justified by these checks |
| 2 GiB local Docker | Offline full-app gate PASS; 904.63 MiB peak; zero OOM/swap | Hosted, startup-prepared (`EMBEDDING_PREPARE_ON_STARTUP=true`), and real-provider overhead remain unverified |
| 512 MiB local Docker | Workload completed, headroom gate FAIL; cap-pressure events | Do not approve this capacity for the tested workload |
| Browser desktop/mobile | Linux Chromium and Windows Edge CI PASS in PR #34 | Controlled agent responses are not live-provider proof |
| Session/profile ownership | API/tools/reset/expiry and cookie boundaries tested | Verify persistent `SESSION_SECRET`, `HOSTED_MODE=true`, `COOKIE_SECURE=true`, and trusted Uvicorn proxy headers (`Origin`/client IP) when hosted |
| Agent memory/context/spending | Real graph with scripted model, owned history, bounded public context and persistent HTTP spend ledger tested | Provider hard-stop behavior is a separate account control |
| Live agent backend | Earlier Nebius CLI/HTTP succeeded; dedicated V2 ledger has one reconciled successful request | Visual live-provider browser success still needs direct evidence |
| Human dev evaluation | 36/36 dev pairs rated, all human_ai_assisted | Independent human validation still pending |
| Ranking ablations / final sample | H2/H3 variants rejected; expanded final pool complete, all 40 judgments AI-assisted | Retain frozen production; independent qualified review remains unverified |
| Evaluation reporting | Dev and expanded final-pool values/provenance documented | No independent quality or full-index recall claim |
| Deployment / HTTPS / disk / restart | User-deferred; static audit identified proxy-trust, GET probe, offline-env and startup-policy verification requirements; no hosted failures established | Verify proxy/probe config, review billing/credits, configure full hosted env ([deployment](deployment.md)), verify `uid 10001` `/data` persistence and WAL-safe backups |
| Final demo / release | [Local demo script](demo.md) ready | Capture the final walkthrough using synthetic profile data |

No hosted URL, unrestricted public readiness, security certification, or
independently measured ranking improvement is claimed. See
[memory evidence](memory-results.md), [evaluation report](evaluation-report.md),
[browser checks](browser-smoke.md) and [deployment preparation](deployment.md).
Assisted evaluation is complete; independent review and hosted operation remain
separate unverified gates.
