# Local Docker memory gate — 2026-11-28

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
