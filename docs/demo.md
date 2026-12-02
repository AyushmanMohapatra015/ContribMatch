# ContribMatch V2 demo

Use a synthetic profile and a separate copy of an indexed local corpus. In
PowerShell from the project directory, replace the source path if your
expanded corpus uses a different filename. Choose a fresh destination if the
demo copy already exists.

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
