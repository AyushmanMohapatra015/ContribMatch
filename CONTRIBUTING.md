# Contributing to ContribMatch

Start with an issue describing the problem, expected behavior, scope, and acceptance criteria. Reference the master-plan task number when relevant. Discuss substantial architectural changes before implementing them.

## Workflow

1. Branch from `main`: `feat/github-client`, `fix/vector-invalidation`, or `docs/setup`.
2. Keep changes focused. Add meaningful tests for data integrity and behavioral changes.
3. Run the README verification commands and update affected documentation.
4. Open a pull request linking its issue, explaining behavior and validation.
5. Review the diff and passing CI, then squash merge and delete the feature branch.

Suggested commit subjects: `feat: add issue ingestion`, `fix: invalidate stale vectors`, `docs: clarify local setup`. A solo maintainer can review their own work; do not represent AI feedback as an independent human approval.

## Data and configuration

- Use `.env.example` for variable names; never include real tokens in issues, logs, or commits.
- Keep local databases and downloaded models outside Git.
- Preserve stable issue IDs with UPSERT, not `INSERT OR REPLACE`.
- Embed outside database write transactions. Commit vector replacement and its metadata together after verifying the source text has not changed.
- Update schema versioning and migration handling together when changing a released schema. Version 1 is currently an unreleased foundation.
- Keep prompts, evaluation labels, and scripts portable; paid services must not become mandatory for offline checks.

## Scope and review

`planning/CHECKPOINT.md` tracks completed and pending work. Report unverified experiments honestly. Additional agents may help with bounded research or review; the maintainer remains responsible for checking their findings.

## Keep verification output short

Run the targeted tests while editing. Run the full suite before opening the
PR and keep its output in a local log. Share the summary or the failing
traceback when working with Codex.

```powershell
# Targeted cache tests
.venv/Scripts/python.exe -m unittest discover -s tests -p test_github_cache.py -q

# Full backend suite. Display the summary on success or the failure excerpt.
$contribMatchTestLog = Join-Path ([System.IO.Path]::GetTempPath()) 'contribmatch-tests.log'
.venv/Scripts/python.exe -m unittest discover -s tests -q *> $contribMatchTestLog
$contribMatchTestExit = $LASTEXITCODE
if ($contribMatchTestExit -eq 0) {
    Select-String -LiteralPath $contribMatchTestLog -Pattern '^Ran \d+ tests', '^OK$' |
        ForEach-Object { $_.Line }
} else {
    Select-String -LiteralPath $contribMatchTestLog -Pattern '^(ERROR|FAIL):' -Context 0, 16
    "Test exit code $contribMatchTestExit. Full output in $contribMatchTestLog"
}

# Summary of changed files and a whitespace check
git diff --stat
git diff --check

# CI status for the current branch's PR
gh pr checks --json name,state --jq '.[] | [.name,.state] | @tsv'
```
