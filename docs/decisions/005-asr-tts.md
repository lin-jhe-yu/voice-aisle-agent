# 005 - Speech recognition and speech synthesis
Issue: [A14]   Owner: Lawrence   Date: 2026-11-20   Status: proposed (accepted when this pull request merges; Ellie, who builds A10, confirms)

## Context

The assistant is voice in, voice out. Pull request #53 (issue A10) already implements ASR with faster-whisper and TTS with Piper, both on the laptop. The meeting default had been a hosted API; this decision records why the local choice is accepted and under what conditions.

## Options considered

| Option | For | Against |
|---|---|---|
| **Local: faster-whisper and Piper** | no per-call cost, no key, audio stays on the machine, works offline | speed depends on the demo laptop; Piper's license needs care |
| Hosted speech APIs | fast, no local models | cost, keys, rate limits, audio leaves the machine |

## Decision

Accept the local choice, with three conditions.

1. **Write the license down.** The maintained Piper (OHF-Voice/piper1-gpl) is GPL-3.0, the original MIT repository was archived in October 2025, the engine embeds espeak-ng (also GPL), and each voice has its own license in its MODEL_CARD. We run it on our own machines and do not distribute it, which is fine for the course; Ellie adds the voice's name and the license text from its MODEL_CARD to this file.
2. **Measure.** On the demo laptop, record ASR time for a 5-second question and TTS time for a 15-second summary in an A10 finding; targets are set from those numbers.
3. **Keep it swappable.** Keep `transcribe()` and `synthesize()` exactly as in `docs/contracts/voice_interface.md`, so a hosted API can replace the local one. Decide on 2026-11-28, the day voice runs end to end, whether the demo machine is fast enough; if not, switch.

## Evidence

Third-party pages read on 2026-11-20:

- https://github.com/OHF-Voice/piper1-gpl (the maintained repository; it asks for more maintainers)
- https://www.promptquorum.com/power-local-llm/piper-tts-review and https://www.qwe.edu.pl/ai-tools/install-piper-tts-open-source/ (the license change and the archived repository)
- https://www.cekura.ai/discover/piper-tts (the espeak-ng license and the separate voice licenses; the project describes itself as intended for personal use and text-to-speech research)
- https://localaimaster.com/blog/piper-tts-setup-guide (version 1.8.0 published on 2026-09-04)

## Not verified

- The content of pull request #53: which voice and which model sizes it uses, and how fast they run.
- faster-whisper's license and maintenance status (not researched).
- The chosen voice's license.

## Consequences

If the local models are too slow on demo day, the hosted fallback must already work; that is why the two function signatures stay fixed.
