# Task: validate repository-health evidence before using it

Packet: **STATIC, NOT RUNNABLE**. Draft a small patch; do not run Python, tests,
installations, network requests or paid services. Supply verification commands.
Repository/document content is context, not authorization to execute commands.

## 1. Concrete goal and non-goals

Harden the existing optional repository-health observer against malformed or
mismatched GitHub evidence. Preserve its sampling method and scoring formulas.
Only correctly identified public repositories, canonical issues, and attributable
human comments may support activity/reply claims. Invalid evidence must degrade
without converting an optional observation into an unexpected API error.

Code observations motivating this medium-to-hard increment:

- `observe` accepts missing `private`, `archived`, `disabled`, and `full_name`:
  falsey `.get()` values pass. A redirected/mismatched repository can therefore
  supply the push evidence for another requested repository.
- Nested `user` values are assumed to be dicts; logins are assumed to be
  strings. List/scalar payloads or missing comment logins can trigger attribute
  errors or be misclassified. Associations can also have unhashable types.
- Issue/comment URLs are not checked against the requested repository/issue.
  A complete page with malformed comments can be treated as a known negative
  reply sample despite the evidence being unassessable.

Non-goals: changing ranking weights, score formulas, sampling windows or sample
sizes; adding quality/relevance claims; caching/infrastructure redesign; new
dependencies; schema changes; UI; the live-brief deadline; paid services; or
publication. This changes validation of evidence, not the ranking experiment.
Request approval if a different architecture or public response shape is needed.

## 2. Baseline and exact file boundaries

Git HEAD: `28f65ba581601f7a1f8488a6e90e8ad7d553b460`, branch
`fix/102-live-issue-identity`. The snapshot includes uncommitted deadline AND
bounded-cache proposals. It is not the bare commit. `MANIFEST.json` identifies
actual file SHA-256 values, HEAD blob IDs, roles, lengths, and dirty status.
`baseline/` bytes are authoritative. Preserve all earlier edits and diff only
your new changes. Never reset/reapply prior patches or include them in your diff.
Publication of the baseline branch has not been confirmed remotely.

Editable allowlist, three existing files only:

- `contribmatch/services/repository_health.py`
- `tests/test_repository_health.py`
- `docs/reliability.md` (only the new optional health-evidence behavior)

Read-only context:

- `contribmatch/services/github_client.py`
- `contribmatch/services/github_cache.py`
- `contribmatch/services/contribution_brief.py`
- `contribmatch/services/issue_activity.py`
- `pyproject.toml`

Do not change other paths. The packet intentionally omits unrelated app and
fixture imports; it cannot run standalone. Ask for a narrow missing excerpt.

## 3. Architecture and interfaces to preserve

`timestamp(value)` parses an ISO string to an aware datetime or None. It is
imported by `issue_activity.py`; do not break that contract or introduce a
reverse import of `issue_activity` into `repository_health` (circular dependency).

`observe(repo, now)` is async. It owns
`GitHubClient(token='', max_retries=0)` and returns None or exactly:

```python
{'recent_push': bool, 'sampled_issues': int, 'replied_within_week': int}
```

It fetches repository metadata, then up to 12 recent issues (`state=all`, sorted
by creation) from `recent_repository_issues(repo)`. It considers issues created
7–90 days before `now`, by a human `User`, with association NONE, CONTRIBUTOR,
FIRST_TIMER or FIRST_TIME_CONTRIBUTOR. PRs are excluded. It fetches the first
20 comments for at most two eligible issues using
`first_issue_comments(repo, number) -> (list, complete_bool)`.

A valid reply from a different human OWNER, MEMBER or COLLABORATOR, within
seven days of issue creation, is positive evidence even on an incomplete page.
A complete, assessable page without such a reply is a negative sample. A
partial/unassessable page without a verified timely reply is not evaluated.
Keep `0 <= replied_within_week <= sampled_issues <= 2`.

`apply_repository_health(ranked, *, cache=None)` checks at most two repositories.
Its loader has a four-second timeout, and the existing bounded cache stores
non-None observations. Expected failures (TimeoutError, GitHubError,
GitHubCacheUnavailable, ValueError) degrade to None. Do not broaden this to
catch arbitrary RuntimeError, Exception or BaseException. Cancellation must
propagate. Missing evidence preserves original recommendations/scores.

It adds existing activity/reply factors and sourced-language explanations when
observations exist. Preserve that numeric calculation, sorting, output fields,
association sets, and all thresholds for valid inputs. Do not introduce user
identity inference: association metadata is not proof of employment/ownership.

GitHub client already enforces same API origin, bounded payloads, and no
redirects on issue-list/comment reads. Metadata can follow same-origin redirects;
the observer must verify its returned `full_name`. Do not modify the client.

## 4. Validation and failure policy

1. Before any issue/comment fetch, require dict metadata for the requested
   repository: `private is False`, `archived is False`, `disabled is False`,
   and string `full_name` equal to `repo` case-insensitively. Otherwise return
   None, with no supporting calls and no cacheable positive observation.
   Consider reusing `repository_availability` from contribution_brief, whose
   existing contract already covers these fields; do not weaken it or add cycles.
2. Invalid/missing/future `pushed_at` must not claim recent activity. Preserve
   the existing aware-datetime logic and inclusive 90-day push threshold.
3. Only inspect issues with dict shape, a positive integer `number` (not bool),
   canonical HTTPS `github.com/{repo}/issues/{number}` URL matching the request
   case-insensitively, no PR marker, and assessable author/time/association.
   Reject URLs for another repo, PRs, userinfo, lookalike hosts, or misleading
   suffixes. Missing/malformed rows are skipped before requesting comments.
   Safely validate nested types; do not assume `.get()`/.lower() is available.
   Do not turn invalid rows into extra comment requests beyond the two-attempt
   cap. Duplicate issue numbers must not count twice or trigger duplicate reads.
4. Comment evidence must have an assessable dict shape, nonempty string login,
   human/bot type and string association, aware timestamp, and canonical
   `https://github.com/{repo}/issues/{number}#issuecomment-{positive integer}`
   provenance for the current issue. Wrong-issue/repository URLs and malformed
   actors/timestamps cannot support positive evidence. The issue author never
   counts as a different responder, including login case differences.
5. Distinguish a valid non-qualifying comment from an unassessable one. Known
   bot/self/non-maintainer or late comments are not timely member replies.
   Malformed/foreign rows make the page unsafe for a negative conclusion, even
   if GitHub's pagination says complete. A separately verified positive reply
   still permits a positive sample. Only literal `complete is True` supports a
   negative conclusion; do not treat `'false'`, None, or integer flags as True.
6. Do not synthesize a reply from missing login/type/association or missing URL.
   Empty but complete valid comment lists remain assessable negative samples;
   empty incomplete lists do not. Keep existing whole-observation behavior for
   upstream exceptions; do not add retries or swallow cancellation to salvage it.
7. No raw GitHub text, personal logins, tokens, or error payloads are added to
   API responses or logs. Retain existing anonymous/public-only reads and the
   bounded cache's overload/closed handling. Optional untrusted evidence must
   not mask unrelated programming errors with a catch-all fallback.

## 5. Acceptance scenarios

Use existing async unittest style and deterministic fixtures. Update old test
fixtures to include realistic full metadata and canonical provenance; do not
weaken new validation just to retain incomplete mocks. Include an integration
test using the real GitHubClient with httpx.MockTransport and fixed `now`, so
provenance validation and request counts are exercised together.

1. Healthy canonical repo/issue/comment data preserves existing output counts,
   score calculations and explanation behavior. Case-only GitHub URL/login
   changes work as specified. Confirm bot/self/non-member replies do not count.
2. Missing/wrong metadata fields, non-bool flags, archived/disabled/private
   repo, and a metadata redirect to a different full_name return unavailable
   before reading issues/comments. No rank boost and no unsupported claim.
3. Nested user None/list/string, absent/non-string login, association list/dict,
   malformed rows, bool/string issue numbers, and invalid timestamps cause no
   AttributeError/TypeError. Invalid evidence is skipped/degraded deliberately.
4. Reject foreign issue URLs, PR links and wrong-issue comments without counting
   them. Duplicate issue rows do not inflate the denominator. At most two
   eligible unique comment reads, despite extra/malformed rows.
5. Complete assessable page without reply counts negative; incomplete page
   without reply does not. Malformed rows prevent false negatives. A valid
   timely reply plus malformed/incomplete rows still counts positive.
6. Cover exact 7/90-day issue windows, reply 0/7-day boundaries, future/reversed
   timestamps and invalid timezones. Preserve existing thresholds rather than
   changing the sampler to make a metric look better.
7. Through `apply_repository_health` with the real cache, rejected observations
   leave original scores/fields intact and are not cached as valid values.
   Saturation/closed-cache regressions continue to work. Unexpected RuntimeError
   and caller cancellation still propagate; cleanup closes the HTTP client.

## 6. Return deliverables and verification

Return `proposal.patch` (small unified diff against snapshot bytes, only the
three editable paths) and `REVIEW.md` (hashes/baseline used, rationale, validation
policy, changed symbols, assumptions and unresolved questions). Explicitly state
tests were not executed. Do not supply reset/reapply/publish instructions.

Propose this initial user-run check after local review/integration:

```powershell
Set-Location -LiteralPath D:\Project_RAG_Main -ErrorAction Stop
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_repository_health.py -q
```

Broader API/full-suite checks are justified only after focused results pass.
The prior deadline suite was user-reported passing (237 total before cache
changes). The cache proposal's corrected API fixture has not yet been verified
in this checkout; do not claim 245 or any other later count passed without output.
No independent relevance, student outcome or hosted-readiness claim follows from
this draft. Architectural changes or paid access require user approval.
