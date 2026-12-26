# ContribMatch V2 demo

Use a synthetic profile and a separate copy of an indexed local corpus. In
PowerShell from the project directory, replace the source path if your
expanded corpus uses a different filename. Choose a fresh destination if the
demo copy already exists.

Before starting a demo that must resume saved progress after restarting the
server, configure a persistent `SESSION_SECRET` in your ignored `.env` file.
Generate a value once with the following command, then save it as
`SESSION_SECRET=<generated value>` in `.env`. Keep that same value and database
for subsequent starts. Treat the value as a secret.

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Without a configured key, each app start generates a new key and rejects old
session cookies. Saving the database alone does not restore session access.
Keep the same browser cookie too; anonymous progress has no account recovery.
The session expires after seven idle days or thirty days in total. See
[session behavior](sessions.md). Use a persistent mounted database, a stable
key, and HTTPS cookie settings for a hosted demo as described in
[deployment](deployment.md).

```powershell
.\.venv\Scripts\python.exe scripts/backup_database.py --source data/corpus-v2.db --destination data/demo-v2.db
if ($LASTEXITCODE -ne 0) { throw 'Unable to create demo database' }
$env:DATABASE_PATH = 'data/demo-v2.db'
$env:AGENT_ENABLED = 'false'
$env:LANGSMITH_TRACING = 'false'
$env:HF_HUB_OFFLINE = '1'
.\.venv\Scripts\python.exe -m uvicorn contribmatch.main:app --host 127.0.0.1 --port 8012
```

Use the existing local MiniLM cache. Before recording, check
`http://127.0.0.1:8012/api/v1/health` and confirm the populated issue and index
counts. Open `http://127.0.0.1:8012/` manually.

## Rehearse the global workflow

In a second PowerShell window, run the rehearsal while the local app is serving.
It uses live GitHub results and a fresh anonymous session. It reports the first
issue's current availability and citations, saves the suggested next step,
and checks that the plan persists on a later request. It checks batch GitHub
status and verifies the mentor export includes the plan and live issue status.
Its fresh session is reset on success and on failures after a session is created.
The agent stays disabled.

```powershell
.\.venv\Scripts\python.exe scripts/rehearse_workshop.py --port 8012 --query documentation --language Python
```

To exercise linked submissions too, supply a public PR with
`--submission-url https://github.com/AyushmanMohapatra015/ContribMatch/pull/95`.
The rehearsal links it to its temporary saved entry, checks the PR through the
batch API, and verifies its timestamped status appears in the mentor export.
Use this as a synthetic association for demonstrating the workflow. A real
student should supply the PR for their own contribution. The rehearsal validates
persistence across requests and resets its temporary progress afterward.
Live execution needs GitHub access and may fail when quota or status checks
are unavailable. The offline rehearsal tests exercise real application routes
with synthetic GitHub responses.

See the [December 26 live verification record](workflow-verification.md) for the
observed API result and its limits.

If GitHub returns an empty or rate-limited response, record the failure and run
the local search demo below. A passing rehearsal verifies the API workflow at that
moment. Collect student feedback separately during the workshop.

## Show the current website

1. Create a sample developer profile and show that recommendations include
   score breakdowns and available issue activity. Open a GitHub citation to
   show where viewers can confirm whether the issue is still actionable.
2. Search for a topic such as “Python testing”. Show keyword and hybrid search
   with the same query, then apply a language or label filter. If hybrid search
   is unavailable, check the model cache and index instead of presenting a
   keyword result as a hybrid result.
3. Show the privacy notice. Select **Reset my session** and confirm the
   visible profile and conversation are cleared.

The expanded evaluation used a snapshot of 3,007 indexed open issues across
15 repositories. On a fixed pool of 40 AI-assisted judgments, personalized
ranking scored 0.7197 nDCG@10 and hybrid scored 0.7046. The sample had two
profiles and supports a descriptive comparison on that pool. See the
[report](evaluation-report.md) for the evaluation design and limitations.

The local demo keeps the paid agent off. The separately recorded provider
test verified backend completion. For the hosted demo, follow the
[restricted deployment guide](deployment.md).

## Run a student practice session

Give each student the same task for both tools: find an open issue they would
consider contributing to and name the first action they would take. Use their
skill interests or try a sample such as Python documentation, TypeScript web
testing, or Rust CLI tools. Alternate which tool students use first and give
each tool the same time limit. Ask students to choose a different issue in the
second round so they have to search again.

Use anonymous participant codes. For each round, record the tool, its order,
time to first choice, the chosen public issue URL, the proposed first step,
and any blocker. Record timeouts and rounds with no choice. Ask separately
whether students attempted the task afterward. Report the number of students
and incomplete rounds with any timing results.

Copy the [blank rounds sheet](workshop-rounds.csv) to `data/workshop-pilot/rounds.csv`
and keep the filled copy local. Use `contribmatch` and `github` for the tool,
`1` or `2` for order, and `selected`, `timeout`, or `no_choice` for the outcome.
Record `selected` only once the student gives both an issue and a first action.
Fill time, issue URL and first action for selections. Set `attempted` to
`yes`, `no`, or `unknown` and update it when follow-up arrives. Use the blocker
field for friction in any round. Leave selection and follow-up fields blank
for an unsuccessful round.

Use an HTTPS `github.com/owner/repository/issues/number` URL. The summary rejects
other links and repeated selections of the same issue by one participant,
including case differences and comment/query suffixes. It checks the URL form
offline; it does not verify that the issue exists, is public, is open, or that
the proposed action is feasible. Confirm those separately while observing the
session. If a participant reused an issue, correct a transcription error or
repeat that round with a different issue before including it in the comparison.
Keep the original notes; do not substitute a fabricated issue or action.

```powershell
.\.venv\Scripts\python.exe scripts/summarize_workshop.py data/workshop-pilot/rounds.csv
```

Report selection counts and missing rounds alongside timing. Each tool's median
uses its successful rounds. The paired time difference uses only students who
selected an issue with both tools and reports how many qualified. A negative
difference means ContribMatch took fewer seconds in that paired sample.

The report includes selection rates with recorded-round denominators, missing
round counts, outcomes by tool order, paired selection outcomes (both tools,
only one tool, or neither), and counts of rounds with a recorded blocker.
An unrecorded round is missing data, not a failed selection. A tool with no
recorded rounds has a null selection rate; an observed round with no selection
has a zero rate. Blocker text and participant codes are omitted from the JSON.
A blank blocker field means none was recorded, not proof that no friction
occurred. Keep the input CSV private.

Inspect the order breakdown before interpreting timing: familiarity from the
first round can affect the second, and students work on different issues of
potentially different difficulty. Selection speed and a named action do not
establish relevance or task completion. This small pilot remains descriptive
and separate from independent blind ranking judgments.
