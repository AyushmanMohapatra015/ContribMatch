# Restricted deployment preparation — deployment deferred

Finish local acceptance first. No cloud resources have been provisioned and no
hosting charges authorized by this document. Review the actual service and disk
price, available account credits and post-credit charges before creating anything.

Use a single Docker web service from the tested commit. Set:
- DATABASE_PATH=/data/contribmatch.db
- RESTRICTED_DEMO=true
- DEMO_ACCESS_PASSWORD: a randomly generated secret of at least 32 characters,
  entered only in the host secret UI (never Git, build arguments or chat)
- AGENT_ENABLED=false
- LANGSMITH_TRACING=false
- HF_HUB_OFFLINE=1

Use HTTPS and sign in with username `demo` and the configured password. The shared password gates entry; V2 sessions additionally scope profile access.
Use synthetic/public demo profiles, never upload
the original personal database. Health path: `/api/v1/health`, intentionally
unauthenticated and limited to aggregate status. Keep provider keys unset.

Attach persistent storage at /data; only files under the mount persist. Verify
uid 10001 can create/write the SQLite file on the mounted volume; do not assume
image-time chown applies to a runtime mount. Keep one worker/instance. Select
memory using measured agent-disabled workloads and host startup behavior; the
V2 512 MiB workload failed its headroom gate. The 2 GiB offline run passed,
but does not establish hosted capacity or account pricing. See memory-results.md.

After startup, use the host service shell to initialize/ingest a public demo
index and embed it using repository CLI instructions. Disk access is needed at
runtime, not during build. Do not copy local private profiles into the image.
Verify unauthenticated UI/API return 401, authenticated requests work, and agent
calls remain disabled. Create a synthetic profile, record its ID, restart the
service and confirm it persists. Verify indexed search after restart. Delete
test data or retain only clearly synthetic records. Keep WAL-safe database
backups; do not rely on raw file copies while SQLite is writing.

Official references checked 2026-11-28:
- https://render.com/docs/docker
- https://render.com/docs/disks
- https://render.com/docs/health-checks
- https://render.com/docs/configure-environment-variables

Hosting execution, billing selection, mounted-volume permissions and restart
verification are PENDING. No native Render authentication feature is assumed.

## V2-06 session ownership

The shared-demo gate remains available, with the paid agent disabled in restricted
mode. Anonymous per-session ownership now additionally protects profiles and
profile-based recommendations/agent evidence. See docs/sessions.md. Hosted
operators must set HOSTED_MODE=true, a persistent random SESSION_SECRET of at
least32 characters, and COOKIE_SECURE=true behind HTTPS before serving real data.
This does not verify GitHub identity or make paid public access deployment-ready.
