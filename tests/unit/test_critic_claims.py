"""The critic's per-product claim check and the safe text (issue B5, PR-3, second commit).

A draft whose claim a named product does not make, an excluded row, or missing safety flags ends in the safe text, never in the
draft. Drafts are scripted (the template answerer writes no claims), the products come from small dicts, no network, no keys.
"""
import json

import pytest

from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.nodes.answerer import UNVERIFIED, repair_answer
from voice_aisle_agent.agent.nodes.critic import critic

BASE = FakeRagSearch()({"query": "volcano science kit", "top_k": 1})["results"][0]["product"]


def toy(doc_id, title, features, age=5):
    return {**BASE, "doc_id": doc_id, "title": title, "features_text": features, "min_age_years": age, "price": 10.0,
            "piece_count": None, "price_per_piece": None, "brand": None}


A = toy("a-1", "Maple Blocks Set", "Wooden blocks. No small parts. Non-toxic paint.")
B = toy("b-1", "Pine Puzzle Box", "A puzzle box for play.")
EMPTY = toy("e-1", "Plain Rattle", "")
NONE_TEXT = toy("n-1", "Quiet Bear", None)


def row(p):
    return {"doc_id": p["doc_id"], "title": p["title"], "price": p["price"], "min_age_years": p["min_age_years"], "piece_count": None,
            "price_per_piece": None, "brand": None, "source": "private", "citation_ids": [p["doc_id"]]}


def draft(text, *products, flags=()):
    return {"text": text, "spoken_summary": "I found options.", "comparison_table": [row(p) for p in products],
            "citations": [{"type": "private", "doc_id": p["doc_id"]} for p in products], "safety": {"blocked": False, "flags": list(flags)},
            "missing_info": ["rating"]}


def state_for(answer, *products, flags=(), age=None):
    return {"draft_answer": answer, "private_results": [{"doc_id": p["doc_id"], "score": 0.9, "product": p} for p in products], "live_results": [],
            "safety_flags": list(flags), "constraints": ({"child_age_years": age} if age is not None else {}), "revisions": 0}


def judge(answer, *products, **kwargs):
    result = critic(state_for(answer, *products, **kwargs), Dependencies(rag_search=None, web_search=None))
    return result.updates["critic_report"], result.updates["revisions"]


# ---- a claim is judged against the product it is about -----------------------------------------------------------
def test_a_claim_about_the_product_that_has_it_passes():
    report, revisions = judge(draft("- Maple Blocks Set: recommended age 5 and up, $10.00.\nMaple Blocks Set has no small parts.", A, B), A, B)
    assert report == {"grounded": True, "issues": []} and revisions == 0


def test_a_claim_about_the_other_product_fails_even_though_a_different_product_has_it():
    text = "- Maple Blocks Set: recommended age 5 and up, $10.00.\n- Pine Puzzle Box: recommended age 5 and up, $10.00.\nPine Puzzle Box has no small parts."
    report, revisions = judge(draft(text, A, B), A, B)
    assert report["grounded"] is False and revisions == 1
    assert any(i.startswith("unsupported claim: no small parts") and "b-1" in i for i in report["issues"])


def test_the_same_claim_on_the_line_of_the_product_that_has_it_passes():
    text = "- Maple Blocks Set: recommended age 5 and up, $10.00. It has no small parts.\n- Pine Puzzle Box: recommended age 5 and up, $10.00."
    assert judge(draft(text, A, B), A, B)[0]["grounded"] is True


def test_a_claim_in_a_sentence_that_names_no_product_is_judged_against_every_table_product():
    text = "Here are 2 options:\n- Maple Blocks Set: x.\n- Pine Puzzle Box: y.\nAll of these have no small parts."
    report, _ = judge(draft(text, A, B), A, B)
    assert report["grounded"] is False and any("b-1" in i for i in report["issues"])
    both = toy("b-2", "Cedar Peg Board", "No small parts for little hands.")
    text2 = "Here are 2 options:\n- Maple Blocks Set: x.\n- Cedar Peg Board: y.\nBoth have no small parts."
    assert judge(draft(text2, A, both), A, both)[0]["grounded"] is True


@pytest.mark.parametrize("empty", [EMPTY, NONE_TEXT], ids=["empty text", "null text"])
def test_an_empty_or_null_evidence_text_makes_a_claim_unsupported(empty):
    text = f"- {empty['title']}: recommended age 5 and up, $10.00. {empty['title']} is non-toxic."
    report, _ = judge(draft(text, empty), empty)
    assert report["grounded"] is False and any("non-toxic" in i for i in report["issues"])


def test_a_claim_about_a_product_that_is_not_in_the_evidence_is_unsupported():
    ghost = toy("g-1", "Ghost Toy", "No small parts.")
    text = "- Ghost Toy: recommended age 5 and up, $10.00. Ghost Toy has no small parts."
    report, _ = judge(draft(text, ghost), A)                         # the answer's row is not a retrieved product
    assert report["grounded"] is False


def test_the_grounding_issues_are_still_reported_with_the_claim_issues():
    answer = draft("- Pine Puzzle Box: x.\nPine Puzzle Box has no small parts.", B)
    answer["citations"] = []
    report, _ = judge(answer, B)
    assert any("cites something that is not in the citation list" in i for i in report["issues"]) and any(i.startswith("unsupported claim") for i in report["issues"])


# ---- an excluded row and missing safety flags --------------------------------------------------------------------
def test_a_row_the_age_policy_excludes_is_an_issue():
    too_old = toy("o-1", "Teen Kit", "A kit.", age=12)
    report, _ = judge(draft("- Teen Kit: recommended age 12 and up, $10.00.", too_old), too_old, flags=["for_child"], age=4)
    assert report["grounded"] is False and any("excluded by the age policy" in i for i in report["issues"])


def test_a_warned_row_without_its_safety_flags_is_an_issue_and_with_them_it_passes():
    unknown = toy("u-1", "Mystery Plush", "Soft.", age=None)
    answer = draft("- Mystery Plush: recommended age not stated, $10.00. Age not stated for Mystery Plush: check the box before buying.", unknown)
    report, _ = judge(answer, unknown, flags=["for_child"], age=5)
    assert report["grounded"] is False and any("needs the safety flags age_not_stated" in i for i in report["issues"])
    flagged = {**answer, "safety": {"blocked": False, "flags": ["for_child", "age_not_stated"]}}
    assert judge(flagged, unknown, flags=["for_child"], age=5)[0]["grounded"] is True


def test_no_child_means_no_age_assessment_but_the_claim_check_still_runs():
    unknown = toy("u-1", "Mystery Plush", "Soft.", age=None)
    assert judge(draft("- Mystery Plush: x.", unknown), unknown)[0]["grounded"] is True
    report, _ = judge(draft("- Mystery Plush: x.\nMystery Plush is hypoallergenic.", unknown), unknown)
    assert report["grounded"] is False


# ---- the repair path never returns a draft that still has a violation ---------------------------------------------
BAD = "- Maple Blocks Set: x.\n- Pine Puzzle Box: y.\nPine Puzzle Box has no small parts."


def test_repair_answer_ends_in_the_safe_text_when_a_claim_remains():
    results = [{"doc_id": p["doc_id"], "score": 0.9, "product": p} for p in (A, B)]
    fixed = repair_answer(draft(BAD, A, B), results, [])
    assert fixed["text"] == UNVERIFIED and fixed["comparison_table"] == [] and fixed["citations"] == []
    assert "ungrounded_after_revision" in fixed["safety"]["flags"]


def test_repair_answer_keeps_a_clean_draft_unchanged():
    results = [{"doc_id": p["doc_id"], "score": 0.9, "product": p} for p in (A, B)]
    clean = draft("- Maple Blocks Set: x. It has no small parts.\n- Pine Puzzle Box: y.", A, B)
    assert repair_answer(clean, results, []) == clean


def test_repair_answer_judges_an_excluded_row_and_missing_flags_with_the_age_plan():
    too_old = toy("o-1", "Teen Kit", "A kit.", age=12)
    results = [{"doc_id": "o-1", "score": 0.9, "product": too_old}]
    plan = {"applied": True, "child_age_years": 4.0, "for_child": True, "exclude_unknown_age": False}
    fixed = repair_answer(draft("- Teen Kit: x.", too_old), results, [], age_plan=plan)
    assert fixed["text"] == UNVERIFIED
    assert repair_answer(draft("- Teen Kit: x.", too_old), results, [])["text"].startswith("- Teen Kit")     # no plan: no age assessment


def test_a_draft_with_no_rows_but_a_claim_ends_in_the_safe_text():
    fixed = repair_answer(draft("This toy is non-toxic."), [], [])
    assert fixed["text"] == UNVERIFIED


def test_the_flag_ungrounded_after_revision_is_added_once():
    results = [{"doc_id": p["doc_id"], "score": 0.9, "product": p} for p in (A, B)]
    once = repair_answer(draft(BAD, A, B, flags=["ungrounded_after_revision"]), results, [])
    assert once["safety"]["flags"].count("ungrounded_after_revision") == 1


# ---- through the graph: a scripted answerer keeps writing the bad claim --------------------------------------------
def graph_turn(tmp_path, text):
    path = tmp_path / "p.json"
    path.write_text(json.dumps([{**A, "title": "Maple Blocks toy Set"}, {**B, "title": "Pine Puzzle toy Box"}]), encoding="utf-8")
    deps = Dependencies(rag_search=FakeRagSearch(path), web_search=FakeWebSearch())

    def scripted(state, deps_):
        from voice_aisle_agent.agent.runtime import StepResult
        products = [r["product"] for r in state["private_results"]]
        answer = draft(text, *products)
        return StepResult(updates={"draft_answer": answer}, summary="scripted draft")

    return Conversation(deps, overrides={"answerer": scripted}).ask("a toy for my 5 year old")


def test_a_claim_about_one_of_two_products_never_reaches_the_user(tmp_path):
    trace = graph_turn(tmp_path, "- Maple Blocks toy Set: x.\n- Pine Puzzle toy Box: y.\nPine Puzzle toy Box has no small parts.")
    answer = trace["answer"]
    assert answer["text"] == UNVERIFIED and answer["comparison_table"] == [] and "ungrounded_after_revision" in answer["safety"]["flags"]
    nodes = [s["node"] for s in trace["steps"]]
    assert nodes.count("critic") == 2 and nodes.count("answerer") == 2 and nodes[-1] == "guard_out"
    assert any(e.startswith("critic:") and "unsupported claim" in e for e in trace["errors"])


def test_the_same_claim_about_the_product_that_has_it_reaches_the_user(tmp_path):
    trace = graph_turn(tmp_path, "- Maple Blocks toy Set: x. It has no small parts.\n- Pine Puzzle toy Box: y.")
    assert trace["answer"]["text"].startswith("- Maple Blocks toy Set") and "ungrounded_after_revision" not in trace["answer"]["safety"]["flags"]
    assert [s["node"] for s in trace["steps"]].count("critic") == 1
