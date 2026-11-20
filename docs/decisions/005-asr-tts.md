# 005 - ASR and TTS providers
Issue: [A10]   Owner: Teammate4   Date: 2026-11-19   Status: proposed (team confirmation needed)

## Context

The voice contract (`docs/contracts/voice_interface.md`) defines two functions, `transcribe` and `synthesize`, and leaves the provider to this decision. Requirements:
- runs on a team laptop during the live demo, ideally offline;
- returns timestamps when available (the assignment asks for them);
- tests run without API keys (CLAUDE.md, hard rule 9);
- free, with no upload of the user's voice to a third party;
- the provider can be switched with environment variables only.

## Options considered

**Speech to text**

| Option | For | Against |
|---|---|---|
| faster-whisper (local Whisper, CTranslate2) | Offline, MIT, segment timestamps, fast on CPU with int8, Mac/Windows/Linux | About 145 MB model download for `base.en` |
| openai-whisper | Reference implementation | Needs PyTorch; slower on CPU |
| mlx-whisper | Fast on Apple Silicon | Apple Silicon only |
| Cloud ASR API | No local model | API key, cost, sends the user's voice out |

**Text to speech**

| Option | For | Against |
|---|---|---|
| Piper (`piper-tts`) | Offline, fast on CPU, 63 MB voice, natural enough for a 15-second summary | GPL-3.0-or-later license |
| Kokoro (`kokoro-onnx`) | Better voice quality | Larger model; depends on `phonemizer` (GPL) and espeak-ng; no license in its PyPI metadata |
| pyttsx3 / OS voices | No download | Quality and file output differ per operating system |
| macOS `say` | Built in | macOS only |
| Cloud TTS API | High quality | API key, cost, network needed during the demo |

## Decision

- **ASR:** faster-whisper 1.2.1 with the `base.en` model, CPU, int8 (`ASR_PROVIDER=faster-whisper`, `ASR_MODEL=base.en`).
- **TTS:** Piper 1.8.0 with the voice `en_US-lessac-medium` (`TTS_PROVIDER=piper`, `TTS_VOICE=en_US-lessac-medium`).
- **Tests:** both modules have a `fake` provider (no model, no key); unit tests use it. A real round trip runs on demand with `VOICE_LIVE=1`.
- Models are downloaded once with `scripts/download_voice_models.sh` into folders outside the repo; after that both run offline.

Measurements behind this choice are in `docs/findings/2026-11-19-voice-reuse-audit.md`.

## Consequences

- New runtime dependencies (pinned): `faster-whisper`, `piper-tts`, and four packages they pull in (`ctranslate2`, `onnxruntime`, `av`, `filelock`), pinned to releases at least 14 days old. `av` 18.1.0 is the last version that supports Python 3.11.
- `piper-tts` is GPL-3.0-or-later. That is fine for a private course project; if the repo is ever published or redistributed, check license compatibility or switch the TTS provider (one environment variable).
- Whisper writes numbers as digits ("9-year-old", "$30"), so the router (B3) must read digits and currency, not only words.
- `base.en` is English only. In a manual test it got everyday words right but often misheard product and brand names. For now that is handled after ASR, not inside it: the transcript is shown, and the router and retriever match names approximately. If C2 tags failures at the ASR stage, try brand-name hotwords or `small.en`.
- Piper speaks about 175 words per minute, so the 40-word spoken summary is about 14 seconds and fits the 15-second budget in the contract.
