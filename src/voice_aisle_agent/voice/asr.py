"""Speech to text (issue A10).

Implements `transcribe` from docs/contracts/voice_interface.md. The rest of the system calls only
this function, so the provider can change without touching anything else (decision 005-asr-tts).

Settings (environment variables):
    ASR_PROVIDER      "faster-whisper" (default) or "fake"
    ASR_MODEL         Whisper model for faster-whisper (default "base.en"); downloaded from
                      Hugging Face into the local cache on first use
    ASR_DEVICE        "cpu" (default), "cuda", or "auto"
    ASR_COMPUTE_TYPE  "int8" (default); see the faster-whisper docs for other values
An empty variable means the default.

The "fake" provider loads no model and returns a fixed transcript. It exists for tests and for UI
work on machines without the model; its output is never real speech recognition.
"""
from __future__ import annotations

import logging
import os
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16_000  # Whisper expects 16 kHz mono; decoding converts to it
PROVIDERS = ("faster-whisper", "fake")
DEFAULT_MODEL = "base.en"
FAKE_TRANSCRIPT = "this is a fake transcript"


class AudioInputError(ValueError):
    """The audio file is missing, empty, or cannot be decoded."""


# ---------------------------------------------------------------------------
# Public function (the contract)
# ---------------------------------------------------------------------------


def transcribe(audio_path: str, language: str | None = "en") -> dict[str, Any]:
    """Transcribe one audio file.

    Returns `text`, `language`, `segments` (`start`, `end`, `text`, in seconds), and `latency_ms`.
    Accepts any format the bundled FFmpeg decoder reads (wav, mp3, m4a, and more); conversion to
    16 kHz mono happens here. `language=None` lets the model detect it.

    `latency_ms` covers decoding and recognition. Loading the model happens once per process and is
    logged separately, so the first call is not slower in the trace.

    Raises AudioInputError for a missing, empty, or undecodable file. The file is checked and decoded
    before the model is loaded, so bad input never loads or downloads a model.
    """
    provider = _provider()

    start = time.perf_counter()
    audio = load_audio(audio_path)
    decode_s = time.perf_counter() - start

    engine = _engine(provider, os.environ.get("ASR_MODEL") or DEFAULT_MODEL)  # not timed; logged

    start = time.perf_counter()
    text, detected_language, segments = engine.transcribe(audio, language)
    latency_ms = int((decode_s + time.perf_counter() - start) * 1000)

    logger.info(
        "asr provider=%s audio_s=%.2f segments=%d latency_ms=%d",
        provider, len(audio) / SAMPLE_RATE, len(segments), latency_ms,
    )
    return {
        "text": text,
        "language": detected_language,
        "segments": segments,
        "latency_ms": latency_ms,
    }


# ---------------------------------------------------------------------------
# Audio loading
# ---------------------------------------------------------------------------


def load_audio(audio_path: str | Path):
    """Decode a file to a float32 mono array at 16 kHz, with clear errors for bad input."""
    path = Path(audio_path)
    if not path.is_file():
        raise AudioInputError(f"Audio file not found: {path}")
    if path.stat().st_size == 0:
        raise AudioInputError(f"Audio file is empty: {path}")

    from faster_whisper.audio import decode_audio  # imported here: decoding needs PyAV (FFmpeg)

    try:
        audio = decode_audio(str(path), sampling_rate=SAMPLE_RATE)
    except Exception as exc:  # PyAV raises several error types for unreadable input
        raise AudioInputError(f"Cannot decode audio file {path.name}: {exc}") from exc
    if audio.size == 0:
        raise AudioInputError(f"Audio file has no sound frames: {path}")
    return audio


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


def _provider() -> str:
    provider = os.environ.get("ASR_PROVIDER", "").strip().lower() or "faster-whisper"
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown ASR_PROVIDER {provider!r}; use one of: {', '.join(PROVIDERS)}")
    return provider


@lru_cache(maxsize=2)
def _engine(provider: str, model: str):
    if provider == "fake":
        return _FakeEngine()
    return _FasterWhisperEngine(model)


class _FasterWhisperEngine:
    def __init__(self, model: str):
        from faster_whisper import WhisperModel

        device = os.environ.get("ASR_DEVICE") or "cpu"
        compute_type = os.environ.get("ASR_COMPUTE_TYPE") or "int8"
        start = time.perf_counter()
        try:
            # Use the cached copy without contacting Hugging Face, so the demo works offline.
            self._model = WhisperModel(model, device=device, compute_type=compute_type, local_files_only=True)
        except Exception:
            logger.info("asr model=%s not in the local cache; downloading it", model)
            self._model = WhisperModel(model, device=device, compute_type=compute_type)
        logger.info(
            "asr model=%s device=%s compute_type=%s loaded_in_ms=%d",
            model, device, compute_type, int((time.perf_counter() - start) * 1000),
        )

    def transcribe(self, audio, language: str | None):
        # vad_filter: without it, Whisper hears "You" in silence, noise, or hum (B10 review), so an empty
        # recording would reach the agent as a question. With it, such a clip has no segments and an empty text.
        segments_iter, info = self._model.transcribe(audio, language=language, beam_size=5, vad_filter=True)
        segments = [
            {"start": round(seg.start, 2), "end": round(seg.end, 2), "text": seg.text.strip()}
            for seg in segments_iter  # the generator runs the recognition
        ]
        text = " ".join(seg["text"] for seg in segments if seg["text"]).strip()
        return text, info.language, segments


class _FakeEngine:
    """Returns a fixed transcript covering the whole clip. Test double; not speech recognition."""

    def transcribe(self, audio, language: str | None):
        duration = round(len(audio) / SAMPLE_RATE, 2)
        return FAKE_TRANSCRIPT, language or "en", [{"start": 0.0, "end": duration, "text": FAKE_TRANSCRIPT}]
