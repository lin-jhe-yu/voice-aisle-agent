"""Critic: every claim must be backed by something that was retrieved in this turn.

The graph sends a rejected draft back to the answerer once. Mechanical checks (issue B6 adds a model check): the grounding of
rows and citations, then age_safety.violations (a claim a named product does not make, a row the age policy excludes, a warned
row without its safety flags).
"""
from __future__ import annotations

from voice_aisle_agent.agent.nodes.answerer import age_plan_for, safety_problems
from voice_aisle_agent.agent.runtime import StepResult

MAX_SPOKEN_WORDS = 40


def check_grounding(answer: dict, private_results: list, live_results: list) -> list:
    """The problems found in a draft answer (empty list means grounded)."""
    docs = {r["doc_id"] for r in private_results}
    urls = {r["url"] for r in live_results}
    issues = []
    cited = set()
    for citation in answer.get("citations", []):
        if citation["type"] == "private":
            cited.add(citation["doc_id"])
            if citation["doc_id"] not in docs:
                issues.append(f"citation {citation['doc_id']} was not retrieved")
        else:
            cited.add(citation["url"])
            if citation["url"] not in urls:
                issues.append(f"citation {citation['url']} was not retrieved")
    for row in answer.get("comparison_table", []):
        if row["doc_id"] not in docs:
            issues.append(f"table row {row['doc_id']} is not backed by a retrieved product")
        if not row.get("citation_ids") or not set(row["citation_ids"]) <= cited:
            issues.append(f"table row {row['doc_id']} cites something that is not in the citation list")
    if len(answer.get("comparison_table", [])) > 3:
        issues.append("more than three table rows")
    if len(answer.get("spoken_summary", "").split()) > MAX_SPOKEN_WORDS:
        issues.append(f"spoken summary is longer than {MAX_SPOKEN_WORDS} words")
    return issues


def critic(state: dict, deps) -> StepResult:
    draft, private = state["draft_answer"], state.get("private_results", [])
    issues = check_grounding(draft, private, state.get("live_results", []))
    issues += safety_problems(draft, private, age_plan_for(state))    # per-product claims, excluded rows, missing safety flags
    report = {"grounded": not issues, "issues": issues}
    revisions = state.get("revisions", 0) + (0 if not issues else 1)
    summary = "Every claim is backed by a retrieved document or a live source" if not issues \
        else f"{len(issues)} problem(s) found; the draft goes back to the answerer"
    return StepResult(updates={"critic_report": report, "revisions": revisions}, summary=summary, output=report)
