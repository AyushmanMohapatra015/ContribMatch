# ContribMatch product roadmap

Help a student choose an open-source issue they can start and take a
concrete first step. Prioritize changes that improve that decision or make
it easier to observe what happens next.

| Milestone | What to build | What would show it works |
| --- | --- | --- |
| 1. Better discovery across skills | Retrieve candidates across two explicit profile languages. Evaluate which useful issues the extra query adds. Test whether learning a skill versus using a familiar one requires different retrieval. | Independent reviewers judge the top results and record relevant issues found only by the second query. Track quota use, latency, and partial results. |
| 2. Contribution briefs | Give shortlisted issues a sourced brief with prerequisites, a setup reference, related PRs, and a suggested first step. Use the existing live activity check and repository guides. | A reviewer can follow the links for each factual claim, and a student can name and attempt the first step. |
| 3. Contribution progress | Let students record a public issue or PR link and review their progress across sessions. Add a way to share a shortlist with a mentor in a workshop. | A student can resume in a later session. Mentors can distinguish self-reported progress from public GitHub evidence. |
| 4. Workshop pilot | Provide a stable hosted demo with sample profiles. Compare ContribMatch and GitHub search in a small student session, rotating which tool participants try first. | Report time to select an issue, whether students attempt it, and where they get stuck. Keep this separate from the blind ranking study. |

## First month

1. Ship multi-language discovery and begin collecting ratings for the
   existing blind comparison. Preserve the frozen baseline when testing
   richer retrieval.
2. Build a contribution brief for one workflow, such as tests or
   documentation, and verify it against public repository evidence.
3. Run a small practice session. Use observed friction to choose
   between better briefs and persistent progress for the next build.
4. Prepare the college demo around one recorded end-to-end example and
   the evidence collected. Use those findings to guide the website design.

For the pilot, keep the first success signal simple. A student selects an
issue and names a feasible next action. Track attempts separately. Publish
sample sizes and incomplete outcomes so the pitch reflects what was observed.

## Evidence checkpoint: December 26, 2026

The live API rehearsal passed for discovery, an issue brief, saved next steps,
linked submission checks, mentor export and session cleanup. See the
[verification record](../docs/workflow-verification.md). Offline integration
tests cover resuming saved progress after app recreation with a stable database,
session key and cookie, including ownership and reset behavior. Local demo
instructions now explain how to retain that key.

Independent relevance ratings and student first-step observations remain
pending; follow the [evaluation study protocol](../docs/evaluation-study-protocol.md)
to collect them before choosing a discovery or ranking change. Browser
redesign (see the [flagship demo blueprint](../docs/flagship-demo-blueprint.md))
and hosted verification remain deferred.

## University demo checkpoint for January 17, 2027

Revisit the university demo and Codex credit request after 25 days. Review the
product changes and any student evidence available then. Decide what to show,
which ContribMatch improvements need credits, and whether the university's
award terms allow using part of the credits for other projects.
