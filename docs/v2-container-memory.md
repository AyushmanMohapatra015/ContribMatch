# V2-11 isolated container memory gate

The V2 2 GiB offline gate passed on 2026-11-28 (904.63 MiB peak). The 512 MiB
measurement completed the workload but failed the headroom gate. Historical v1 results do not establish V2 capacity,
and no hosting tier is selected here. Deployment remains deferred.

`compose.memory.yaml` uses a separate Compose project, no published ports,
`network_mode: none`, one CPU/worker, and equal memory/swap limits (zero extra
swap). It mounts only its own database copy and read-only benchmark scripts.
Your regular Compose app and original databases are not stopped or modified.

The benchmark factory imports both real provider SDK integrations, then injects
a deterministic local chat model. It exercises actual LangGraph, tool evidence,
session ownership, SQLite spending reservations and a memory follow-up. It never
constructs an external provider client. GitHub tools are disabled, both tracing
switches are false, and container networking is absent. The production Docker
entry point and `AGENT_ENABLED=false` default remain unchanged. **Do not deploy
the benchmark factory or use its synthetic accounting rates as provider prices.**

## Work covered

Each fresh worker performs one cold real-MiniLM hybrid search, five manual
profiles, 20 warm sequential searches, five concurrent searches, three filtered
search modes, two recommendation requests (one filtered), and two fake-agent
turns including `explain_match` and retained conversation memory. The workload
requires a benchmark-only status marker before any agent POST; a normal API
returns 404 and is not exercised as a paid server. The gate also checks Docker
network isolation before dispatching the workload.

Results record corpus counts, timings, image ID, mounted-script Git commit,
container health/OOM state and cgroup peak/current/max/events. The local verdict
requires all workload checks, confirmed healthy/living state, no OOM events,
confirmed no-swap limits and at least 12.5% headroom. Missing cgroup evidence is
`UNVERIFIED`. A failed workload still attempts diagnostics and writes a report;
reports never overwrite existing evidence. Exit status is nonzero unless PASS.

The HTTP load generator runs inside the container so no network is needed. Its
memory and the monitoring Python processes count toward the cgroup peak. SDK
imports and fake graph execution do not reproduce live-provider transport,
streaming, retries or tracing overhead. This is a local offline gate, not a full
production-capacity or latency guarantee. The second cap may benefit from host
filesystem cache despite a fresh process and separate database copy.

## Prepare fresh copies (historical first-run paths)

The current session already prepared these two verified copies from
`data/corpus-v2.db`, each with 3,685 stored issues:

- `data/v2-memory/2g-01/contribmatch.db`
- `data/v2-memory/512m-01/contribmatch.db`

Both first runs are complete and their report files now exist. Preserve them.
Do not repeat the backup or report commands into those destinations. The command
blocks below reproduce the first run; for any repeat, change the directory and
report paths together to fresh suffixes.
For later independent runs, use new suffixes (for example `2g-02`, `512m-02`)
and run the WAL-safe backup helper with those fresh destination paths. Match
`CONTRIBMATCH_MEMORY_RUN` to the chosen directory. Startup migrates each copy
as needed and test profiles/history are written only to that copy. Reports,
database copies and logs under `data/v2-memory/` are ignored by Git.

## 1. Build once (long; user runs)

```powershell
Set-Location D:\Project_RAG_Main
docker compose -p contribmatch-memory-v2 -f compose.memory.yaml --progress plain build
```

Keep the package/model cache; do not prune or use `--no-cache`. If the build
fails, stop and send the error before starting a benchmark with an older image.
No API keys or host `.env` file are passed into the build/container.

## 2. Measure 2 GiB (long; user runs)

```powershell
$env:CONTRIBMATCH_MEMORY = '2g'
$env:CONTRIBMATCH_MEMORY_RUN = '2g-01'
docker compose -p contribmatch-memory-v2 -f compose.memory.yaml up -d --no-build --wait --wait-timeout 180
.\.venv\Scripts\python.exe scripts/run_container_memory_gate.py --output data/v2-memory/2g-01/report.json
docker compose -p contribmatch-memory-v2 -f compose.memory.yaml logs --tail 60 app
docker compose -p contribmatch-memory-v2 -f compose.memory.yaml down
```

Run the gate and collect logs even if startup reports unhealthy, provided a
container was created. Preserve the JSON and logs on failure. Do not continue
to the tighter cap until the 2 GiB result is understood. The report runner has
a ten-minute workload deadline; individual HTTP calls also time out.

## 3. Measure 512 MiB (after the 2 GiB run passes)

```powershell
$env:CONTRIBMATCH_MEMORY = '512m'
$env:CONTRIBMATCH_MEMORY_RUN = '512m-01'
docker compose -p contribmatch-memory-v2 -f compose.memory.yaml up -d --no-build --wait --wait-timeout 180
.\.venv\Scripts\python.exe scripts/run_container_memory_gate.py --output data/v2-memory/512m-01/report.json
docker compose -p contribmatch-memory-v2 -f compose.memory.yaml logs --tail 60 app
docker compose -p contribmatch-memory-v2 -f compose.memory.yaml down
Remove-Item Env:CONTRIBMATCH_MEMORY -ErrorAction SilentlyContinue
Remove-Item Env:CONTRIBMATCH_MEMORY_RUN -ErrorAction SilentlyContinue
```

Send both report JSON outputs (or the first failure plus logs). Recreating the
container resets cgroup peaks; the separate database copies avoid inheriting
test profiles/turns across caps. `down` retains the image, database copies and
reports and affects only this named benchmark project.

If diagnostics alone are needed before stopping a failed container:

```powershell
.\.venv\Scripts\python.exe scripts/container_memory.py --compose-file compose.memory.yaml --project contribmatch-memory-v2
```

The helper selects only state/image/limit/cgroup fields; avoid full `docker
inspect` output because other configurations can contain credentials.
