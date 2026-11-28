# T15 recommendation evaluation

## Scope and safeguards

Freeze the current index and five synthetic skill profiles into a separate SQLite
snapshot. The original database is not populated with evaluation profiles or
recommendation history. Preparation uses the cached local embedding model; no
LLM, GitHub or paid provider calls are made. Keep the generated folder locally
and back up judgments.json; it contains the resumable human annotations.

Each profile has a shared pool of 30 candidates, sampled round-robin from
keyword, semantic, hybrid, label/language and seeded-random retrieval. Rank each
pool with keyword, semantic, hybrid RRF, label/language, personalized before and
after the administrative-title policy, and random (20 seeds). Unmatched keyword
items are placed last by ID. Policy exclusions are placed last for evaluation
so every method ranks the same pool; production recommendations omit them.
Personalized pool ranking tests the reranker in isolation, not production's
50-candidate retrieval stage. Top-10 pool coverage is reported separately.

Three development profiles (90 judgments) and two held-out profiles (60 judgments)
are predefined. Label development first. If tuning, create a new frozen bundle
before judging held-out data; do not reuse held-out labels for tuning. This tiny,
pooled evaluation cannot establish full-index recall or population-level gains.

## Human rubric

Use skill fit, scope clarity and evidence of an achievable contribution:
0 irrelevant; 1 tangential or unclear; 2 relevant and plausibly achievable;
3 strong fit with a clear starting point. Read the full linked issue when the
preview is insufficient. Do not infer qualification from repository language
alone. The label command hides source methods, ranks and scores and saves after
each answer. q exits; rerunning resumes. All profiles assume intermediate
experience (the profile creation default); signals are synthetic, not proof of ability.

## Commands (PowerShell, repository root)

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.prepare --source data/contribmatch.db --output data/evaluation-v1
.\.venv\Scripts\python.exe -m contribmatch.eval.label --split dev
.\.venv\Scripts\python.exe -m contribmatch.eval.run --split dev | Tee-Object data/evaluation-v1/dev-report.json
# Freeze any development decisions before proceeding:
.\.venv\Scripts\python.exe -m contribmatch.eval.label --split held_out
.\.venv\Scripts\python.exe -m contribmatch.eval.run --split held_out | Tee-Object data/evaluation-v1/held-out-report.json
```

An existing output directory is never overwritten. For a fresh experiment use
--output and matching --data arguments on label/run. Reports require complete
human labels for the requested split. Metrics are nDCG@10 (graded gains 2^label-1),
MRR@10 and Hit@5 (relevance threshold >=2), per profile and macro mean. A profile
with no relevant items receives zero; review such profiles rather than dropping
them. Random reports the mean over 20 fixed seeds.

## Roadmap regression, observed 2026-11-28

On the existing local index/profile 1, FastAPI #10370 (Roadmap) ranked first
(score about .4785). The title policy excludes exact normalized administrative
titles: Roadmap, Project Roadmap, Release Tracking, Release Checklist. It preserves
actionable titles such as Implement roadmap export API and leaves general search
unchanged. LangChain #41761 then ranked first (about .4348). Weights were not tuned.
The bounded retrieval budget is 1,000 candidates, with 50 eligible candidates
reranked in production. This conservative policy can still miss other tracking
titles or exclude an unusually actionable checklist; review human labels before
expanding it. It is an explicit product rule, not a demonstrated quality gain.

Human labeling and quality measurements are PENDING. No nDCG improvement is claimed.
