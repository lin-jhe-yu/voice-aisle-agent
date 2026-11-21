# 004 - Review intensity
Issue: [A14]   Owner: Lawrence   Date: 2026-11-20   Status: accepted (already in CONTRIBUTING.md and docs/TEAM.md)

## Context

Five people merge into one repository in about two weeks. Review must catch real mistakes without becoming the bottleneck.

## Options considered

| Option | Problem |
|---|---|
| Everyone merges their own work | no second look; interface mismatches show up at integration |
| Two approvals | too slow with this schedule |
| **One approval from a named reviewer** | chosen |
| An AI as the reviewer | most code here was drafted with an AI, so its blind spots are the same; it cannot replace a teammate who reads and understands the change |

## Decision

1. One approval before merge, from the person named in the issue's `Reviewer:` line: the owner of the next issue that depends on this one, or, when no other role depends on it, a backup chosen to spread the load.
2. The due date of an issue is when its pull request merges, so open the pull request one day earlier. There is no separate review deadline; the reviewer answers within a day. Nothing merges on silence.
3. Changes to `docs/contracts/` need the explicit approval of the main consumer, and start with a `contract-change` issue.
4. The author merges after the approval.
5. An AI is not a step in the process. Anyone may ask one for a first look; it never replaces the approval.
6. Not enforced by GitHub yet. Branch protection and an automatic test run are planned for the next round. Do **not** switch on "Require review from Code Owners" while one person owns a path and writes most of its pull requests: an author cannot approve their own pull request, so the merge would be blocked.

## Evidence

In the first week one reviewer found real problems twice: the contracts review (a blocked turn had no valid trace, and two names for the audio path) and the data build review (prices read from "from 4 sellers" and bare common words kept as brands).

## Consequences

The reviewer is written on every issue, so authors know whom to ask, and the review load is counted in `docs/TEAM.md` and the meeting note.
