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
synthesize(text: str, max_seconds: float = 15.0) -> dict
```

Returns:

| Field | Type | Meaning |
|---|---|---|
| `audio_path` | string | Path to the generated audio file |
| `duration_s` | number | Length of the audio |
| `latency_ms` | integer | Time spent |

Rules: the input is the `spoken_summary` (at most 40 words, which is about 15 seconds at 150 to 160 words per minute; to be confirmed against real timings). Strip markdown symbols and list numbers and split long text into sentence-sized chunks before synthesis. If the audio would be longer than `max_seconds`, shorten the text and say so in the trace `errors` list instead of failing.

## Open questions for review

- Which audio formats must the UI upload accept?
- Do we store the generated audio, or play it from memory?
- What is the latency target for each function once the provider is chosen?
