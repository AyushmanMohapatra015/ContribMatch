# Docker packaging and memory gate

Docker Desktop must be running with Linux containers. Build and local memory
verification passed for historical v1 images; see memory-results.md for
image-specific evidence. The final V2 gate is pending; use the separate
[V2 runbook](v2-container-memory.md) and compose.memory.yaml for new runs.
No Render tier is chosen from estimates. No paid provider is called here.

## Prepare and build (PowerShell)

```powershell
Set-Location D:\Project_RAG_Main
docker version
docker compose version
.\.venv\Scripts\python.exe scripts/backup_database.py
docker compose --progress plain build
```

The backup uses SQLite's WAL-safe backup API and verifies integrity. It refuses
to overwrite: retain an existing snapshot or choose a fresh destination and
adjust the Compose bind path; do not delete a DB to silence the refusal.
Only the copy at data/docker-seed/contribmatch.db is mounted. The original
working DB is not changed by the workload. Backups contain profile data.

The allowlisted build context excludes .env, databases, Git and virtualenv.
The image installs CPU Torch, caches the public MiniLM model, and runs as a
non-root user. No key is required. It uses one worker and honors PORT (8000
default). Base/dependency/model revisions are not fully locked; record image ID.

## Baseline at 2 GB

```powershell
$env:CONTRIBMATCH_MEMORY = '2g'
docker compose up -d --no-build --wait --wait-timeout 180
docker compose images
.\.venv\Scripts\python.exe scripts/memory_workload.py
.\.venv\Scripts\python.exe scripts/container_memory.py
docker compose logs --tail 60 app
```

UI: http://127.0.0.1:8002. No credentials or .env are passed. Agent and tracing
are false even if enabled on the host. Runtime model loading is offline.
The workload makes one cold hybrid search, five manual profiles, twenty warm
sequential searches and five concurrent searches. It adds profiles/history to
the copied DB only. It never calls agent or GitHub endpoints.

## Repeat at 512 MB

```powershell
docker compose down
$env:CONTRIBMATCH_MEMORY = '512m'
docker compose up -d --no-build --wait --wait-timeout 180
.\.venv\Scripts\python.exe scripts/memory_workload.py
.\.venv\Scripts\python.exe scripts/container_memory.py
docker compose logs --tail 60 app
```

Collect memory diagnostics/logs even if the workload fails. Equal memory and
swap limits prevent extra swap allowance. cgroup v2 memory.peak includes charged
cache, not just Python RSS; memory.events and Docker OOMKilled identify OOM.
Recreating the container resets peak measurements. If cgroup files are missing,
capture docker stats --no-stream and note it is only one sample. Do not dump
full docker inspect output, which can reveal environment secrets; the helper
selects state and cgroup metrics only.

Pass requires successful real embedding/profile/search requests, a healthy
living container, no OOM, and comfortable headroom (e.g. peak below 450 MiB for
512 MiB). Cold latency is separate; 25 warm requests give only diagnostic p95.
A local pass still needs verification on target hosting hardware. If 512 MB
fails, preserve logs and compare the 2 GB baseline rather than restarting it
repeatedly. Precomputed issue vectors do not eliminate query encoder RAM.

## Stop

```powershell
docker compose down
Remove-Item Env:CONTRIBMATCH_MEMORY -ErrorAction SilentlyContinue
```

This retains the image and host DB copy. Do not add prune/delete commands.
Cloud deployment, volume permissions and model-cache behavior require actual
container verification. No paid resource is provisioned by these commands.

## Slow package downloads

The first user build failed on files.pythonhosted.org metadata with pip's
15-second read timeout. Image configuration now gives pip 120 seconds and five
retries, uses BuildKit package cache mounts, and separates Torch from application
installation. This does not fix a blocked network, but avoids premature timeout
and preserves reusable downloads. Retry the normal cached build; do not prune
or pass --no-cache. Never bypass TLS verification or use untrusted mirrors.

If a retry installs Torch but fails fetching setuptools in build isolation, the
image now reuses its existing setuptools backend (version checked against the
project requirement) with --no-build-isolation. This avoids a redundant backend
download, not the need to reach PyPI for application dependencies. A TLS EOF is
not proof that setuptools is unavailable or incompatible.

Before another long retry, check normal TLS access from the cached base image:

```powershell
docker run --rm python:3.11-slim python -c "import urllib.request; r=urllib.request.urlopen('https://pypi.org/simple/setuptools/',timeout=20); print('PyPI HTTPS status:',r.status)"
```

If this fails, stop and inspect Docker Desktop proxy/network settings or try a
different trusted network. Do not use --trusted-host or disable certificate
validation. Once connectivity works, run the normal cached build command.

## Verified handshake compatibility workaround

On this machine, the floating python:3.11-slim tag selected Debian Trixie with
OpenSSL 3.5.9. Its default PyPI handshake timed out. IPv4-only and a temporary
1400-MTU bridge did not help; verified TLS 1.2 and P-256 diagnostic requests
succeeded. The supported python:3.11-slim-bookworm image (OpenSSL 3.0.22) reached
PyPI using default TLS and normal certificate verification. Dockerfile now
selects Bookworm explicitly. No persistent TLS override, untrusted-host flag,
firewall weakening or host configuration change is used. The precise failing
network intermediary is not established. The temporary diagnostic network was
removed. Package-cache mounts reused the downloaded CPU Torch wheel.
