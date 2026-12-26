# Task: source-backed flagship demo integration blueprint

Task ID: flagship-demo-blueprint-v1. STATIC / NOT RUNNABLE. Source inspection
and a reviewable design/implementation plan only; do not alter the website.
No Python/tests/installations/network/paid services or external communication.

## Goal and motivation

Translate existing backend capabilities into one coherent, understandable demo
journey: sample/own skills -> useful matches -> evidence-backed starter brief ->
saved first step -> optional mentor export. Identify actual frontend gaps from
source, not the assumption that everything is API-only. Existing app already has
sample-profile buttons, match explanations, live starter checks and saved progress.
Do not propose duplicates. Independent relevance and student-session evidence
remain pending; user paused human review. This task cannot prove usefulness.

Produce a precise, bounded implementation blueprint the user can approve before
any website redesign. Avoid another speculative feature list or backend hardening
project. No runtime code changes or hosting in this assignment.

## Baseline/allowlist

Exact HEAD/source SHA256/overlay state are in MANIFEST.json. At creation branch
fix/110-corpus-integrity HEAD 28d4a53; PR111 open with six green checks verified
locally by read-only GitHub inspection. A is committed; B and evaluation protocol
are applied uncommitted. Source bytes include them. Do not include/revert those
changes; publication after this snapshot may change revision without source drift.
Editable existing: planning/NEXT_ROADMAP.md (one short link only, preserve dates).
Explicit new deliverable: docs/flagship-demo-blueprint.md, absent at baseline.
Read-only: contribmatch/templates/index.html, contribmatch/static/app.js,
contribmatch/static/app.css, contribmatch/api/ui.py, contribmatch/api/search.py,
contribmatch/api/recommend.py, contribmatch/api/contributions.py,
contribmatch/models/schemas.py, scripts/browser_smoke/test_browser_smoke.py,
docs/workflow-verification.md, docs/reliability.md, pyproject.toml.
No other modifications. Omitted imports mean packet is not a runnable checkout.
Request narrow missing context instead of inventing contracts.

## Required source-backed analysis

1. Map each step of the actual current journey to JS function/DOM IDs, method,
   path, request fields, response fields and tests. Classify already surfaced,
   partially surfaced or API-only with source evidence. Account for local vs
   global search, sample presets, lazy live checks, session-owned saves, next
   steps, submission status and opt-in mentor export. Explain exactly what is
   currently unavailable rather than claiming all backend work is hidden.
2. Design one focused first increment using existing vanilla JS/templates/CSS:
   make the result-to-first-action flow easier to understand. Describe hierarchy,
   content, a desktop and mobile wireframe (text/SVG within Markdown if useful),
   accessibility/focus/keyboard behavior and the essential states only. No full
   design-system rewrite/framework/build pipeline. Estimate effort and identify
   dependencies honestly; do not promise user outcomes.
3. Specify data semantics in the proposed UI: scores are not probabilities;
   indexed snapshot vs live checked_at vs cached observed_at are distinct;
   missing/incomplete evidence is uncertainty, not an available badge. Preserve
   blocked/claimed/locked/archived/unverified precedence. Sources are clickable
   verified links, not inferred claims; no raw API implementation detail as copy.
4. Model async state transitions: loading, successful/empty/partial responses,
   429 Retry-After, safe 502/503/504, cancellation/timeout, stale response after
   filters/profile/global-mode changes, session expiry/reset, double-clicks and
   optimistic-save failure. Reuse existing request helpers where supported;
   identify actual gaps without inventing concurrency guarantees. No extra
   automatic GitHub reads per issue or automatic paid agent invocation.
5. State privacy/security invariants: untrusted issue text via safe DOM APIs,
   validated external links, session ownership, cookie/CSRF boundary, next-step/
   submission export opt-ins, no provider secrets exposed. Preserve existing
   consent and quota behavior. Do not invent authentication or new tracking.
6. Give exact narrow file allowlist for the FUTURE implementation and meaningful
   browser/API scenarios using existing smoke infrastructure. Include desktop/
   mobile and keyboard checks, malformed/missing evidence and stale-response
   scenarios. Distinguish existing coverage from proposed tests. No execution or
   assertions of successful browser verification.
7. Separate deployment prerequisites from implementation: hosting was deferred.
   List user decisions needed (host, environment, cost approval) without provider
   recommendations, prices, external research or deploying. State what can be
   checked offline versus a real hosted smoke. No new deployment architecture.
8. Prioritize at most three subsequent increments, with the first fully scoped;
   each must address an observed source/UI gap or pending human evidence. Explicit
   stop condition: do not add ranking heuristics/language quotas/empty-body bans
   based on a single weak issue. Record independent reviewer and student evidence
   as pending, never generate substitute ratings.

## Deliverables and acceptance

Return proposal.patch limited to the new blueprint (target <=250 lines) and a
short roadmap link. Return REVIEW.md with task_id/snapshot_id, baseline hashes,
actual symbols/contract references, existing vs proposed behavior, assumptions,
unresolved decisions and honest verification status. The blueprint must be
sufficient to form a focused subsequent implementation packet without another
broad architecture discussion. Do not return product-code patches yet, invent
metrics, duplicate existing functionality or broaden architecture. New features,
website modifications, paid access and hosting require the user's next instruction.
