# V2 recommendation evaluation: AI-assisted development and final-pool results

Date: 2026-11-29. All **36/36 development pairs** are rated, with
`human_ai_assisted` provenance (12 per profile). These are development
diagnostics, **not independent human validation or a final test set**.
The project developer also received suggested ratings from the implementation
assistant before making the final selections; confirmation does not remove
anchoring or evaluator/developer bias.

## Frozen experiment

- Three synthetic intermediate profiles: Python backend, TypeScript frontend, Rust systems.
- Twelve candidates per profile, with fixed candidates and stored baseline rankings.
- Original snapshot: 752 indexed issues; separate expanded corpus has 3,007 open indexed issues.
- Seed: `20261128`. Earlier skill/issue pairs were excluded to create the fresh dev sample.
- Labels: 0 irrelevant, 1 tangential/unclear, 2 relevant/achievable, 3 strong fit/clear start.
- nDCG uses graded gains; MRR@10 and Hit@5 treat labels >=2 as relevant.
- Random is averaged over 20 stored permutations, not a newly sampled comparison.

Judgments SHA256: `4db038bf81193bddb4735d8b81479c55037d341924cf0f93d2630d69eb08cd51`.
Pre-profile source snapshot SHA256: `49108c4895bec5fed144287bb81fb8116b16b74c71fb58bcc486af140f611742`.

Local artifacts (ignored by Git): `data/evaluation-v2-dev/judgments.json`,
`dev-report.json`, `ablation-report-reviewed.json` and the frozen `snapshot.db`.
The initial `ablation-report.json` is preserved as an intermediate artifact;
the reviewed report includes the aggregate judgment-source count.

## Fixed-pool baseline comparison

| Method | Macro nDCG@10 | Macro MRR@10 | Macro Hit@5 |
|---|---:|---:|---:|
| label_only | 0.8255 | 0.7778 | 1.0000 |
| semantic | 0.7883 | 1.0000 | 1.0000 |
| personalized | 0.7276 | 0.6111 | 1.0000 |
| hybrid | 0.7098 | 0.4444 | 1.0000 |
| keyword | 0.7251 | 0.6111 | 1.0000 |
| random | 0.5600 | 0.5632 | 0.9500 |

The simple label/language baseline wins macro nDCG on this particular pool.
Semantic ranks a relevant result first for each profile. Personalized ranking
does not beat either baseline overall. Hit@5 saturates on these small pools,
so it does not distinguish most methods. The administrative-title policy has
identical before/after results on this batch; no policy gain is established.

| Profile | Label/language nDCG | Semantic nDCG | Personalized nDCG | Hybrid nDCG |
|---|---:|---:|---:|---:|
| python-backend | 0.8253 | 0.7667 | 0.8032 | 0.7267 |
| typescript-frontend | 0.6591 | 0.7865 | 0.6687 | 0.7882 |
| rust-systems | 0.9922 | 0.8117 | 0.7111 | 0.6147 |

## V2-02 ablation diagnostics

One specified variant per hypothesis was tested; no parameter sweep was run.
All variants retain every fixed-pool candidate exactly once, appending excluded
administrative titles as the existing evaluation does. Production code/weights
are unchanged. Frozen baseline replay must match before comparisons proceed.

| Variant | Macro nDCG@10 | Decision for this tested variant |
|---|---:|---|
| baseline | 0.7276 | Retain current production ranking |
| h2_skill_coverage | 0.6929 | Do not adopt |
| h3_diversity | 0.5791 | Do not adopt |
| h2_h3 | 0.5617 | Do not adopt |

**H2:** replace label-union Jaccard with coverage of explicit profile terms by
repository language/topics and issue labels. Non-matching triage labels do not
dilute the denominator; testing/documentation aliases permit positive evidence
across repository languages, without a language exclusion or negative penalty.
Other weights and score components stay fixed. This specific candidate worsened
macro nDCG; this does not disprove every possible normalization approach.

**H3:** greedy soft penalty of 0.05 per previously selected issue from the same
repository, with no candidate removal. Tested independently and after H2. Both
lowered relevance here; top-ten unique-repository counts remained three for all
profiles/variants. Do not infer improved diversity from spreading positions alone.

**H1:** compare the production profile-summary FTS query with deduplicated
stated skill/language/topic terms, holding the stored profile vector fixed.
This changes candidate selection; it does not alter personalized scores on an
already fixed pool. Both baseline and cleaned-query top tens contained **zero
judged items** for every profile. Each top-50 window intersected one judged item
before cleanup and two afterward. These are annotation-overlap counts, not
precision, recall or evidence of better relevance. No H1 relevance metric or
cumulative +H1 relevance result is claimed. H1 quality remains unresolved until
a candidate-retrieval pool is judged.

## Reproduce without models or paid calls

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.ablate --data data/evaluation-v2-dev --output data/evaluation-v2-dev/ablation-repeat.json
```

Choose a fresh output path; reports never overwrite an existing file. The runner
opens the frozen snapshot read-only, backs it up to an in-memory SQLite database
and uses stored vectors. It never initializes/migrates the original snapshot,
loads a model, calls GitHub/LLMs, records recommendation history or changes labels.
Only dev splits are accepted; final/held-out samples cannot be used for tuning.

## Remaining evaluation and claims

Keep current production behavior; this is not evidence to replace it with a
label-only system on the strength of 36 assisted judgments. The frozen reranking
pool is not production candidate-retrieval evaluation, and it is not the expanded
corpus. Pool-coverage values refer to representation of retriever top results,
not full-index recall; dev exclusions make overlap particularly low.

The expanded final-pool protocol was subsequently run and all 40 pairs were
rated with AI assistance. The results below are frozen post-development checks,
not independent expert validation. Production configuration remains unchanged.
No full-index recall, statistical superiority, measured contributor success,
independently validated quality gain or production-readiness claim is supported.

## Expanded final-pool results - 2026-11-29

Verified the saved final report by recalculating it from the current judgment
file: exact match. All **40/40 labels** are `human_ai_assisted`, 20 for each of
`full-stack` and `ml-data`. The assistant supplied suggested scores before the
user's final decisions. The historical `held_out` name does not establish rater
independence, and the developer/assistant involvement remains a source of bias.

The snapshot contains 3,007 open indexed issues across 15 repositories. Prior
bundle hashes match, no excluded skill/URL pair recurs, required unseen top-three
candidates are in each pool, every ranking is a permutation of the same pool,
and current implementation hashes match the recorded freeze. Model revision is
still unpinned. No production tuning was performed using the final results.

| Method | Macro fixed-pool nDCG@10 | Macro MRR@10 | Macro Hit@5 |
|---|---:|---:|---:|
| personalized | 0.7197 | 1.0000 | 1.0000 |
| hybrid | 0.7046 | 1.0000 | 1.0000 |
| semantic | 0.6792 | 0.5000 | 1.0000 |
| keyword | 0.5938 | 0.7500 | 1.0000 |
| label_only | 0.5174 | 1.0000 | 1.0000 |
| random | 0.5292 | 0.7612 | 1.0000 |

Personalized ranks best on this particular final pool, narrowly ahead of hybrid;
this differs from the dev comparison where label/language and semantic won.
Do not compare the absolute dev/final scores as a before/after improvement:
profiles, corpus, candidate selection and labels differ. All final Hit@5 values
saturate, so that metric adds little discrimination here. Two curated profiles
and 40 assisted judgments cannot establish general superiority.

### Candidate retrieval: conditional results, not full-index recall

| Source | Full-stack unseen P@3 | ML/data unseen P@3 |
|---|---:|---:|
| keyword | 0.3333 | 0.3333 |
| semantic | 0.6667 | 0.6667 |
| hybrid | 0.3333 | 1.0000 |
| personalized | 1.0000 | 0.6667 |
| label_only | 0.3333 | 0.3333 |
| profile_candidates | 0.3333 | 0.6667 |
| h1_clean_candidates | 0.6667 | 0.6667 |

These windows contain only the first three unseen results after prior-pair
exclusions, and each conditional score has only three judgments. The original
top-ten judgment coverage ranges from 0.3 to 0.7. Every original P@10 is null
because no source/profile has all ten original results judged. Those unknowns
were not counted as irrelevant. H1 query cleanup has a higher conditional score
on one profile and a tie on the other; this tiny assisted comparison is not a
basis for post-final tuning or promoting H1.

The report also includes fixed-pool precision at five per method/profile, kept
separate from candidate-retrieval precision. No full-index Recall@K is available.

Local evidence: `data/evaluation-v2-final/judgments.json`, `final-report.json`,
`preparation-status.json`, `snapshot.db` and `questions-held-out.txt`. The
preparation-status judgment hash identifies the original unlabeled artifact;
labeling naturally changes that file's hash. Current labeled judgments SHA256:
`e21af01cc803abeef2a5244ebdf05483540e1a60971d51dcf2dbd0d6d9da9bba`.

Independent qualified review remains optional follow-up evidence. Any external
service review must disclose AI involvement, reviewer expertise and whether
reviewers were blinded to prior suggested scores. Keep local raw snapshots out
of public commits. Hosted validation and final release/demo work remain open.
