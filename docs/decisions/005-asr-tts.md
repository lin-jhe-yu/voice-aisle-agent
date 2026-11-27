# 005 - Speech recognition and speech synthesis
Issue: [A14], [A10]   Owner: Lawrence (A14), Ellie (A10)   Date: 2026-11-20   Status: proposed (accepted when this pull request merges; Ellie, who builds A10, confirms)

## Context

The assistant is voice in, voice out. Pull request #53 (issue A10) implements ASR with faster-whisper and TTS with Piper, both on the laptop. The meeting default had been a hosted API; this decision records why the local choice is accepted and under what conditions.

Requirements from the voice contract (`docs/contracts/voice_interface.md`) and CLAUDE.md:
- runs on a team laptop during the live demo, ideally offline;
- returns timestamps when available (the assignment asks for them);
- tests run without API keys (hard rule 9);
- free, with no upload of the user's voice to a third party;
- the provider can be switched with environment variables only.

## Options considered

| Option | For | Against |
|---|---|---|
| **Local: faster-whisper and Piper** | no per-call cost, no key, audio stays on the machine, works offline | speed depends on the demo laptop; Piper's license needs care |
| Hosted speech APIs | fast, no local models | cost, keys, rate limits, audio leaves the machine |

Local alternatives that A10 looked at:

| Option | For | Against |
|---|---|---|
| openai-whisper | Reference implementation | Needs PyTorch; slower on CPU |
| mlx-whisper | Fast on Apple Silicon | Apple Silicon only |
| Kokoro (`kokoro-onnx`) | Better voice quality | Larger model; depends on `phonemizer` (GPL) and espeak-ng; no license in its PyPI metadata |
| pyttsx3 / OS voices | No download | Quality and file output differ per operating system |
| macOS `say` | Built in | macOS only |

## Decision

Accept the local choice, with three conditions.

- **ASR:** faster-whisper 1.2.1 with the `base.en` model, CPU, int8 (`ASR_PROVIDER=faster-whisper`, `ASR_MODEL=base.en`).
- **TTS:** Piper 1.8.0 with the voice `en_US-lessac-medium` (`TTS_PROVIDER=piper`, `TTS_VOICE=en_US-lessac-medium`).
- **Tests:** both modules have a `fake` provider (no model, no key); unit tests use it. A real round trip runs on demand with `VOICE_LIVE=1`.
- Models are downloaded once with `scripts/download_voice_models.sh` into folders outside the repo; after that both run offline.

1. **Write the license down.** The maintained Piper (OHF-Voice/piper1-gpl) is GPL-3.0, the original MIT repository was archived in October 2025, the engine embeds espeak-ng (also GPL), and each voice has its own license in its MODEL_CARD. We run it on our own machines and do not distribute it, which is fine for the course. The voice (see "Voice license" below) is limited to research use.
2. **Measure.** On the demo laptop, record ASR time for a 5-second question and TTS time for a 15-second summary in an A10 finding; targets are set from those numbers. First numbers are in `docs/findings/2026-11-19-voice-reuse-audit.md`.
3. **Keep it swappable.** Keep `transcribe()` and `synthesize()` exactly as in `docs/contracts/voice_interface.md`, so a hosted API can replace the local one. Decide on 2026-11-28, the day voice runs end to end, whether the demo machine is fast enough; if not, switch.

## Voice license

Voice `en_US-lessac-medium` (Piper, one speaker, 22,050 Hz, medium quality). Its MODEL_CARD (https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/lessac/medium/MODEL_CARD, read 2026-11-20) gives no separate license for the voice. It points to the license of its training data, the Lessac Blizzard 2013 data: https://www.cstr.ed.ac.uk/projects/blizzard/2013/lessac_blizzard2013/license.html

That license is a research licence. Its definition of "Research Purposes", quoted:

> "Research Purposes" means only those purposes associated with research and exploration (including for the purpose of the 2013 Blizzard Challenge) using, incorporating or based upon the Materials (in whole or in part) or any copies of the Materials, and for the avoidance of doubt excludes loading, executing, storing, transmitting, displaying, copying, reverse engineering, developing, adapting, amending or otherwise using the Materials for any commercial purpose, including the development, marketing, commercialisation, sale or licencing of voice synthesis or speech recognition products or services

For us: use in a university course project is a non-commercial research use. Do not use this voice in anything commercial; if the project is ever published or reused commercially, switch the voice (`TTS_VOICE`) to one whose MODEL_CARD allows it.

## Measurements (A10)

Apple M5, macOS 26.3.1, Python 3.11.14, CPU only, models already cached. Details in `docs/findings/2026-11-19-voice-reuse-audit.md`.

| Step | Input | Result |
|---|---|---|
| ASR | 5.5 s spoken question (WAV, M4A) | word for word; 0.4 to 0.8 s |
| TTS | 39-word spoken summary from the fixture | 13.5 s of audio; 0.2 to 0.4 s |

The M5 may not be the demo laptop; repeat on the demo laptop before 2026-11-28 (condition 2).

## Evidence

Third-party pages read on 2026-11-20:

- https://github.com/OHF-Voice/piper1-gpl (the maintained repository; it asks for more maintainers)
- https://www.promptquorum.com/power-local-llm/piper-tts-review and https://www.qwe.edu.pl/ai-tools/install-piper-tts-open-source/ (the license change and the archived repository)
- https://www.cekura.ai/discover/piper-tts (the espeak-ng license and the separate voice licenses; the project describes itself as intended for personal use and text-to-speech research)
- https://localaimaster.com/blog/piper-tts-setup-guide (version 1.8.0 published on 2026-09-04)
- The voice MODEL_CARD and the Lessac data license linked above

## Not verified

- faster-whisper's license and maintenance status (not researched; its PyPI metadata says MIT).
- The speed of the models on the demo laptop.

## Consequences

- If the local models are too slow on demo day, the hosted fallback must already work; that is why the two function signatures stay fixed.
- New runtime dependencies (pinned): `faster-whisper`, `piper-tts`, and four packages they pull in (`ctranslate2`, `onnxruntime`, `av`, `filelock`), pinned to releases at least 14 days old. `av` 18.1 is the last line that supports Python 3.11. 18.1.0 was later yanked, so `av` is pinned to 18.1.1 as an exception to the 14-day rule (decision 007, issue #102).
- `piper-tts` is GPL-3.0-or-later and the voice is research-only. Fine for a private course project; check both before any redistribution.
- Whisper writes numbers as digits ("9-year-old", "$30"), so the router (B3) must read digits and currency, not only words.
- `base.en` is English only. In a manual test it got everyday words right but often misheard product and brand names. For now that is handled after ASR, not inside it: the transcript is shown, and the router and retriever match names approximately. If C2 tags failures at the ASR stage, try brand-name hotwords or `small.en`.
- Piper speaks about 175 words per minute, so the 40-word spoken summary is about 14 seconds and fits the 15-second budget in the contract.
