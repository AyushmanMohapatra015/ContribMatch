# V2 recommendation evaluation: current evidence

Status reviewed 2026-11-28. **Independent human quality validation is pending.**
This report records what can be claimed now and how the remaining experiment
will be completed. It does not present unfinished experiments as results.

## Evidence inventory

| Evidence | Status | Interpretation |
|---|---|---|
| V1 150-pair AI-assisted diagnostic | Historical, inspected during development | Useful debugging signal; not independent validation |
| V2 compact development batch | Frozen, 36 pairs, 0 rated at this review | Three intermediate skill profiles, 12 candidates each; resumable |
| Single-change ranking ablations | Deferred pending human dev labels | No winning configuration or ranking improvement established |
| Fresh post-freeze final sample | Not prepared or judged | Must follow configuration freeze; cannot reuse dev labels as final evidence |
| Expanded-corpus retrieval evaluation | Pending | Corpus volume and working search do not measure relevance |
| API/browser/container checks | Passing functional checks, subject to memory limits | Verify behavior and operation, not developer qualification or ranking quality |

Local bundle: `data/evaluation-v2-dev/judgments.json`. It is ignored by Git and
must be preserved. Original evaluation snapshots are not changed by V2 corpus
expansion. The expanded corpus is a separate `data/corpus-v2.db`; the Docker
workloads observed 3,007 open indexed issues in copies of it. Those copies also
contain synthetic workload profiles and are not evaluation replacements.

## Two distinct evaluation questions

**Fixed-pool reranking:** every method orders the same frozen candidates for a
profile. Compare nDCG@10, MRR@10 and Hit@5, plus per-profile results and provenance.
This isolates ordering in that pool. It does not measure whether production's
candidate stage found all good issues. Existing pool-coverage fields indicate
how much of a retriever's top ten is represented, not full-index relevance recall.

**Expanded-corpus candidate retrieval:** after configuration freeze, pool the
top results from each active retriever on the expanded index and judge a fresh
sample. Record corpus/model/configuration identity, pooling methods, sampling
seed, exclusions and rater provenance. Report in-pool metrics and top-ten pool
coverage with their denominators. Unjudged issues outside the pool prevent any
full-index Recall@K claim. This final experiment is still planned work; the
existing frozen reranking bundle is not evidence that it has run.

## Resume when human evaluation is unpaused

Use the compact batch rather than relabeling 150 pairs. The full commands and
rubric are in [evaluation instructions](evaluation.md). Start with:

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.label --data data/evaluation-v2-dev/judgments.json --split dev --rater-id author
```

Rate 0 irrelevant, 1 tangential/unclear, 2 relevant and plausibly achievable,
3 strong fit with a clear starting point. Skill fit, scope and evidence matter;
repository language alone does not establish qualification. Use `f` for full
frozen text, `s` to defer an uncertain item, `u` to undo the last rating during
the session and `q` to save/exit. Do not fill missing labels to finish quickly.
Self-reported rater metadata does not establish an independent rater.

After all 36 labels, generate the dev report using the documented `--output`
option. Run the planned single-change comparisons, retain a baseline if it
wins, and freeze the chosen configuration before preparing the fresh final
sample. Do not tune on that final sample. Optional second-rater checks require
their own provenance and disagreement record; no Toloka work or spend is assumed.

## Current limitations and release claims

The synthetic profiles, curated small pools, issue snapshot dates and potential
single-rater judgments limit generalization. AI-generated explanations do not
prove a developer can solve an issue. Difficulty and effort remain uncertain
unless supported by observed signals. Heuristic scores are not probabilities.
The administrative-title exclusion is a product rule, not a measured quality gain.

It is accurate to describe implemented hybrid retrieval, personalized heuristics,
session-owned tool-grounded conversations and tested local resource limits.
It is premature to claim superiority over simpler baselines, measured developer
success, independently validated relevance or production readiness.
