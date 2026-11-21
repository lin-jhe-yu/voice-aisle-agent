# Voice interface
Issue: [A3]   Owner: Teammate3   Date: 2026-11-17   Status: draft

Two functions in `src/voice_aisle_agent/voice/`. The rest of the system calls only these, so the ASR and TTS provider (decision `005-asr-tts`) can change without touching anything else.

## `transcribe`

```
transcribe(audio_path: str, language: str | None = "en") -> dict
```

Returns:

| Field | Type | Meaning |
|---|---|---|
| `text` | string | The transcript |
| `language` | string | Language used or detected |
| `segments` | list of `{start: number, end: number, text: string}` | Timestamps in seconds, when the provider supports them (the assignment asks for them "when available"); an empty list otherwise |
| `latency_ms` | integer | Time spent |

Rules: accept common formats (wav, mp3, m4a); converting to 16 kHz mono is an internal detail. Raise a clear error for an unreadable or empty file. A typed question skips this function entirely.

## `synthesize`

```
synthesize(text: str, max_seconds: float = 15.0, name: str | None = None) -> dict
```

Returns:

| Field | Type | Meaning |
|---|---|---|
| `audio_path` | string | Where the audio was written: relative to the repo root, always under `audio_out/` (git-ignored), named `<name>.wav`. The agent passes the trace id as `name`, so the file is `audio_out/<trace_id>.wav`. The trace stores this same value as `tts.audio_path` |
| `spoken_text` | string | The text that was actually spoken. It equals the input unless the text had to be shortened to fit `max_seconds`; the trace stores it as `tts.spoken_text` |
| `duration_s` | number | Length of the audio |
| `latency_ms` | integer | Time spent |

Rules: the input is the `spoken_summary` (at most 40 words, which is about 15 seconds at 150 to 160 words per minute; to be confirmed against real timings). Strip markdown symbols and list numbers and split long text into sentence-sized chunks before synthesis. If the audio would be longer than `max_seconds`, shorten the text, return the shortened text in `spoken_text`, and say so in the trace `errors` list instead of failing. When a turn produces no speech, the trace has `tts = null` (see `agent_state.md`).

## Decided for v0

- Accepted audio input formats: wav, mp3, and m4a (the UI upload accepts the same three).
- Generated audio is written to `audio_out/<trace_id>.wav`; `audio_out/` is git-ignored.

## Still open

- The latency target for each function: set it after issue A10 has measured the chosen provider.
