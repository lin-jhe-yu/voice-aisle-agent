# Voice functions: reuse audit and first measurements
Issue: [A10]   Owner: Teammate4   Date: 2026-11-19   Status: draft

## Question

1. What can we reuse from the earlier course assignment "Build an Offline Speech-to-Speech LLM System"?
2. Do the chosen providers (decision 005-asr-tts) meet the voice contract on real audio: one file transcribed and one text synthesized?

## Method

- **Reuse:** looked for the earlier assignment's speech code and confirmed with the owner whether it exists.
- **ASR:** a 5.5-second question recorded with the macOS voice "Samantha" (`say`), so the speaker is independent of our TTS. It was converted to 16 kHz WAV and to M4A (AAC) with `afconvert`. Each file went through `transcribe()` with faster-whisper `base.en`, CPU, int8.
- **TTS:** the spoken summary from `fixtures/agent_trace.json` (39 words) went through `synthesize()` with Piper `en_US-lessac-medium`.
- **Round trip:** the TTS output was transcribed again (`VOICE_LIVE=1 python -m pytest tests/unit/test_voice.py -k live` repeats this check).
- **Machine:** Apple M5, macOS 26.3.1, Python 3.11.14, CPU only, models already downloaded.

## Result

**Reuse.** There is nothing to reuse. The owner reports that no earlier speech-to-speech assignment exists to draw on, although `docs/PLAN.md` assumed one. Both functions were written new against the voice contract.

**ASR** (input: "I need a science kit for my nine year old, under thirty dollars, and is it in stock right now?")

| File | Transcript | Latency |
|---|---|---|
| WAV, 16 kHz | I need a science kit for my 9-year-old, under $30, and is it in stock right now? | 803 ms (first call), 402 to 469 ms after |
| M4A (AAC) | Same, word for word | 442 ms |

Every word was recognized. Numbers come back as digits ("9-year-old", "$30"). Loading the model from the local cache took 281 to 489 ms, once per process. That time is logged and not counted in `latency_ms`.

**TTS**

| Input | Audio | Latency |
|---|---|---|
| Fixture spoken summary, 39 words | 13.4 to 13.5 s WAV, 22.05 kHz mono | 235 to 412 ms; loading the voice took 622 ms once |

**Round trip.** Transcribing the TTS output gave the summary back word for word, apart from digits ("3 science kits", "$30", "$24").

**Manual test with a real voice.** The owner recorded questions through a browser microphone (scratch test page, not in the repo). Everyday words were recognized well. Product and brand names were often wrong, because a general speech model has never seen our catalog.

**Not tested yet:**
- MP3 input. No MP3 encoder was available on the test machine; MP3 is decoded the same way as M4A, through the FFmpeg libraries bundled with PyAV.
- Real microphone speech with background noise. That comes in B10.

## Decision or next step

- Keep faster-whisper `base.en` and Piper `en_US-lessac-medium` as the defaults (decision 005). Both meet the contract fields, handle WAV and M4A, and are well under one second per call.
- The 40-word cap on the spoken summary holds: about 14 s at Piper's roughly 175 words per minute.
- The router (B3) should expect digits and "$" amounts in transcripts.
- **Product names: no ASR changes for now.** Instead:
  - the UI shows the transcript, so the user can see a misheard name and correct it;
  - the router (B3) and retriever (B5) treat a brand or product name heard by ASR as a soft hint, matched approximately, not as an exact filter (an exact filter on a misheard brand would return nothing);
  - retrieval by meaning absorbs small spelling errors.
- If ProofAgent round 1 (C2) tags failures at the ASR stage, try the two fallbacks that were not adopted: bias recognition with the catalog's brand names (faster-whisper `hotwords` or `initial_prompt`), or the larger `small.en` model.
- B10: record real questions through the UI microphone and re-measure; switch to `small.en` if recognition errors appear.
