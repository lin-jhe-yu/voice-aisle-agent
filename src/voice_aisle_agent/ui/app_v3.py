"""The second page of the Voice Aisle UI (look "v3"), started with UI_VERSION=v3 through scripts/run_ui.sh.

The current page is ui/app.py and stays the default; this file changes nothing in it. `main()` replaces some of the page's render
functions for the length of one run (and puts them back), then calls the page's own `main()`:

- `_render_products`: one comparison table instead of the cards and the data frame.
- `_render_conversation`: a copy of the page's function with only the spoken block changed (one bar and a small chip).
- `_render_steps`: a copy of the page's function with the timeline inside an expander that is collapsed by default.
- `PAGE_CSS`: the page's CSS plus `V3_CSS` (nothing in `PAGE_CSS` is edited; every old class name stays).

Like app.py, the top-level imports are standard library only: Streamlit and the agent code are imported inside functions, so the
helpers can be tested without Streamlit. Every trace value that goes into HTML goes through `app._e` first.
"""
from __future__ import annotations

# Share of the table width per column. The columns that are shown are scaled to 100 %, so a hidden column gives its width back.
COLUMN_WIDTHS = {
    "Product": 28, "Price": 8, "Recommended age": 11, "Listed age": 11, "Pieces": 8, "Price per piece": 11,
    "Brand": 12, "Source": 13, "Citations": 12,
}
# The visible Source label is short and on one line; the full label (app.SOURCE_LABELS) is in the title attribute.
SOURCE_SHORT = {"private": "Catalog", "both": "Catalog + web", "live": "Web"}
SOURCE_STYLE = "display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"
TITLE_LINES = 2
CLAMP_STYLE = (f"display:-webkit-box;-webkit-line-clamp:{TITLE_LINES};-webkit-box-orient:vertical;overflow:hidden;"
               "word-break:break-word")
CITATION_CHARS = 8
CITE_STYLE = "display:block;width:fit-content;max-width:100%;box-sizing:border-box;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"


def _citation_html(app, ref: str) -> str:
    """A catalog id as its first 8 characters, a web link as its host; the full value is in the title attribute."""
    shown = app._short_ref(ref) if app._is_web_url(ref) else ref[:CITATION_CHARS]
    return f'<span class="v3-cite" style="{CITE_STYLE}" title="{app._e(ref)}">{app._e(shown)}</span>'


def comparison_table_html(trace: dict) -> str:
    """The one comparison table of the page: fixed layout, no sideways scroll, titles on at most two lines.

    The cells come from `app.comparison_rows`. A column whose value is "unknown" in every row is left out; one known value keeps it.
    The first row is the top pick (the answerer sorts the rows by score and its spoken summary names row 0).
    """
    from voice_aisle_agent.ui import app

    rows = app.comparison_rows(trace)
    items = trace["answer"]["comparison_table"]
    columns = [name for name in (rows[0] if rows else {}) if any(row[name] != app.UNKNOWN for row in rows)]
    weights = {name: COLUMN_WIDTHS.get(name, 10) for name in columns}
    total = sum(weights.values()) or 1
    colgroup = "".join(f'<col style="width:{weights[name] * 100 / total:.2f}%">' for name in columns)
    head = "".join(f"<th>{app._e(name)}</th>" for name in columns)
    body = []
    for number, (row, item) in enumerate(zip(rows, items)):
        cells = []
        for name in columns:
            if name == "Product":
                top = '<span class="v3-top">Top pick</span>' if number == 0 else ""
                cells.append(f'<td>{top}<span class="v3-title" style="{CLAMP_STYLE}" title="{app._e(row[name])}">{app._e(row[name])}</span></td>')
            elif name == "Citations":
                cells.append("<td>" + "".join(_citation_html(app, ref) for ref in item["citation_ids"]) + "</td>")
            elif name == "Source":
                short = SOURCE_SHORT.get(item["source"], row[name])
                cells.append(f'<td><span class="v3-source" style="{SOURCE_STYLE}" title="{app._e(row[name])}">{app._e(short)}</span></td>')
            else:
                cells.append(f"<td>{app._e(row[name])}</td>")
        opening = '<tr class="v3-top-row">' if number == 0 else "<tr>"
        body.append(opening + "".join(cells) + "</tr>")
    return ('<table class="v3-table" style="table-layout:fixed;width:100%;border-collapse:collapse">'
            f"<colgroup>{colgroup}</colgroup><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>")


def render_products(st, trace: dict) -> None:
    """The products block: the same section, empty and blocked notes as the current page, then the one table."""
    from voice_aisle_agent.ui import app

    rows = app.comparison_rows(trace)
    st.html(app.section_html("Recommended products"))
    if not rows:
        if trace["answer"]["safety"]["blocked"]:
            st.html(app.note_html("No products: the request was blocked."))
        else:
            st.html(app.note_html("No products to compare in this turn."))
        return
    st.html(comparison_table_html(trace))


SHORTENED_CHIP = "Shortened to fit 15 s"
SHORTENED_ERROR = "tts: Spoken summary shortened to fit 15 s"      # the speech layer's entry in trace["errors"]; the chip says the same


def render_conversation(st, trace: dict, *, autoplay: bool = False) -> None:
    """A copy of app._render_conversation. The spoken block differs: one bar with the spoken sentence and, only when the speech layer
    shortened it, a small chip; the italic box and the yellow note are gone. The errors loop skips the speech layer's own "shortened"
    message when the chip shows it (every other entry is shown as before). The audio element, its caption and the muted note for a
    missing file are as on the current page."""
    from voice_aisle_agent.ui import app

    view = app.transcript_view(trace)
    st.html(app.section_html("You said" if view["modality"] == "audio" else "You typed"))
    st.html(app.bubble_html(view))
    if view["segments"]:
        with st.expander("Transcript segments"):
            st.text("\n".join(view["segments"]))

    answer = trace["answer"]
    st.html(app.section_html("Answer"))
    if answer["safety"]["blocked"]:
        st.html(app.note_html("This request was blocked by the safety check.", "danger"))
        for reason in app.block_reasons(trace):
            st.html(app.note_html(reason, "danger"))
    for flag in answer["safety"]["flags"]:
        st.html(app.note_html(f"Safety: {flag}", "warn"))
    st.html(f'<div class="va-answer">{app._e(answer["text"])}</div>')
    spoken = app.spoken_view(trace)
    for error in trace["errors"]:
        if spoken["shortened"] and error == SHORTENED_ERROR:       # the chip below says it; every other entry is shown as before
            continue
        st.html(app.note_html(error, "warn"))
    if answer["missing_info"]:
        st.html(app.note_html("Not in the data: " + ", ".join(answer["missing_info"])))

    st.html(app.section_html("Spoken summary"))
    chip = f'<span class="v3-chip">{SHORTENED_CHIP}</span>' if spoken["shortened"] else ""
    st.html(f'<div class="v3-spoken-bar">{chip}<span class="v3-spoken-text">&ldquo;{app._e(spoken["text"])}&rdquo;</span></div>')
    audio_path, reason = app.resolve_audio(trace)
    if audio_path:
        st.audio(str(audio_path), autoplay=autoplay)
        # The player shows the file's real length; the trace's duration_s could disagree with it.
        st.caption(f"Synthesized in {trace['tts']['latency_ms']} ms")
    else:
        st.html(app.note_html(reason))


def render_steps(st, trace: dict) -> None:
    """A copy of app._render_steps. The timeline is inside an expander titled "How I got here" that is collapsed by default (the
    section title is gone: the expander title replaces it). The "Inspect a step" expander is as on the current page."""
    from voice_aisle_agent.ui import app

    with st.expander("How I got here", expanded=False):
        st.html(app.timeline_html(trace))
    steps = sorted(trace["steps"], key=lambda s: s["index"])
    with st.expander("Inspect a step"):
        step = st.selectbox("Step", steps, format_func=lambda s: f"{s['index']}. {s['node']}",
                            label_visibility="collapsed")
        if step["tool_calls"]:
            st.markdown("**Tool calls**")
            st.dataframe(app.tool_call_rows(step), hide_index=True, width="stretch")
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


# Added after the page's own CSS. Every font-size of PAGE_CSS below .8125rem (13 px at a 16 px root) is raised to it; the list comes
# from the data (a test reads PAGE_CSS and checks each class is overridden). The answer text and the table text are at least 1rem, and
# the content is 1400px wide instead of 1200px. The old class names stay (tests pin them).
V3_CSS = """
<style>
.block-container { max-width: 1400px; padding-top: 2.2rem; }
[data-testid="stBottomBlockContainer"] { max-width: 1400px; margin: 0 auto; }

.va-meta, .va-section, .va-bubble-meta, .va-card-cite, .va-chip, .va-step-ms, .va-tag, .va-badge, .va-past-meta { font-size: .8125rem; }
.va-answer { font-size: 1.04rem; }

.v3-table { font-size: 1rem; line-height: 1.4; }
.v3-table th { font-size: .8125rem; text-align: left; font-weight: 700; text-transform: uppercase; letter-spacing: .06em;
               color: #8A8FA3; padding: .4rem .6rem; border-bottom: 2px solid #EADFD3; }
.v3-table td { font-size: 1rem; padding: .65rem .6rem; border-bottom: 1px solid #EADFD3; vertical-align: top; word-break: break-word; }
.v3-top-row { background: #FFF6F2; }
.v3-top { display: inline-block; font-size: .8125rem; font-weight: 700; background: #FDE7DF; color: #C2410C; border-radius: 999px;
          padding: .1rem .6rem; margin-bottom: .25rem; }
.v3-title { font-weight: 650; }
.v3-cite { display: inline-block; font-size: .8125rem; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: #4A4E63;
           background: #F5EEE6; border-radius: .45rem; padding: .05rem .4rem; margin: .1rem .2rem .1rem 0; }

.v3-spoken-bar { display: flex; align-items: center; gap: .75rem; background: #FFFFFF; border: 1px solid #EADFD3; border-radius: 1rem;
                 padding: .75rem 1rem; color: #4A4E63; font-size: 1rem; margin-bottom: .5rem; }
.v3-chip { font-size: .8125rem; font-weight: 600; background: #FEF3C7; color: #92400E; border-radius: 999px; padding: .1rem .65rem;
           white-space: nowrap; }
</style>
"""


PATCHED = {"_render_products": render_products, "_render_conversation": render_conversation, "_render_steps": render_steps}


def main() -> None:
    from voice_aisle_agent.ui import app

    patches = {**PATCHED, "PAGE_CSS": app.PAGE_CSS + V3_CSS}
    saved = {name: getattr(app, name) for name in patches}
    for name, value in patches.items():
        setattr(app, name, value)
    try:
        app.main()
    finally:
        for name, value in saved.items():
            setattr(app, name, value)


if __name__ == "__main__":
    main()
