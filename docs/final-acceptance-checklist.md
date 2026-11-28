# MVP acceptance checklist

| Check | Evidence/status | Next action |
|---|---|---|
| Core offline workflows | 77 tests passed including restricted-demo boundary | PR #15 CI passed; verify this follow-up PR |
| Ingest/index volume | 752 issues and vectors recorded in checkpoint | No repeat ingestion required |
| Real local model | Indexing/profile/search and Docker workloads recorded | Preserve limitations of synthetic browser tests |
| Docker build and memory | Latest image rebuilt; 2GiB workload/auth/restart passed | Latest 512MiB test not run; older result applies to older image |
| Browser desktop/mobile | All four scenarios passed in installed Edge | Chromium/other browsers not verified |
| Real GitHub profile UI | Passed in Edge against rebuilt container, real GitHub and CPU embeddings | Copied database only |
| Live agent backend | Nebius CLI and HTTP passed previously | No paid rerun merely for this checklist |
| Enabled-agent browser UI | Consent/partial/fallback passed with fake provider | Live-provider success UI remains unverified |
| Evaluation | 150 AI-assisted diagnostic labels complete | No independent human-quality claim |
| Restricted-demo access | Password boundary tested locally | Confirm HTTPS and secret configuration at deployment |
| Hosted service and persistence | Deferred by user | Deploy last; verify restart with synthetic marker |
| Documentation | Architecture, browser and deployment instructions included | Keep pending checks explicit |

A local MVP and a hosted release have different completion gates. No live URL,
production readiness, or independently validated ranking gain is claimed.

## V2-06 verification — 2026-11-28

107 offline tests, all4 Edge scenarios and enabled-agent consent/partial/fallback
passed with fake provider. Session ownership, reset/expiry, quotas and v2/v3 schema
preservation verified. Real expanded-corpus migration was tested on a NEW copy;
original DB/evaluations untouched. Hosted settings/proxy/security remain unverified.
