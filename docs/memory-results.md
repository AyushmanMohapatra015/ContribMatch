# Container memory evidence

## V2-11: 2 GiB offline gate PASS; 512 MiB headroom FAIL

Reviewed user report `data/v2-memory/2g-01/report.json` on 2026-11-28.
Source: `e4f92664d928b4ac12d0fb399b475051fcf3ce87`.
Image: `sha256:1e0eb30ef1e056af2771ee40f69265d41dacbbdc23b32154cb617a58b8675933`.

| Measurement | 2 GiB cap | 512 MiB cap |
|---|---:|---:|
| Offline full-app gate | PASS | FAIL (headroom) |
| Open / indexed issues | 3,007 / 3,007 | 3,007 / 3,007 |
| Peak cgroup bytes | 948,572,160 | 536,879,104 |
| Peak / headroom MiB | 904.63 / 1,143.37 | 512.008 / no headroom |
| Extra swap / OOM events | 0 / 0 | 0 / 0 |
| Final health | healthy | healthy |
| Cold search seconds | 5.88 | 6.689 |
| Warm p50 / p95 seconds | 0.588 / 2.994 | 0.758 / 4.175 |

The workload covered 25 warm searches, three filtered searches, five profiles,
two recommendation requests and two fake-agent turns with tool use and memory.
Real cached embeddings and provider SDK imports were exercised without network.
Timings are small-workload diagnostics, not production latency promises.

The separate 512 MiB run completed the same workload, including both fake-agent
turns, but failed the >=12.5% headroom rule. Cgroup `memory.events max=12627`
shows pressure at the cap; `oom=0`, `oom_kill=0`. The reported peak is 8 KiB above
the nominal cap (retain the kernel counter as recorded). A healthy worker with
completed requests does not satisfy this capacity gate. Warm p95 was 4.175s,
a diagnostic from 25 requests, not a production percentile estimate.

512 MiB report: `data/v2-memory/512m-01/report.json`; mounted-script source
`b8d0f1d07dd9ea105aaf131609ec02bbbe2aaba2`; same image ID as the 2 GiB run.
The intervening commit changed browser CI/docs, not the container workload.
Do not approve 512 MiB for this tested V2 workload. Keep PyTorch and use 2 GiB
as the passing local reference; no cloud tier or billing choice is made here.
Live-provider transport and hosted behavior remain unverified. Deployment is
deferred. See the [runbook](v2-container-memory.md) for reproducible isolation.

The measurements below are historical v1 evidence only.

# Local Docker memory gate â€” 2026-11-28

Image: `sha256:84e328a431b5ed821ad4e3caba255ff7e5625e96c7b4927b239b62b5da3ae34a`.
Base: Python 3.11 slim Bookworm, CPU Torch, non-root user, one worker and one
CPU limit. Copied database contained 752 indexed issues. Agent disabled; no
provider credentials or paid requests. Source database unchanged.

| Measurement | 2 GiB cap | 512 MiB cap |
|---|---:|---:|
| Workload | PASS | PASS |
| Peak cgroup memory (bytes) | 814460928 | 417738752 |
| Peak cgroup memory (MiB, rounded) | 777 | 398 |
| Swap allowance | 0 | 0 |
| OOM / OOM-kill events | 0 / 0 | 0 / 0 |
| Health after workload | healthy | healthy |
| Cold model search (seconds) | 6.102 | 3.977 |
| Warm p50 (seconds) | 0.325 | 0.358 |
| Warm p95 (seconds) | 1.254 | 1.437 |

Each run performed one initial hybrid search, five manual profile creations,
twenty sequential searches and five concurrent searches. Model loaded inside
the server. Ten test profiles were added to the copied DB across both runs.
The 512 MiB run followed the 2 GiB run: filesystem caches may be warm even
though the process/model was cold. These are diagnostic measurements, not a
controlled hardware benchmark or production p95 estimate.

Cgroup peak includes charged cache, not only RSS. Different reclaim behavior
under the tighter cap can explain why the 2 GiB run had a larger peak. Do not
interpret the larger run as a fixed minimum requirement.

## Verdict and limits

The local 512 MiB **search/profile** gate passed with about 114 MiB headroom.
Agent/provider imports and execution were not exercised; enabling the LLM
agent may add memory. A paid-host tier is not yet selected. Repeat workload on
the target host and include agent execution before claiming full-app capacity.
Render persistence, billing eligibility and deployment remain pending.

## Network fix

Trixie/OpenSSL 3.5.9 default PyPI handshake timed out in this network; IPv4 and
an MTU diagnostic did not help. Verified TLS 1.2 and P-256 diagnostics worked.
Bookworm/OpenSSL 3.0.22 worked with default TLS and certificate verification,
and the complete app/model build succeeded. No host security settings or
persistent TLS overrides were changed. The exact network intermediary causing
the compatibility issue is unknown. Temporary diagnostic network and workload
containers were removed; image and database copy were retained.

## Rebuilt v1 image verification â€” 2026-11-28

Image: sha256:bccb7b9b95c335091d04ec23cafb8fdbf23b0c055e98ddf67061c1846f8468a6
(real image contains restricted-demo settings).
At 2GiB: workload PASS, cold search 4.604s, 25 warm searches p50 .159s /
p95 .517s, five profiles created. Peak cgroup memory 589299712 bytes
(about 562MiB), OOMKilled=false, oom/oom_kill counters zero, healthy.
This rebuilt image has NOT been retested at 512MiB; the older image's 512MiB
pass does not establish that result for this image.

Real public GitHub username AyushmanMohapatra015 plus manual Python skills
was submitted through Edge to the container UI; real cached CPU embeddings
returned recommendations. Only the copied database was modified. A synthetic
profile and indexed recommendations survived a container restart.

A separate temporary container with network=none and synthetic access password
verified unauthenticated health=200, docs=401, authenticated docs=200 and
agent POST=503. The temporary container was removed. No provider calls.
Cloud storage/HTTPS/billing remain deferred and unverified.
