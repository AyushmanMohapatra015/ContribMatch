# Evaluation and demo evidence protocol

Organizer protocol for collecting independent relevance judgments and small beginner practice-session observations using existing ContribMatch tooling. Preparation of this protocol is **not** study completion; actual humans must judge issues and attempt tasks.

## 1. Research questions, study separation, and unknowns

Keep each study track separate. Do not pool results across tracks or claim statistical significance from small samples.

| Track | Narrow research question | Supported tool / flow | Scope limit |
| --- | --- | --- | --- |
| A. Frozen fixed-pool reranking | Within identical eligible GitHub issue pools (90 unlabeled pairs, 3 synthetic beginner profiles), does ContribMatch reranking surface more relevant/achievable issues than GitHub order? | `global-eval-dev.json`, `eval.label`, `eval.run` | Same-pool reranking only; no full-index recall or student outcomes. |
| B. Live mixed-language capture | On one synthetic beginner profile (`Python Rust pytest`), which clear-fit issues are unique to the Rust query, where do they rank (or get dropped/capped), and how do the two top-five lists compare on fit and feasible first steps? | `capture_global_live` (v2), `report_global_live` | GitHub baseline is primary-query top five while endpoint uses both pools; NOT a same-pool ranking test and cannot prove semantic relevance, causal gain, fair language balance, or student success. |
| C. Beginner practice session | Using current supported local/API flows, can a beginner pick an issue, name a concrete first action, attempt it within a fixed window, and resume saved progress if relevant? | Existing discovery, brief, saved progress, live check, and mentor export flows (`workflow-verification.md`) | Usability/feasibility observation only; not a ranking study or causal proof. |
| D. Hosted verification & UI | Deferred; keep out of Tracks A–C. | None in this protocol | Browser redesign and hosted deployment remain deferred. |

Current unknowns: independent human relevance ratings (Tracks A and B), observed beginner first-step attempts and blockers (Track C), and hosted deployment behavior (Track D).

### Pre-session readiness checklist

- **Artifact versions:** Confirm `data/evaluation-v1/global-eval-dev.json` is untouched before copying for Track A. Use fresh protocol v2 (`capture_id` bound) directories for new Track B captures. Leave historical `data/evaluation-v1/global-live-mixed-20261226T073818` untouched (it may be legacy v1; never rewrite or retrofit `capture_id`).
- **Environment & API access:** Confirm `.venv\Scripts\python.exe`, cached CPU embedding model (needed for `capture_global_live` / `prepare_global`), anonymous public GitHub API reachability (paid agent disabled), and current supported local/API flows (`docs/workflow-verification.md`). No new endpoints, telemetry, credentials, or auth changes.
- **Human organizer actions:** Recruit independent reviewers/participants manually (no automated outreach), assign separate pseudonymous IDs (`reviewer_id` vs. `participant_id`), verify `capture.json` and rankings are excluded from blind packets, and confirm no live commands run automatically.

## 2. Organizer PowerShell workflow (USER-RUN)

None of the commands below were executed during preparation. Run from the repository root (`D:\Project_RAG_Main`). Always quote paths, check target paths before writing, and never export credentials, cookies, or raw databases.

### Option A — Frozen fixed-pool study (`global-eval-dev.json`)

Do not rerun `prepare_global` against `global-eval-dev.json` (it refuses to overwrite). Copy the frozen file once per reviewer so `eval.label` edits do not collide.

```powershell
# [USER-RUN | offline] Create one working copy per independent reviewer (guard against overwrite)
$src = "data/evaluation-v1/global-eval-dev.json"
$rev1 = "data/evaluation-v1/global-eval-dev-reviewer-01.json"
if (Test-Path $rev1) { throw "Refusing to overwrite existing file: $rev1" }
Copy-Item $src $rev1

# [USER-RUN | offline] Blind labeling (omit --assisted; global_fixed_pool requires source=human)
.\.venv\Scripts\python.exe -m contribmatch.eval.label --data "$rev1" --split dev --rater-id "reviewer-01"

# [USER-RUN | offline] Run after all 90 pairs are rated (writes UTF-8 JSON report per reviewer file)
.\.venv\Scripts\python.exe -m contribmatch.eval.run --data "$rev1" --split dev --output "data/evaluation-v1/global-eval-dev-reviewer-01-report.json"
```

- Optional `eval.label` flags: `--batch` (shows all unrated items, confirms with `yes` and writes a pre-batch backup) and `--preview-chars 1500`.
- Only if creating a brand-new frozen split: `[USER-RUN | network + cached CPU model]` `.\.venv\Scripts\python.exe -m contribmatch.eval.prepare_global --split dev --output "data/evaluation-v1/global-eval-dev-new.json"`.
- **Retain:** original untouched `global-eval-dev.json`, each completed `global-eval-dev-<reviewer_id>.json`, and each `*-report.json`.

### Option B — Fresh protocol v2 live mixed-language study

```powershell
# [USER-RUN | network + cached CPU model] Capture into a brand-new directory
$outDir = "data/evaluation-v1/global-live-mixed-$(Get-Date -Format yyyyMMddTHHmmss)"
if (Test-Path $outDir) { throw "Refusing to overwrite existing directory: $outDir" }
.\.venv\Scripts\python.exe -m contribmatch.eval.capture_global_live --output "$outDir"

# [USER-RUN | offline] Copy blank CSV per reviewer (NEVER share capture.json)
foreach ($id in @("reviewer-01", "reviewer-02")) {
  $sheet = "$outDir/$id.csv"
  if (Test-Path $sheet) { throw "Refusing to overwrite: $sheet" }
  Copy-Item "$outDir/review-answers.csv" $sheet
}

# [USER-RUN | offline] Summarize after actual completed CSVs return (report_global_live writes stdout)
.\.venv\Scripts\python.exe -m contribmatch.eval.report_global_live "$outDir/capture.json" "$outDir/reviewer-01.csv" "$outDir/reviewer-02.csv" | Set-Content -Encoding utf8 "$outDir/report.json"
```

- **Legacy v1 note:** Default reporting rejects v1 captures. Only for untouched historical v1 folders (which may include `data/evaluation-v1/global-live-mixed-20261226T073818`), pass `--allow-legacy-unbound`; output records `binding_status: "legacy_unbound"` and `capture_id: null`.
- **Retain:** private `capture.json`, `review.txt`, blank `review-answers.csv`, each returned `reviewer-*.csv`, and `report.json`.

## 3. Reviewer invitation and instructions (draft text only)

*Organizer sends manually with `review.txt` and one copied CSV (Track B) or via the `eval.label` prompt (Track A). Never send `capture.json`, ranks, scores, or query language attribution. At least two independent reviewers is a practical target for surfacing disagreements, not statistical proof or authenticated identity.*

> **Subject:** Independent blind issue review for ContribMatch
>
> Please review the attached numbered issue packet (`review.txt`) and fill in your copy of the CSV independently—do not compare answers with anyone else before returning it.
>
> - **Identity & packet binding:** Enter your assigned pseudonymous `reviewer_id` (e.g., `reviewer-01`) on every answered row. Do not edit `capture_id` or `question` on any row, including blank rows.
> - **Relevance (`relevance`):** `0` = unrelated, `1` = partial fit, `2` = clear fit, `?` = insufficient evidence.
> - **Feasible first step (`feasible_first_step`):** `yes`, `no`, or `?`.
> - **Action or blocker (`action_or_blocker`):** Required for `yes` (name one concrete first action) and `no` (record the visible blocker); optional for `?`.
> - **Evidence or state change (`evidence_or_state_change`):** Cite the issue/repo evidence used and note if the issue closed, gained an assignee, or changed since capture.
> - **Skipped / unknown items:** Leave both `relevance` and `feasible_first_step` blank for unanswered rows (never enter `0` as a placeholder); use `?` when evidence is insufficient.
> - *(If running Track A via `eval.label` instead: use `0` irrelevant, `1` tangential/unclear, `2` relevant and plausibly achievable, `3` strong fit with a clear starting point; `f` expands full text, `s` skips, `u` undoes in-session.)*

## 4. Small beginner practice-session plan (separate from blind ranking)

Run with a few beginners using current supported flows (`docs/workflow-verification.md`; no unbuilt UI walkthrough and no new telemetry).

1. **Pre-session lock:** Choose one modest fixed time window before starting (e.g., 25 minutes per tool block) and assign pseudonymous `participant_id`s (`participant-01`, `participant-02`, ...), separate from `reviewer_id`s.
2. **Tool-order rotation:** If comparing GitHub search and ContribMatch, alternate starting tool across participants (`GitHub -> ContribMatch` for odd IDs, `ContribMatch -> GitHub` for even IDs).
3. **Observed flow:** Participant (a) selects one issue, (b) states one concrete first action before starting work, (c) attempts that action within the fixed window, (d) notes where blocked, and (e) optionally tests resuming saved progress (retained DB, session key, and cookie) and mentor export if relevant.
4. **Stop criteria:** Stop when the named first action is observably completed, the fixed time window expires, or the participant stops on an unresolvable blocker.
5. **Separation rule:** Record **observed completion** separately from **self-reported** confidence or fit. Do not claim causal significance or ranking superiority from a few sessions.

## 5. Blank observation and report templates

Do not record real names, emails, cookies, tokens, or raw private notes. Keep counts and denominators explicit.

### Blind capture summary (`report_global_live` output)

| Field / Group | Protocol / Capture ID / Binding | Issues (N) | Missing | Clear fit (`2`) | Uncertain fit (`?`) | Feasible step (`yes`) | Uncertain step (`?`) | State changes noted |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `all_captured_issues` (`reviewer_id`: ) | | | | | | | | |
| `github_primary_top_five` (`reviewer_id`: ) | | | | | | | | |
| `contribmatch_top_five` (`reviewer_id`: ) | | | | | | | | |
| `rust_query_only` (`reviewer_id`: ) | | | | | | | | |

- Pairwise reviewer check (`reviewer_comparisons`): pair `[, ]` | `jointly_answered`: | `not_jointly_answered`: | `disagreements` (count & question numbers): .

### Beginner practice-session observation log

| `participant_id` | Tool order | Fixed window (min) | Elapsed select (min) | Selected issue ref | Named first action | Observed outcome (`completed`/`partial`/`blocked`/`not_attempted`) | Observed blocker | Self-report note (separate) | Resume / export check (`n/a`/`pass`/`fail`) | Issue state change |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | | | |

## 6. Decision table (evidence to next product change)

Do not apply magic significance thresholds, hide missing/uncertain outcomes inside averages, or add language quotas by assumption.

| Observed pattern (with raw counts & evidence) | Next product direction |
| --- | --- |
| Clear-fit secondary-language hits (`rust_query_only`) are absent from top five or low-ranked | Investigate filtering, candidate caps, and ranking using the captured evidence before changing weights. |
| Useful candidates are missing from retrieved query pages | Investigate discovery **only** when backed by independent examples of suitable missed issues. |
| Relevant/clear-fit issues appear near the top, but reviewers/students find no feasible first step | Improve contribution briefs, starter evidence extraction, and setup guidance. |
| Repeated failures in saving progress, resuming across restarts, or mentor export | Prioritize reliability fixes before new features. |
| No clear pattern, high `?`/disagreement counts, or incomplete coverage | Collect more evidence rather than adding features or tuning ranking. |

## 7. Release and demo evidence ledger

Unknown items stay pending. Local or offline tests alone do not establish flagship or demo readiness.

| Evidence area | Current status | Notes / basis |
| --- | --- | --- |
| Implemented & static-reviewed | Backend merged; documentation local | Corpus integrity merged in PR #111 (`7890f68`); structured starter evidence merged in PR #113 (`4fc497a`). This protocol and the existing frontend blueprint await publication. |
| User-reported local tests | Reported passing | Live API rehearsal recorded in `workflow-verification.md`; Task A/B tests reported passing. Task B focused output confirms 12 repository-context and 6 contribution-brief tests passed. No new local test execution for this documentation increment. |
| CI verified | Backend verified; documentation pending | All six Foundation/Browser checks for PR #111 and PR #113 passed before merge. This documentation increment has not yet run CI. |
| Independent relevance ratings | Pending | 0 independent human judgments collected. |
| Observed beginner first-step attempts | Pending | 0 practice sessions conducted. |
| Hosted deployment verification | Deferred / pending | Deferred until after local evaluation evidence is reviewed. |

Human evaluation is paused at the organizer's request; preserve partial responses.
Further frontend planning and implementation are also paused. The existing
blueprint records a proposal, not approval to begin website work.

### What to bring back next

1. Completed blind report JSON (`report.json` from `report_global_live` and/or `*-report.json` from `eval.run`) with raw counts for missing, uncertain, and disagreement items (no credentials, cookies, or personal names).
2. Completed anonymized practice-session observation table (`participant_id`s, timing, observed outcomes, and blockers).
3. Updated local test or CI run results (if run) to refresh the evidence ledger ahead of the January 17, 2027 university demo checkpoint.
