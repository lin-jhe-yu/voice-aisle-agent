# 007 - Pin av 18.1.1 as an exception to the 14-day rule
Issue: [A10] (#102)   Owner: Ellie   Date: 2026-11-27   Status: proposed (accepted when this pull request merges; Lawrence reviews)

## Context

`av` (PyAV) is pulled in by faster-whisper and decodes every audio file the ASR reads (`voice/asr.py`, `load_audio()` calls `faster_whisper.audio.decode_audio`). Decision 005 pinned `av==18.1.0`, the last line that supports Python 3.11 (av 19 needs Python 3.12).

PyPI has yanked 18.1.0. The reason it gives is "Memory corruption (double free) when decoding audio with custom channel layouts. Upgrade to 18.1.1". The fix, 18.1.1, was uploaded on 2026-11-21 and also supports Python 3.11 (`requires_python >=3.11`). CONTRIBUTING section 12 says not to adopt a release in its first 14 days. 18.1.1 reaches 14 days on 2026-12-05, after the presentation on 2026-12-02, so waiting is not an option.

The demo does not only decode microphone audio and Piper output. The Streamlit chat bar also accepts an uploaded wav, mp3, or m4a clip (`ui/app.py`, `ui/live.py`), and that file goes through the same PyAV decoder.

## Options considered

| Option | For | Against |
|---|---|---|
| **Pin 18.1.1 as a documented exception** | Fixes the yanked bug and several other crashes from freed memory; a patch release with no new features; same Python support | Breaks the 14-day rule (6 days old on 2026-11-27) |
| Keep 18.1.0 and limit the demo to microphone and Piper audio | Follows the 14-day rule | Keeps a version with a known memory bug; the claim is false while the UI accepts uploads, so it would mean removing the upload feature or relying on convention; a yanked pin is harder to defend in review |

## Decision

Pin `av==18.1.1` in `pyproject.toml` as an exception to the 14-day rule. The exception applies only to this package and this version.

Checks made on 2026-11-27:

- PyPI: 18.1.0 yanked with the reason above; 18.1.1 not yanked, uploaded 2026-11-21, `requires_python >=3.11`.
- OSV (`api.osv.dev`, ecosystem PyPI): no advisories for `av` 18.1.0 or 18.1.1.
- Release notes (https://github.com/PyAV-Org/PyAV/releases/tag/v18.1.1): fixes only. Besides the custom channel layout double free (#2444), they fix several reads of freed or out-of-range memory and crashes in filter graphs.
- `pip check` in `.venv`: no broken requirements.
- Tests: `python -m pytest` passes in `.venv` (1729 passed, 60 skipped).
- Real decode with 18.1.1 through `load_audio()`: mono WAV, stereo WAV, stereo AAC (M4A), and a WAV with the custom layout `FR+FL` all decode to float32 mono at 16 kHz.
- Full voice turns in `make demo` (Apple M5, fixture backend, no LLM): a microphone question and a follow-up were transcribed (ASR 461 ms on the follow-up) and the spoken summary played (Piper, 300 ms for 9 s of audio); an uploaded M4A clip was transcribed and answered.

## Consequences

- When 18.1.1 is 14 days old (2026-12-05), the exception no longer matters; no further action is needed.
- The voice turns above ran on an Apple M5. If the demo laptop is a different machine, repeat one microphone question and one M4A upload on it before the demo.
- If 18.1.1 shows a regression before the demo, fall back to 18.1.0 and remove the upload option from the chat bar (the second option above), and record that here.
- Decision 005 now points to this note for the `av` version.
