"""Planner: private catalog only, or private plus live search.

Words such as "current", "latest", "available now" make the router set needs_live_data, which adds web.search.
Skeleton: rules only; issue B4 replaces them.
"""
from __future__ import annotations

from voice_aisle_agent.agent.runtime import StepResult


def planner(state: dict, deps) -> StepResult:
    sources = ["rag", "web"] if state.get("needs_live_data") else ["rag"]
    criteria = ["price", "min_age_years"] + (["availability"] if "web" in sources else [])
    plan = {
        "sources": sources,
        "retrieval_fields": ["price", "min_age_years", "sub_category"],
        "comparison_criteria": criteria,
    }
    reason = "Use the private catalog and live search because the request asks for current data" if "web" in sources \
        else "Private catalog only; the request does not ask for current data"
    return StepResult(updates={"plan": plan}, summary=reason, output=plan)
