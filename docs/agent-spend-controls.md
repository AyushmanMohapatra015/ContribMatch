# Agent spending controls

The optional HTTP agent remains disabled by default. Enabling `AGENT_ENABLED`
alone is insufficient: the API returns 503 until `LLM_PROVIDER`, `LLM_MODEL`,
both input/output prices, daily/total USD limits and daily/total request limits
are set. Use the current provider price for the exact model and billing mode;
never copy a price from another model. No live provider call was made for this
implementation.

`provider_budget_ledger` is created by schema v4. Back up a v3 database before
running a new server, because startup migrates it. A run reserves up to four
model calls, each with 12,000 input and 1,024 output tokens, in a single SQLite
`BEGIN IMMEDIATE` transaction. The reservation initially counts at full cost
against the UTC day and lifetime limits. Only a fully completed run with valid
usage metadata for every model call refunds unused allowance. Errors, timeouts,
partial answers, missing/invalid usage and process crashes keep the full charge.
Request quotas count reserved runs, including failures. Changing configuration
does not reset ledger history; the lifetime cap includes earlier runs.

Model turns stop after four and tool calls after five. The HTTP prompt is capped
at 3,500 characters. Before each model call, application message representations
are limited to 12,000 UTF-8 bytes. Both provider adapters set a 1,024-token
generation cap. Provider serialization and tokenizer details can add tokens beyond
the local byte guard; this is an application allowance, not a provider hard stop
or a precise invoice. If reported usage violates the expected bounds, the full
reservation is retained. Keep an allowance well below the remaining prepaid
balance and watch provider usage directly.

These controls apply to `/api/v1/agent/chat` instances using the same persistent
SQLite database. CLI scripts, other apps, leaked keys, multiple databases and
provider-side retries or billing adjustments are outside this ledger. They cannot
guarantee that a linked card will never be charged. A verified provider-side
spending hard stop, if available, is still preferable before public paid access.
Keep `AGENT_ENABLED=false` for a public or restricted demo until the provider
account's charging behavior and hosted operations are checked.

The server logs only a random request ID, route, completion state, latency,
model/tool counts, usage counts and sanitized exception type/origin. It does not
log prompts, tool results, cookies or keys. `LANGSMITH_TRACING=false` should stay
in place for browser users because provider/graph tracing may capture content;
sanitized tag-only tracing is not configured. The earlier Gemini partial response
remains a separate, time-boxed Free Tier diagnostic, not a release blocker.
