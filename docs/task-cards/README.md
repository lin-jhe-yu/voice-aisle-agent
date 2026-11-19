# Task cards
Issue: -   Owner: Teammate5   Date: 2026-11-17   Status: draft

A task card is a self-contained instruction block that a person pastes into Claude Code to run an operation on the repo or on GitHub. Claude (chat) is used to discuss and draft; Claude Code runs the cards.

## Template

  TASK CARD: <short title>
  Repo: <owner/name> (run in the repo folder)
  Goal: <one sentence>
  Read first: <files, issues, pull requests>
  Do not: <boundaries; always include: never push to main, never merge, no secrets>
  Step 0 - read-only checks, then STOP: <what to check, what plan to show, wait for "go">
  Step 1..n: <exact edits, with the exact text to write>
  Done when: <checkable conditions>
  Report: <what to print: links, tables, failures>

## Rules

1. Step 0 never changes anything.
2. A card names exact files, issue numbers, and text. It never relies on memory of earlier chats.
3. If a step fails, continue with the rest and list the failures at the end.
4. Reusable cards live in this folder; one-off cards live in the chat.
5. After a card runs, the person checks the pull request or the result before merging.
6. Run every test command inside the project environment, in the same command: `. .venv/bin/activate && python -m pytest`. Each command starts a fresh shell, so an earlier activation does not carry over.
7. Chain commit and push after the tests with `&&`. Never commit or push after a failed test run.
8. Before committing, run `git diff --stat` and read the diff of every changed file. If a file lost lines that the card did not ask you to remove, stop and do not commit.
