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
