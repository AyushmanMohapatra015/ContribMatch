# V2-03 fresh expanded-corpus evaluation

Status: preparation completed; 40/40 pairs were labeled with AI assistance and
the saved final report was recalculated and verified on 2026-11-29. The command
blocks below are reproduction instructions; preserve the existing output folder.
The 36 completed dev ratings remain `human_ai_assisted`; they are not independent
validation.

## Frozen protocol

Retain the production ranking after the dev diagnostics rejected the tested
H2/H3 variants. H1 query cleanup remains an experimental candidate comparison,
not a promoted production change. Do not tune configuration using the final
ratings. A later change needs a new experiment and fresh final sample.

The new `prepare_expanded` command copies the entire source index using SQLite
backup from a read-only source connection. It does not truncate the corpus to
fit the old 1,000-vector evaluation guard. Production retrievers retain their
1,000-candidate window; the label/language baseline can inspect all eligible
issues. The source must have vectors and compatible embedding metadata for
every open non-PR issue. Any schema migration or synthetic profile creation
occurs only in the new snapshot.

Two synthetic intermediate profiles are used: `Python JavaScript web APIs` and
`Python PyTorch pandas machine learning`. They retain the historical `held_out`
split name for CLI compatibility. **That name does not establish independence:**
these skill profiles occurred in prior AI-assisted diagnostics. Freshness here
means unseen exact skill-string/GitHub-URL pairs, including exclusion of earlier
unlabeled samples; an issue may still recur for a different profile.

Seven candidate sources are fixed in order: keyword, semantic, hybrid,
personalized, label/language, production profile-vector retrieval candidates,
and experimental cleaned-query profile-vector candidates. The latter two use
the same stored profile vector; only their keyword text differs. The first three
unseen results from each source are included, then round-robin filling reaches
20 items per profile. Deduplication can leave 20 or 21 per profile: **40-42 pairs**
in total. Candidates are shuffled with a recorded seed for display, not sampled
uniformly. Pool membership is method-dependent and cannot support population
claims.

The bundle records corpus counts, consistent pre-profile snapshot hash, prior
bundle hashes, dev-decision-report hash, implementation hashes, fixed weights,
candidate limits, dependency versions, stored query vectors/probe hashes and
source ranks. Model revision remains unpinned; vectors and probes record this
run, not a guarantee that future cached weights are identical. Stored rankings
are the definitive record; KNN boundary ties can vary between environments.

## Prepare once (potentially long; user runs)

The preflight source contains 3,685 stored / 3,007 open indexed issues. Existing
dev/v1 files and the source database must be preserved. The output directory
below must not already exist.

```powershell
Set-Location D:\Project_RAG_Main
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:LANGSMITH_TRACING = 'false'
$env:LANGCHAIN_TRACING_V2 = 'false'

.\.venv\Scripts\python.exe -m contribmatch.eval.prepare_expanded `
  --source data/corpus-v2.db `
  --output data/evaluation-v2-final `
  --exclude data/evaluation-v1/judgments.json `
  --exclude data/evaluation-v1/judgments.ai.json `
  --exclude data/evaluation-v2-dev/judgments.json `
  --decision-report data/evaluation-v2-dev/ablation-report-reviewed.json `
  --seed 20261129

Get-Content data/evaluation-v2-final/preparation-status.json
```

No install, model download, GitHub read or LLM call is required. The cached CPU
model encodes only the synthetic profiles/queries; existing issue vectors are
reused. Keep the output under ignored local data, including the copied snapshot,
which may contain older local profiles. Do not publish raw databases.

Expected status: `ready_unlabeled`, 3,007 open indexed issues if the source has
not changed, and 40-42 pairs. `judgments.json` must have only null labels.
`questions-held-out.txt` contains full numbered frozen questions without method
ranks or scores. `preparation-status.json` checkpoints copy/profile progress.
On failure, preserve the output and send the error/status; fix the cause and use
a NEW directory rather than overwriting evidence or deleting the source.

## Label after preparation review

Use the same batch workflow, checking the printed order and total. Do not reuse
the old 36-value list. For independent/unassisted judgments, read and rate before
asking the assistant for suggested scores. Otherwise include `--assisted` and
retain that limitation. Rater provenance is self-reported, not authenticated.

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.label --data data/evaluation-v2-final/judgments.json --split held_out --rater-id author --batch
# If AI helps judge relevance, add --assisted to the command above.

# Only after every final label is saved:
.\.venv\Scripts\python.exe -m contribmatch.eval.run --data data/evaluation-v2-final/judgments.json --split held_out --output data/evaluation-v2-final/final-report.json
```

Do not relabel or tune to improve final scores. Record disagreements/assistance,
and report limitations when a simpler baseline wins.

## Two separate results

**Fixed-pool reranking:** nDCG/MRR/Hit and precision at five order the same
judged candidates. BM25 uses full-corpus statistics on the selected IDs; semantic
uses exact query cosine over those IDs; hybrid recomputes RRF within that pool.
Personalized scoring uses the retained production weights with the frozen time.
These scores do not measure production's candidate-selection recall.

**Candidate retrieval:** preserve each source's original top ten and its first
three unseen results after exclusions. Report original top-ten pool coverage
with the judged/total counts. Original precision at ten stays `null` unless all
ten results are judged; unjudged is not irrelevant. Conditional unseen precision
at three uses only the fully judged three-result window after exclusions, so it
is **not original full-corpus precision or recall**. A source with fewer than
three unseen results has no precision-at-three value. No full-index Recall@K is
claimed. These definitions remain separate in the generated report.
