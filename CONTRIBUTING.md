# Contributing

The single source of the team's working rules. Where files go and how they are named: [docs/CONVENTIONS.md](docs/CONVENTIONS.md). Plan, schedule, and gates: [docs/PLAN.md](docs/PLAN.md).

## 1. The flow

```
issue (Due, Owner, Deliverable, acceptance criteria)
  -> branch  <module>/<code>-<short-name>      e.g. mcp/B1-rag-search
  -> code + its write-up in the same pull request
  -> PR with "Closes #<number>", one reviewer
  -> merge -> issue closes -> board moves to Done
```

## 2. Issues

- No issue, no work. Every issue starts with `Due:` (a date in CST, meaning 23:59 Central), `Owner:`, `Depends on:`, and `Deliverable:`.
- Titles carry a stable code such as `[B3]`. Use the code, not the GitHub number, when referring to other issues; pull requests share the number sequence.
- Acceptance criteria should be executable: a test, or a command that proves it works.
- A decision or a meeting outcome becomes a note in `docs/decisions/` (or an issue comment) or it did not happen.

## 3. Documents and issues

Documents live in the repo. Issues carry conversation and progress.

| Put in the repo | Put in the issue |
|---|---|
| Findings (`docs/findings/`), decisions (`docs/decisions/`), final docs, scorecards, prompts, slides | Status updates, questions, blockers, a two- or three-line summary of a finding, and the link to it |

The write-up for a piece of work ships in the same pull request as the code, and the issue's `Deliverable:` line lists both.

## 4. Branches and pull requests

- Never push to `main`. One branch per issue: `<module>/<code>-<short-name>` with module one of `data`, `mcp`, `agent`, `voice-ui`, `eval-docs`, `docs`, `chore`.
- Keep pull requests small: one concern each. The description contains `Closes #<number>`.
- Before opening: acceptance criteria met, tests or a reproducible command included, no secrets, comments in English, contracts respected, write-up updated, every path in the issue's `Deliverable:` line is in the PR (or the description says why it moved).

## 5. Review

| Rule | Detail |
|---|---|
| Who | One required reviewer per PR: the owner of the nearest issue that depends on this PR's issue (the first consumer of its output), not the author. If the author is the only consumer, the owner of the nearest issue this one depends on; otherwise the backup named in the issue's Reviewer line. Name the reviewer in the PR description and request them with `gh pr edit <number> --add-reviewer <handle>`. Others may comment; only one approval is needed. The issue's `Reviewer:` line names the reviewer; request that person when you open the pull request. |
| Check | Matches the contract; no secrets; it runs; comments in English; deliverable paths exist |
| Skip | Naming preferences and style nitpicks |
| Time | Answer a review request within a day if you can; this is a norm, not a merge trigger. Nothing is merged on silence: if a review is stuck, ping the reviewer in the team chat, and if it is still stuck at the next live check (11-23, 11-28, 11-30, or 12-01), the team picks another reviewer. |
| No review needed | Documentation typos and fixture updates |
| Review required | Any change to `docs/contracts/` needs the main consumer's explicit approval (as in the "Who" row). Every other module owner is @mentioned and may raise concerns at any time; a concern after merge becomes a `contract-change` issue. Open a `contract-change` issue first |
| Emergency | After the feature freeze (2026-11-29 at 23:59) only fixes are merged. The author may merge first after asking for a review, and the review follows afterwards. This never applies to changes in `docs/contracts/`, which always need the main consumer's explicit approval |

## 6. When you finish an issue

Take work in this order:

1. Review other people's pull requests.
2. Unblock issues labeled `blocked` if you can help.
3. Take the highest-priority issue in Ready (any module; the critical path first). A Backlog-column issue may be pulled only if everything it depends on is Done; move it to In progress yourself.
4. Do stretch tasks for your own module.
5. Add tests, docs, and prompt disclosure.

Do not invent features. Put new ideas in an issue labeled `backlog-optional`; the team decides at the next live check, or in the issue.

## 7. Limits

- At most two issues In progress per person.
- Blocked? Add the `blocked` label and say who or what you are waiting for.
- Issues labeled `stretch` or `backlog-optional` do not start until every `must` issue is in review.

## 8. Code rules

- Comments, docstrings, identifiers, log messages, and notebook markdown are in English.
- Never commit secrets, `.env`, raw or processed data, the index, audio, or logs. Keep `.env.example` current.
- Keep the LLM provider swappable through environment variables (`LLM_PROVIDER`, `LLM_MODEL`). Tool calling stays enabled.
- Never fabricate data, scores, or citations. Missing values are null or "unknown", and the docs say so.
- Factual product claims carry a citation: a `doc_id` (the dataset's `Uniq Id`) for private data, a URL for live data.
- Log every tool call (request, response, timestamp, source) and every important prompt.
- Every prompt lives in `prompts/` with its node and version.
- Tests must run without API keys, using `fixtures/` and a fake LLM.
- Strip notebook outputs before committing, except the reference notebooks named in docs/CONVENTIONS.md, which keep theirs (no absolute paths or secrets in them). Shared code goes in the package, not in notebooks.

## 9. Meetings and time zone

All dates and times are America/Chicago. A `Due:` date means 23:59 Central that day.

- Team meeting: Thursday 2026-11-19, 3:00 pm. After that there are no weekly meetings; work is asynchronous.
- Daily status: from 2026-11-23 to 2026-12-01, leave one line on your own issue each day.
- Live 15-minute checks, online: Monday 11-23, Saturday 11-28, Monday 11-30, Tuesday 12-01. No meeting on Thanksgiving, 11-26.
- Gates: 2026-11-22 (data, index, contracts, skeletons), 2026-11-27 (text-only end to end), 2026-11-29 (voice end to end, ProofAgent round 1, fixes; feature freeze at 23:59). Slides finished 2026-11-30. Presentation: Wednesday 2026-12-02.

## 10. Definition of Done

Acceptance criteria pass, a test or reproducible command exists, the PR is reviewed and merged, docs and the write-up are updated, the deliverable paths exist, and the issue is closed by the PR.

## 11. AI use

We use Claude and Claude Code. Disclose AI assistance as the course requires and keep the important prompts. Everyone must understand and be able to explain what they submit.

Claude (chat) is for discussion, design, and drafting. Operations on the repo and on GitHub (branches, pull requests, issues, the project board, moving files) are run by Claude Code from task cards. A task card is self-contained and follows docs/task-cards/README.md.

## 12. Dependencies and environments

- Pin exact versions (`==`) for runtime dependencies in `pyproject.toml`. Dev tools such as pytest may use a lower bound.
- Add a dependency only through an issue, and say in the pull request why it is needed.
- Before adding or upgrading a package, check its release date and its security advisories. Do not adopt a release in its first 14 days.
- Install only inside the project virtual environment (`.venv`) and activate it in every terminal session before running anything: `source .venv/bin/activate`.
- Tools that touch many keys (gateways, proxies, evaluation harnesses) run in their own virtual environment with only the keys they need. The ProofAgent harness goes in `.venv-eval`, held by the evaluation owner.
- LiteLLM is not a dependency of the main package (two compromised PyPI releases in 2026). The ProofAgent harness uses it, so it lives only in `.venv-eval`, pinned to a checked version.
- Keep keys in `.env` only. Never paste them into chats, issues, or commits. If a package you installed is reported as compromised, rotate every key that was on that machine.
