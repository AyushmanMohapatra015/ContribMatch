# MVP acceptance checklist

| Check | Evidence/status | Next action |
|---|---|---|
| Core offline workflows | 77 tests passed including restricted-demo boundary | Verify current PR CI |
| Ingest/index volume | 752 issues and vectors recorded in checkpoint | No repeat ingestion required |
| Real local model | Indexing/profile/search and Docker workloads recorded | Preserve limitations of synthetic browser tests |
| Docker build and memory | Agent-disabled 2GiB/512MiB workloads passed | Rebuild after production-code changes before deployment |
| Browser desktop/mobile | All four scenarios passed in installed Edge | Chromium/other browsers not verified |
| Real GitHub profile UI | Pending browser execution | Test with public username when online |
| Live agent backend | Nebius CLI and HTTP passed previously | No paid rerun merely for this checklist |
| Enabled-agent browser UI | Pending | Verify separately before claiming browser coverage |
| Evaluation | 150 AI-assisted diagnostic labels complete | No independent human-quality claim |
| Restricted-demo access | Password boundary tested locally | Confirm HTTPS and secret configuration at deployment |
| Hosted service and persistence | Deferred by user | Deploy last; verify restart with synthetic marker |
| Documentation | Architecture, browser and deployment instructions included | Keep pending checks explicit |

A local MVP and a hosted release have different completion gates. No live URL,
production readiness, or independently validated ranking gain is claimed.
