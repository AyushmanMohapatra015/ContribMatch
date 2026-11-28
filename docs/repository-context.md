# Repository context tool (V2-09)

The optional agent has a fifth read-only tool, `get_repo_context(repo, path='')`.
An empty path lists the public repository's default-branch root. A nonempty path
must be exactly `CONTRIBUTING.md`, `.github/CONTRIBUTING.md`, or
`docs/CONTRIBUTING.md`. The agent can use the root listing to choose a guide;
there is no recursive crawl, source-code reader, shell execution or write API.

The client checks public repository metadata, then reads the GitHub Contents API
with an explicit default-branch ref. It refuses private repositories, renamed
repository redirects, URL inputs, traversal, encoded traversal, backslashes,
query strings and all other file paths. It does not fetch API-provided download
URLs or follow submodule/symlink targets. GitHub can return a same-repository
symlink's file content directly; this is still untrusted content and does not
cause another target request by this client. API rate limits and bounded retries
use the existing client policy. Missing or unsupported guides produce a safe
tool error; the agent must explain the limitation rather than invent guidance.

Each HTTP response is streamed with a 256 KiB limit on decompressed bytes before
JSON/base64 parsing. Larger responses fail safely. UTF-8 guide text is truncated
to 4,096 bytes without splitting a character. Root output keeps at most 50 names
and 4,096 bytes; file/link contents are not fetched. `truncated` reports these
output cuts. Metadata and wrapper fields are additional to the text limit.
The agent's existing total input guard may reject an oversized combined context.

Successful results are cached in process memory for 15 minutes, keyed by
case-insensitive repository and exact path, with at most 100 entries. Only
public context is shared between scoped tool instances. Failures are not cached.
Separate workers have separate caches; cache misses can fetch concurrently.
Every miss normally needs two GitHub reads: public metadata and root/file data.

All tool evidence sent to the model is wrapped in
`<untrusted_github_content>` delimiters, with embedded angle brackets and
ampersands escaped so repository text cannot close the wrapper. System
instructions forbid following commands or role instructions in that content.
Only tool-produced `html_url` source fields establish citation provenance;
embedded links in body/title/guide text do not. Context source URLs are generated
from the validated repository, default branch and allowed path, ignoring response
download/HTML links. Existing UI text rendering is preserved.

These controls reduce prompt-injection exposure; they do not prove that a live
model will always ignore malicious text, or that its summary follows the source.
The tool exposes snapshots, not verified effort estimates or complete repository
inspection. GitHub reads use the configured GitHub credential when present;
retrieved context can be sent to the chosen LLM during an enabled agent run.
Normal provider reservations, model/tool call limits and session isolation apply.

Validation includes offline HTTP, stream limits, compression, cache, malformed
input, citation and LangGraph tests with fake models. An anonymous live check
read `astral-sh/ruff`'s root (758 bytes) and `CONTRIBUTING.md` (4,096 bytes,
truncated). No paid-provider request was made.

API behavior reference: [GitHub repository contents documentation](https://docs.github.com/en/rest/repos/contents?apiVersion=2022-11-28).
