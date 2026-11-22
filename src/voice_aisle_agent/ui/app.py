"""Streamlit app that shows one agent turn from a trace (issue A11 skeleton).

The app reads a trace that follows docs/contracts/trace.schema.json and shows the transcript, the
answer, the agent steps with their tool calls, the comparison table, the citations, and the spoken
summary with audio playback. In this skeleton the trace comes from fixtures/; issue B11 replaces it
with the trace of a live agent run.

Run it with `scripts/run_ui.sh` (or `make demo`).

The helpers that turn a trace into display rows and HTML do not import Streamlit, so they can be
tested without it. Streamlit is imported only inside `main()`. The theme (colors, font, corners) is
in .streamlit/config.toml; the layout styles are in `PAGE_CSS` below.

Every trace value that goes into HTML is escaped first: the trace holds user input, model output,
and web content.
"""
from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = REPO_ROOT / "fixtures"
DEFAULT_TRACE = FIXTURES_DIR / "agent_trace.json"

TRACE_KEYS = (
    "trace_id",
    "conversation_id",
    "turn_index",
    "started_at",
    "input",
    "steps",
    "answer",
    "tts",
    "errors",
)

UNKNOWN = "unknown"

SOURCE_LABELS = {
    "private": "Catalog (2020)",
    "live": "Live web",
    "both": "Catalog + live web",
}


# ---------------------------------------------------------------------------
# Trace loading
# ---------------------------------------------------------------------------


def load_trace(path: Path | str) -> dict[str, Any]:
    """Read a trace file and check that it has every top-level field of the trace contract.

    Full schema validation lives in tests/contracts/; this check only gives the UI a clear error
    instead of a KeyError halfway through rendering.
    """
    path = Path(path)
    try:
        trace = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Trace file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Trace file is not valid JSON: {path} ({exc})") from exc
    if not isinstance(trace, dict):
        raise ValueError(f"Trace file must hold one JSON object: {path}")
    missing = [key for key in TRACE_KEYS if key not in trace]
    if missing:
        raise ValueError(f"Trace file {path.name} is missing fields: {', '.join(missing)}")
    return trace


def list_trace_files(folder: Path = FIXTURES_DIR) -> list[Path]:
    """Trace fixtures the user can pick in the sidebar, default trace first."""
    files = sorted(folder.glob("*trace*.json"))
    files.sort(key=lambda p: p.name != DEFAULT_TRACE.name)
    return files


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def _or_unknown(value: Any) -> str:
    return UNKNOWN if value is None or value == "" else str(value)


def format_price(value: float | None) -> str:
    return UNKNOWN if value is None else f"${value:,.2f}"


def format_age(min_age_years: float | None) -> str:
    if min_age_years is None:
        return UNKNOWN
    years = int(min_age_years) if float(min_age_years).is_integer() else min_age_years
    return f"{years}+ years"


def total_latency_ms(trace: dict[str, Any]) -> int:
    """Sum of the step latencies plus ASR and TTS time, when present."""
    total = sum(step["latency_ms"] for step in trace["steps"])
    asr = trace["input"].get("asr")
    if asr:
        total += asr["latency_ms"]
    if trace.get("tts"):
        total += trace["tts"]["latency_ms"]
    return total


# ---------------------------------------------------------------------------
# Display rows built from the trace
# ---------------------------------------------------------------------------


def transcript_view(trace: dict[str, Any]) -> dict[str, Any]:
    """What the user asked, and the ASR segments when the question was spoken."""
    user_input = trace["input"]
    asr = user_input.get("asr")
    return {
        "modality": user_input["modality"],
        "text": user_input["text"],
        "language": asr["language"] if asr else None,
        "asr_latency_ms": asr["latency_ms"] if asr else None,
        "segments": [
            f"[{seg['start']:.1f}s - {seg['end']:.1f}s] {seg['text']}"
            for seg in (asr["segments"] if asr else [])
        ],
    }


def step_rows(trace: dict[str, Any]) -> list[dict[str, str]]:
    """One summary row per agent step, in execution order."""
    rows = []
    for step in sorted(trace["steps"], key=lambda s: s["index"]):
        prompt = step.get("prompt")
        guard = step.get("guard")
        llm_calls = step.get("llm_calls", [])
        tokens = sum(c["input_tokens"] + c["output_tokens"] + c["thinking_tokens"] for c in llm_calls)
        rows.append(
            {
                "#": str(step["index"]),
                "Node": step["node"],
                "Summary": step["summary"],
                "Tools": ", ".join(call["tool"] for call in step["tool_calls"]) or "-",
                "Prompt": f"{prompt['file']} v{prompt['version']}" if prompt else "-",
                "Guard": guard["action"] if guard else "-",
                "LLM tokens": str(tokens) if llm_calls else "-",
                "Latency (ms)": str(step["latency_ms"]),
            }
        )
    return rows


def tool_call_rows(step: dict[str, Any]) -> list[dict[str, str]]:
    """The tool calls of one step: request, status, and returned ids."""
    return [
        {
            "Tool": call["tool"],
            "Arguments": json.dumps(call["arguments"], ensure_ascii=False),
            "Status": call["status"] + (" (cached)" if call["cached"] else ""),
            "Result ids": ", ".join(call["result_ids"]) or "-",
            "Error": call["error"] or "-",
            "Latency (ms)": str(call["latency_ms"]),
        }
        for call in step["tool_calls"]
    ]


def comparison_rows(trace: dict[str, Any]) -> list[dict[str, str]]:
    """The comparison table: price, recommended age, piece count, price per piece, brand, source,
    citation. Missing values show as "unknown" and are never filled in.

    Every cell is a string so that Streamlit does not have to guess one type for a column that mixes
    numbers and "unknown".
    """
    rows = []
    for item in trace["answer"]["comparison_table"]:
        rows.append(
            {
                "Product": item["title"],
                "Price": format_price(item["price"]),
                "Recommended age": format_age(item["min_age_years"]),
                "Pieces": _or_unknown(item["piece_count"]),
                "Price per piece": format_price(item["price_per_piece"]),
                "Brand": _or_unknown(item["brand"]),
                "Source": SOURCE_LABELS.get(item["source"], item["source"]),
                "Citations": ", ".join(item["citation_ids"]),
            }
        )
    return rows


def citation_rows(trace: dict[str, Any]) -> list[dict[str, str]]:
    """Citations: a doc_id for the private catalog, a URL for live data."""
    rows = []
    for citation in trace["answer"]["citations"]:
        if citation["type"] == "private":
            rows.append(
                {"type": "private", "label": "Catalog doc_id", "ref": citation["doc_id"], "retrieved_at": ""}
            )
        else:
            rows.append(
                {
                    "type": "live",
                    "label": "Live source",
                    "ref": citation["url"],
                    "retrieved_at": citation["retrieved_at"],
                }
            )
    return rows


def resolve_audio(trace: dict[str, Any], root: Path = REPO_ROOT) -> tuple[Path | None, str | None]:
    """Find the spoken answer on disk.

    Returns (path, None) when the file exists, or (None, reason) when there is nothing to play.
    `tts.audio_path` is relative to the repo root, under audio_out/ (git-ignored). Audio files are
    never committed, so a fixture's `audio_path` usually points to a missing file.
    """
    tts = trace.get("tts")
    if not tts:
        return None, "No spoken answer in this trace (text-only turn)."
    path = Path(tts["audio_path"])
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        return None, f"Audio file {tts['audio_path']} not found. It appears once TTS (A10) writes it."
    return path, None


def spoken_view(trace: dict[str, Any]) -> dict[str, Any]:
    """What the voice said, and whether the speech layer shortened the spoken summary.

    `tts.spoken_text` is the text that was actually spoken. It is shorter than
    `answer.spoken_summary` when the speech had to fit the time limit. Without speech (`tts` is
    null) the page shows the spoken summary and says that nothing was spoken.
    """
    summary = trace["answer"]["spoken_summary"]
    tts = trace.get("tts")
    if not tts:
        return {"text": summary, "spoken": False, "shortened": False, "summary": summary}
    return {
        "text": tts["spoken_text"],
        "spoken": True,
        "shortened": tts["spoken_text"] != summary,
        "summary": summary,
    }


def block_reasons(trace: dict[str, Any]) -> list[str]:
    """The reasons of every guard that returned BLOCK, in step order."""
    reasons = []
    for step in sorted(trace["steps"], key=lambda s: s["index"]):
        guard = step.get("guard")
        if guard and guard["action"] == "BLOCK":
            reasons.extend(guard["reasons"])
    return reasons


def product_cards(trace: dict[str, Any]) -> list[dict[str, str]]:
    """Short product summaries for the cards above the comparison table (same data, fewer fields)."""
    cards = []
    for item in trace["answer"]["comparison_table"]:
        cards.append(
            {
                "title": item["title"],
                "price": "Price unknown" if item["price"] is None else format_price(item["price"]),
                "age": "Age unknown" if item["min_age_years"] is None else "Ages " + format_age(item["min_age_years"]).replace(" years", ""),
                "brand": item["brand"] or "Brand unknown",
                "source": item["source"],
                "source_label": SOURCE_LABELS.get(item["source"], item["source"]),
                "citations": ", ".join(_short_ref(ref) for ref in item["citation_ids"]),
            }
        )
    return cards


# ---------------------------------------------------------------------------
# HTML pieces (escaped; rendered with st.html)
# ---------------------------------------------------------------------------


def _e(value: Any) -> str:
    return escape(str(value), quote=True)


def _is_web_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _short_ref(ref: str) -> str:
    """A doc_id stays as it is; a URL is shortened to its host."""
    return urlparse(ref).netloc if _is_web_url(ref) else ref


def _seconds(ms: int) -> str:
    return f"{ms} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def header_html(trace: dict[str, Any]) -> str:
    meta = (
        f"trace {_e(trace['trace_id'])} &middot; turn {_e(trace['turn_index'])} &middot; "
        f"{_e(_seconds(total_latency_ms(trace)))} total"
    )
    return (
        '<div class="va-header"><div class="va-logo">&#129528;</div><div>'
        '<div class="va-title">Voice Aisle</div>'
        '<div class="va-sub">Toys &amp; Games shopping assistant</div></div>'
        f'<div class="va-meta">{meta}</div></div>'
    )


def bubble_html(view: dict[str, Any]) -> str:
    """The user's question as a chat bubble, with ASR details when it was spoken."""
    if view["modality"] == "audio":
        icon, meta = "&#127897;", f"spoken &middot; {_e(view['language'])} &middot; ASR {_e(view['asr_latency_ms'])} ms"
    else:
        icon, meta = "&#128172;", "typed"
    return (
        f'<div class="va-bubble"><span class="va-bubble-icon">{icon}</span>'
        f'<span class="va-bubble-text">{_e(view["text"])}</span>'
        f'<div class="va-bubble-meta">{meta}</div></div>'
    )


def product_card_html(card: dict[str, str]) -> str:
    return (
        '<div class="va-card">'
        f'<span class="va-chip va-src-{_e(card["source"])}">{_e(card["source_label"])}</span>'
        f'<div class="va-card-title">{_e(card["title"])}</div>'
        f'<div class="va-card-price">{_e(card["price"])}</div>'
        f'<div class="va-card-meta">{_e(card["age"])} &middot; {_e(card["brand"])}</div>'
        f'<div class="va-card-cite">{_e(card["citations"])}</div>'
        "</div>"
    )


def source_chips_html(rows: list[dict[str, str]]) -> str:
    """Citations as chips. Live sources link out, but only for http(s) URLs."""
    chips = []
    for row in rows:
        if row["type"] == "private":
            chips.append(f'<span class="va-chip va-src-private" title="Catalog doc_id">{_e(row["ref"])}</span>')
        elif _is_web_url(row["ref"]):
            chips.append(
                f'<a class="va-chip va-src-live" href="{_e(row["ref"])}" target="_blank" '
                f'rel="noopener noreferrer" title="Retrieved {_e(row["retrieved_at"])}">'
                f"{_e(_short_ref(row['ref']))} &#8599;</a>"
            )
        else:
            chips.append(f'<span class="va-chip va-src-live">{_e(row["ref"])}</span>')
    return '<div class="va-chips">' + "".join(chips) + "</div>"


def timeline_html(trace: dict[str, Any]) -> str:
    """The agent steps as a vertical timeline: node, summary, tools, guard, latency."""
    items = []
    for step in sorted(trace["steps"], key=lambda s: s["index"]):
        tags = [f'<span class="va-tag">{_e(call["tool"])}</span>' for call in step["tool_calls"]]
        if step.get("guard"):
            action = step["guard"]["action"]
            tags.append(f'<span class="va-tag va-guard-{_e(action)}">{_e(action)}</span>')
        if step["node"].startswith("guard"):
            kind = "guard"
        elif step["node"] == "refusal":
            kind = "refusal"
        elif step["tool_calls"]:
            kind = "tool"
        else:
            kind = "llm"
        items.append(
            f'<div class="va-step"><span class="va-dot va-dot-{kind}"></span>'
            f'<div class="va-step-head"><span class="va-step-node">{_e(step["node"])}</span>'
            f'<span class="va-step-ms">{_e(_seconds(step["latency_ms"]))}</span></div>'
            f'<div class="va-step-summary">{_e(step["summary"])}</div>'
            + (f'<div class="va-tags">{"".join(tags)}</div>' if tags else "")
            + "</div>"
        )
    return '<div class="va-timeline">' + "".join(items) + "</div>"


def note_html(text: str, kind: str = "muted") -> str:
    """A small inline note; kind is muted, warn, or danger."""
    return f'<div class="va-note va-note-{_e(kind)}">{_e(text)}</div>'


def section_html(title: str) -> str:
    return f'<div class="va-section">{_e(title)}</div>'


PAGE_CSS = """
<style>
.block-container { max-width: 1200px; padding-top: 2.2rem; }
header[data-testid="stHeader"] { background: transparent; }
.va-header { display: flex; align-items: center; gap: .8rem; margin-bottom: .4rem; }
.va-logo { font-size: 2rem; line-height: 1; background: #FDE7DF; border-radius: .9rem; padding: .45rem .55rem; }
.va-title { font-size: 1.55rem; font-weight: 700; letter-spacing: -.01em; line-height: 1.1; }
.va-sub { color: #6B6F80; font-size: .9rem; }
.va-meta { margin-left: auto; color: #8A8FA3; font-size: .8rem; font-variant-numeric: tabular-nums; }
.va-section { font-size: .74rem; font-weight: 700; text-transform: uppercase; letter-spacing: .09em;
              color: #8A8FA3; margin: 1.5rem 0 .55rem; }
.va-bubble { background: #2B2D42; color: #FFFBF5; border-radius: 1.4rem 1.4rem 1.4rem .35rem;
             padding: 1rem 1.25rem; font-size: 1.12rem; line-height: 1.5;
             box-shadow: 0 8px 24px rgba(43,45,66,.16); }
.va-bubble-icon { margin-right: .5rem; }
.va-bubble-meta { font-size: .76rem; opacity: .65; margin-top: .45rem; }
.va-answer { font-size: 1.04rem; line-height: 1.65; }
.va-spoken { background: #FFFFFF; border: 1px solid #EADFD3; border-radius: 1rem; padding: .85rem 1rem;
             font-style: italic; color: #4A4E63; margin-bottom: .5rem; }
.va-card { background: #FFFFFF; border: 1px solid #EADFD3; border-radius: 1rem; padding: .95rem 1rem 1rem;
           min-height: 11.5rem; box-shadow: 0 1px 2px rgba(43,45,66,.04), 0 8px 20px rgba(43,45,66,.06); }
.va-card-title { font-weight: 650; line-height: 1.3; margin: .55rem 0 .35rem; }
.va-card-price { font-size: 1.55rem; font-weight: 700; color: #E4572E; font-variant-numeric: tabular-nums; }
.va-card-meta { color: #4A4E63; font-size: .88rem; margin-top: .15rem; }
.va-card-cite { color: #8A8FA3; font-size: .74rem; margin-top: .55rem; word-break: break-all; }
.va-chips { display: flex; flex-wrap: wrap; gap: .4rem; }
.va-chip { display: inline-block; border-radius: 999px; padding: .18rem .65rem; font-size: .76rem;
           font-weight: 600; text-decoration: none !important; }
.va-src-private { background: #F5EEE6; color: #7A5C3E !important; }
.va-src-live { background: #DDF3EF; color: #0F766E !important; }
.va-src-both { background: #FDE7DF; color: #C2410C !important; }
.va-timeline { border-left: 2px solid #EADFD3; margin: .3rem 0 0 .45rem; padding-left: 1.15rem; }
.va-step { position: relative; margin-bottom: 1rem; }
.va-dot { position: absolute; left: -1.62rem; top: .28rem; width: .8rem; height: .8rem; border-radius: 50%;
          box-shadow: 0 0 0 3px #FFFBF5; }
.va-dot-llm { background: #E4572E; }
.va-dot-tool { background: #0F766E; }
.va-dot-guard { background: #B8B0A6; }
.va-dot-refusal { background: #B91C1C; }
.va-step-head { display: flex; justify-content: space-between; align-items: baseline; }
.va-step-node { font-weight: 700; font-size: .92rem; }
.va-step-ms { color: #8A8FA3; font-size: .78rem; font-variant-numeric: tabular-nums; }
.va-step-summary { color: #4A4E63; font-size: .86rem; line-height: 1.45; margin-top: .1rem; }
.va-tags { display: flex; flex-wrap: wrap; gap: .3rem; margin-top: .35rem; }
.va-tag { background: #F5EEE6; color: #4A4E63; border-radius: .45rem; padding: .05rem .45rem;
          font-size: .72rem; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.va-guard-ALLOW { background: #DDF3EF; color: #0F766E; }
.va-guard-MASK, .va-guard-REVIEW { background: #FEF3C7; color: #92400E; }
.va-guard-BLOCK { background: #FEE2E2; color: #B91C1C; }
.va-note { border-radius: .8rem; padding: .6rem .85rem; font-size: .86rem; margin: .4rem 0; }
.va-note-muted { background: #F5EEE6; color: #6B5B4B; }
.va-note-warn { background: #FEF3C7; color: #92400E; }
.va-note-danger { background: #FEE2E2; color: #B91C1C; font-weight: 600; }
</style>
"""


# ---------------------------------------------------------------------------
# Streamlit page
# ---------------------------------------------------------------------------


def main() -> None:
    import streamlit as st

    st.set_page_config(page_title="Voice Aisle", page_icon="\U0001F9F8", layout="wide",
                       initial_sidebar_state="collapsed")
    st.markdown(PAGE_CSS, unsafe_allow_html=True)

    trace_files = list_trace_files()
    if not trace_files:
        st.error(f"No trace files found in {FIXTURES_DIR}.")
        st.stop()

    head, picker = st.columns([3, 1], vertical_alignment="center")
    with picker:
        selected = st.selectbox("Trace file", trace_files, format_func=lambda p: p.name,
                                label_visibility="collapsed")
    try:
        trace = load_trace(selected)
    except ValueError as exc:
        st.error(str(exc))
        st.stop()
    with head:
        st.html(header_html(trace))

    left, right = st.columns([1.75, 1], gap="large")
    with left:
        _render_conversation(st, trace)
    with right:
        _render_steps(st, trace)
    # Full width, so every comparison column stays visible without scrolling.
    _render_products(st, trace)
    _render_sources(st, trace)


def _render_conversation(st, trace: dict[str, Any]) -> None:
    view = transcript_view(trace)
    st.html(section_html("You said" if view["modality"] == "audio" else "You typed"))
    st.html(bubble_html(view))
    if view["segments"]:
        with st.expander("Transcript segments"):
            st.text("\n".join(view["segments"]))

    answer = trace["answer"]
    st.html(section_html("Answer"))
    if answer["safety"]["blocked"]:
        st.html(note_html("This request was blocked by the safety check.", "danger"))
        for reason in block_reasons(trace):
            st.html(note_html(reason, "danger"))
    for flag in answer["safety"]["flags"]:
        st.html(note_html(f"Safety: {flag}", "warn"))
    st.html(f'<div class="va-answer">{_e(answer["text"])}</div>')
    for error in trace["errors"]:
        st.html(note_html(error, "warn"))
    if answer["missing_info"]:
        st.html(note_html("Not in the data: " + ", ".join(answer["missing_info"])))

    st.html(section_html("Spoken summary"))
    spoken = spoken_view(trace)
    st.html(f'<div class="va-spoken">&ldquo;{_e(spoken["text"])}&rdquo;</div>')
    if spoken["shortened"]:
        st.html(note_html("Shortened for speech. Full spoken summary: " + spoken["summary"], "warn"))
    audio_path, reason = resolve_audio(trace)
    if audio_path:
        st.audio(str(audio_path))
        # The player shows the file's real length; the trace's duration_s could disagree with it.
        st.caption(f"Synthesized in {trace['tts']['latency_ms']} ms")
    else:
        st.html(note_html(reason))


def _render_products(st, trace: dict[str, Any]) -> None:
    cards = product_cards(trace)
    st.html(section_html("Recommended products"))
    if not cards:
        if trace["answer"]["safety"]["blocked"]:
            st.html(note_html("No products: the request was blocked."))
        else:
            st.html(note_html("No products to compare in this turn."))
        return
    per_row = 4
    for start in range(0, len(cards), per_row):
        columns = st.columns(per_row)
        for column, card in zip(columns, cards[start:start + per_row]):
            with column:
                st.html(product_card_html(card))
    st.html(section_html("Comparison"))
    st.dataframe(comparison_rows(trace), hide_index=True, width="stretch")


def _render_sources(st, trace: dict[str, Any]) -> None:
    rows = citation_rows(trace)
    st.html(section_html("Sources"))
    if rows:
        st.html(source_chips_html(rows))
    else:
        st.html(note_html("No citations in this turn."))


def _render_steps(st, trace: dict[str, Any]) -> None:
    st.html(section_html("How I got here"))
    st.html(timeline_html(trace))
    steps = sorted(trace["steps"], key=lambda s: s["index"])
    with st.expander("Inspect a step"):
        step = st.selectbox("Step", steps, format_func=lambda s: f"{s['index']}. {s['node']}",
                            label_visibility="collapsed")
        if step["tool_calls"]:
            st.markdown("**Tool calls**")
            st.dataframe(tool_call_rows(step), hide_index=True, width="stretch")
        if step.get("prompt"):
            st.markdown(f"**Prompt** `{step['prompt']['file']}` v{step['prompt']['version']}")
        if step.get("guard"):
            st.markdown(f"**Guard** {step['guard']['action']}")
            for reason in step["guard"]["reasons"]:
                st.caption(reason)
        if step.get("llm_calls"):
            st.markdown("**Model calls**")
            st.dataframe(step["llm_calls"], hide_index=True, width="stretch")
        st.markdown("**Output**")
        st.json(step["output"], expanded=False)


if __name__ == "__main__":
    main()
