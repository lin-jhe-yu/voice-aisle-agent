"""The voice pipeline: audio in -> transcript -> agent -> spoken answer out (issue B10).

    voice_turn(agent, "question.wav")
        transcribe()      -> trace input.asr          (voice/asr.py)
        agent.ask()       -> the trace of one turn    (agent/conversation.py)
        synthesize()      -> trace tts                (voice/tts.py)

The pipeline only joins the two voice functions of docs/contracts/voice_interface.md to the agent's
entry point. It does not know about the graph, the tools, or the providers, so each of them can
change without touching this file.

`agent` is anything with the `ask(text, *, modality, asr)` method of `Conversation`; one object per
conversation, so a follow-up question keeps its history. The UI and the evaluation build it.

Failures, following the voice contract and agent_state.md rule 9:
- Bad audio (missing, empty, undecodable) or a recording with no words in it raises
  AudioInputError before the agent runs, so no turn is used up. The UI shows the message and asks
  the user to try again.
- A speech failure does not lose the answer: the trace keeps the answer, `tts` is null, and the
  reason goes into the trace `errors`. Shortening the summary to fit `max_seconds` is not a
  failure; it is listed in `errors` and `tts.spoken_text` holds what was actually spoken.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Protocol

from voice_aisle_agent.voice.asr import AudioInputError, transcribe
from voice_aisle_agent.voice.tts import synthesize

logger = logging.getLogger(__name__)

MAX_SPOKEN_SECONDS = 15.0   # the spoken summary is about 15 seconds or less (issue B10, voice contract)
ASR_TRACE_KEYS = ("text", "language", "segments", "latency_ms")             # trace input.asr
TTS_TRACE_KEYS = ("audio_path", "spoken_text", "duration_s", "latency_ms")  # trace tts


class NoSpeechError(AudioInputError):
    """The audio decoded, but speech recognition found no words in it (silence or noise)."""


class Agent(Protocol):
    def ask(self, text: str, *, modality: str = "text", asr: dict | None = None) -> dict: ...


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------


def voice_turn(agent: Agent, audio_path: str, *, language: str | None = "en",
               max_seconds: float = MAX_SPOKEN_SECONDS) -> dict[str, Any]:
    """Run one spoken question through the agent and speak the answer.

    Returns the trace of the turn (docs/contracts/trace.schema.json) with `input.modality` "audio",
    `input.asr` filled from the transcript, and `tts` filled by `speak`.

    Raises AudioInputError (or its subclass NoSpeechError) when there is nothing to ask; the agent
    is not called then.
    """
    asr = transcribe(audio_path, language)
    text = asr["text"].strip()
    if not text:
        raise NoSpeechError("No words were recognized in the recording. Please try again, a little closer to the microphone.")

    start = time.perf_counter()
    trace = agent.ask(text, modality="audio", asr={key: asr[key] for key in ASR_TRACE_KEYS})
    agent_ms = int((time.perf_counter() - start) * 1000)

    trace = speak(trace, max_seconds=max_seconds)
    tts = trace["tts"]
    logger.info(
        "voice_turn trace_id=%s asr_ms=%d agent_ms=%d tts_ms=%s spoken_s=%s errors=%d",
        trace["trace_id"], asr["latency_ms"], agent_ms,
        tts["latency_ms"] if tts else "-", tts["duration_s"] if tts else "-", len(trace["errors"]),
    )
    return trace


def speak(trace: dict[str, Any], *, max_seconds: float = MAX_SPOKEN_SECONDS) -> dict[str, Any]:
    """Synthesize `answer.spoken_summary` of a trace and return a copy with `tts` filled in.

    The audio is `audio_out/<trace_id>.wav`. Works for typed turns too, when the UI wants the
    answer read aloud. Never raises for a speech problem: `tts` becomes null and the reason is
    added to `errors`, so the written answer is still shown.
    """
    errors = list(trace["errors"])
    try:
        result = synthesize(trace["answer"]["spoken_summary"], max_seconds=max_seconds, name=trace["trace_id"])
    except Exception as exc:  # TTSError, ValueError (nothing to say), or a provider crash: the answer must survive
        logger.warning("tts failed for trace_id=%s: %s", trace["trace_id"], exc, exc_info=True)
        return {**trace, "tts": None, "errors": errors + [f"tts: no speech for this turn ({exc})"]}
    errors += [f"tts: {warning}" for warning in result.get("warnings", [])]
    return {**trace, "tts": {key: result[key] for key in TTS_TRACE_KEYS}, "errors": errors}
