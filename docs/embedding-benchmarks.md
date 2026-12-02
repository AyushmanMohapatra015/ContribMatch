# V2-05 embedding runtime benchmark

Status: tooling ready; real export, timing, parity and memory results pending.
Production remains MiniLM/PyTorch. This optional experiment must not block the
project if dependency/export work exceeds the five-hour budget.

## Experiment A: same-model runtime parity

Use Sentence Transformers' CPU Torch and ONNX backends on the same locally
exported MiniLM-L6-v2 weights/tokenizer/pooling, 256-token maximum and normalized
384d outputs. Export happens separately from timing. Torch weights are hashed
before/after ONNX export; the saved artifact manifest is verified before runs.
Cache revision is recorded when available; file hashes identify actual artifacts
if the upstream revision cannot be recovered. No quantization or new model yet.

Official backend/export documentation (consulted 2026-11-28):
https://sbert.net/docs/sentence_transformer/usage/efficiency.html
https://sbert.net/docs/package_reference/sentence_transformer/model.html

The input file contains 48 seeded sampled open issues in production text-field
order, plus nine fixed query/profile/edge inputs. SQLite is opened read-only with
a consistent read transaction; input files never overwrite. Already prepared at
`data/evaluation-runtime-v1/inputs.json`. This is a runtime workload, not a labeled
quality evaluation or proof of representative production performance.

## User-run installation (PowerShell)

Use a separate environment so benchmark dependencies cannot change the app's
working environment. CPU Torch install/export can be long; stop on errors and
send the output. Do not run these while another benchmark consumes the CPU.

```powershell
Set-Location D:\Project_RAG_Main
.\.venv\Scripts\python.exe -m venv .venv-bench
.\.venv-bench\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.\.venv-bench\Scripts\python.exe -m pip install -e . -r scripts/embedding_bench/requirements.txt
.\.venv-bench\Scripts\python.exe -m pip check
```

## User-run export and measurement

```powershell
# Long: reads existing user model cache, creates a separate Torch+ONNX export.
.\.venv-bench\Scripts\python.exe scripts/benchmark_embeddings.py export --output data/evaluation-runtime-v1/model

# Long: sequential isolated CPU workers, five warm full-workload batches each.
.\.venv-bench\Scripts\python.exe scripts/benchmark_embeddings.py run --inputs data/evaluation-runtime-v1/inputs.json --model-dir data/evaluation-runtime-v1/model --output data/evaluation-runtime-v1/run-1 --repeats 5 --threads 1
```

Export defaults to cached files only. If the model cache is missing, report the
error first; --allow-download explicitly permits fetching the public model, not
paid inference. Never use an existing export/run directory on retry: choose a new
folder after diagnosing failure. Partial files are left available for inspection.
The benchmark workers force offline Hugging Face mode and have a 15-minute timeout
per runtime. No API keys or LLM provider are used. Send run-1/report.json (or error
output); vector JSON files are larger and normally unnecessary to paste.

## Measurements and adoption gates

Each runtime runs in its own new process. Load time includes heavy imports;
cold encoding and warm batch median/p95 are separate. One intra-op thread is
specified for both; production defaults may differ. Process RSS is sampled every
10ms from before heavy imports, also using Windows peak working set when available.
It is an observed process peak, not total cgroup memory; short spikes on other
platforms may be missed. Timings include tokenization/pooling/normalization but
exclude HTTP/database work. Torch runs first: order, file caching and CPU noise
are limitations. Repeat runs to a new output folder before accepting small wins.

Compare every vector: finite, normalized, dimension384, cosine >=0.999 for all
inputs. Report minimum/mean cosine and maximum coordinate error. Package versions,
OS/Python, thread count, input hash and model manifest hash accompany results.
Passing parity is not evidence of improved ranking quality or guaranteed identical
top-K order. Failed parity is a reason to keep the current runtime, not to rebuild
production indexes automatically.

Sentence Transformers ONNX still imports Torch; these results do NOT demonstrate
a Torch-free service. Any lean ONNX/FastEmbed integration is separate reviewed work
and must reproduce pooling/tokenization. Actual 512MiB/2GiB container validation
with scripts/memory_workload.py and cgroup measurements remains pending. Do not
infer a hosting tier from process RSS. No production migration or Docker change
is made by this tooling. If any encoder changes are later adopted, back up the DB,
version the vector space, rebuild issue AND profile vectors with rollback, and
perform fresh evaluation after the configuration is frozen. Experiment B (a new
model) is deferred until Experiment A has been reviewed.

## Reproducing inputs

For a NEW file only:

```powershell
.\.venv\Scripts\python.exe scripts/benchmark_embeddings.py prepare-inputs --source data/corpus-v2.db --output data/evaluation-runtime-v2/inputs.json --count 48 --seed 20261128
```

## Experiment A reviewed result — 2026-11-28

**Decision: KEEP_CURRENT_PYTORCH. Do not add the measured Sentence Transformers
ONNX backend to production or build a Docker trial for it now.** This exercises
the explicit non-blocking fallback in V2-05. Experiment B and a Torch-free ONNX
integration remain deferred, rather than silently expanded into new commitments.

User ran the documented export and benchmark on Windows/Python 3.11.9. Primary
review verified every exported artifact hash, the frozen input hash, all 57 paired
vectors, worker/report agreement, and recomputed parity from worker outputs.

| Observation | PyTorch | Sentence Transformers ONNX |
|---|---:|---:|
| Import + model load | 8.896 s | 5.859 s |
| Cold full-workload batch | 3.434 s | 3.174 s |
| Warm batch median (5 repetitions) | 3.106 s | 3.099 s |
| Observed process peak | 586.5 MiB | 821.6 MiB |

Minimum paired cosine: **0.9999999999992943** (threshold 0.999), mean cosine
0.9999999999997491; max absolute coordinate error **1.6764e-7**. Parity passed on
this workload. Median throughput differs by only about **0.21%**; no meaningful
speed win is established. ONNX's observed peak was **40.08% higher**. Load time
favored ONNX in this run but was measured sequentially after Torch and may benefit
from warmed OS caches. Torch's last two warm batches were 8.525/9.884 seconds;
ONNX's five batches were near 3.1 seconds. Five repetitions do not establish a
stable tail-latency advantage or identify the cause of those Torch outliers.

Both workers used one configured intra-op thread, 16-item encoding batches,
57 identical frozen texts and the same preserved reference weights. Benchmark
environment: torch 2.15.0+cpu, sentence-transformers 5.7.0, transformers 4.57.6,
onnxruntime 1.32.0. These are recorded benchmark-environment versions, not a new
production dependency lock. The ONNX wrapper still imports Torch. A deliberately
Torch-free runtime might behave differently, but has not been implemented or
measured and is not justified by a promise of memory savings.

Evidence fingerprints (local vector/input/model artifacts remain Git-ignored):
- Report: `1c930f570b10bc1292584de39b5c18fa8bf6d395ec273aaf4c3b962503cc1cb5`
- Inputs: `bb3366ae581064ceb4582170e0d35b23b32356465bc51565c522043f5836ceee`
- Model manifest: `164de2fb135413a33a8e0eec2a46667154fec3b5283bcba6e29878b7c9ff6f65`
- Source model revision: `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`

No inference about 512MiB hosting follows from Windows process RSS. Final chosen
runtime/corpus must still be exercised in the deployment-image memory workload;
the previous Docker measurements used an older image/corpus. No Docker runtime
switch, database migration, reindex, or fresh model-quality claim is made. No
additional long benchmark/install command is required for this decision. Move
forward with the existing CPU encoder; reopen optimization only for an observed
hosting constraint, a lean runtime proposal, or reproducible performance evidence.
