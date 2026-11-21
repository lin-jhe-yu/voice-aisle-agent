"""Text to speech (issue A10).

Implements `synthesize` from docs/contracts/voice_interface.md. The rest of the system calls only
this function, so the provider can change without touching anything else (decision 005-asr-tts).

Settings (environment variables):
    TTS_PROVIDER     "piper" (default) or "fake"
    TTS_VOICE        Piper voice name (default "en_US-lessac-medium")
    VOICE_MODEL_DIR  folder with the Piper voice files (default ~/.cache/voice-aisle-agent/piper);
                     scripts/download_voice_models.sh downloads them
An empty variable means the default.

Audio is always written to `audio_out/<name>.wav` under the repo root (git-ignored), as the
contract says.

The "fake" provider writes silence whose length follows the word count (0.4 s per word). It exists
for tests and for UI work without the voice files.

Beyond the contract's fields, the result also has `warnings` (for example "shortened to fit 15 s"),
so the caller can copy them into the trace: the contract asks for shortening to be reported in the
trace `errors` list, and only the caller writes the trace.
"""
from __future__ import annotations

import logging
import math
import os
import re
import time
import uuid
import wave
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# src/voice_aisle_agent/voice/tts.py -> repo root. Correct for the editable install (`make setup`).
REPO_ROOT = Path(__file__).resolve().parents[3]
AUDIO_OUT = "audio_out"  # relative to REPO_ROOT; the trace stores paths in this form
_NAME = re.compile(r"[A-Za-z0-9._-]+")  # same characters as tts.audio_path in trace.schema.json
PROVIDERS = ("piper", "fake")
DEFAULT_VOICE = "en_US-lessac-medium"
DEFAULT_MODEL_DIR = Path.home() / ".cache" / "voice-aisle-agent" / "piper"
SENTENCE_PAUSE_S = 0.25
FAKE_SECONDS_PER_WORD = 0.4
FAKE_SAMPLE_RATE = 16_000


class TTSError(RuntimeError):
    """No speech can be produced for this text.

    Either the provider cannot run (for example, the voice files are missing) or not even one word
    fits in `max_seconds`. No audio file is written. The caller treats it as a turn without speech:
    trace `tts` is null and the message goes into the trace `errors` (voice contract, agent_state.md).
    """


# ---------------------------------------------------------------------------
# Public function (the contract)
# ---------------------------------------------------------------------------


def synthesize(text: str, max_seconds: float = 15.0, name: str | None = None) -> dict[str, Any]:
    """Turn the spoken summary into a WAV file.

    Markdown symbols and list numbers are removed and the text is spoken sentence by sentence.
    Whole sentences are kept while the audio fits in `max_seconds`; if even the first sentence is
    too long, it is cut to the words that fit. Shortening never raises; it is reported in
    `warnings`.

    The file is `audio_out/<name>.wav`; the agent passes the trace id as `name`. Without a name, a
    unique one is made up. `name` may use letters, digits, ".", "_", and "-" (no folders, no
    extension).

    Returns `audio_path` (relative to the repo root, for example `audio_out/trace-0001.wav`),
    `spoken_text`, `duration_s`, `latency_ms`, and `warnings`.
    Raises ValueError for a bad `name`, a non-positive `max_seconds`, or text with nothing to say,
    and TTSError when the provider cannot run or not even one word fits in `max_seconds`.
    """
    if max_seconds <= 0:
        raise ValueError("max_seconds must be positive")
    if name is not None and not _NAME.fullmatch(name):
        raise ValueError(f"Invalid audio name {name!r}: use only letters, digits, '.', '_', and '-'")
    cleaned = clean_for_speech(text)
    if not cleaned:
        raise ValueError("Nothing to synthesize: the text is empty after cleanup")

    provider = _provider()
    engine = _engine(provider, os.environ.get("TTS_VOICE") or DEFAULT_VOICE, _model_dir())

    start = time.perf_counter()
    pcm, sample_rate, spoken, warnings = _synthesize_within(engine, split_sentences(cleaned), max_seconds)
    audio_path = f"{AUDIO_OUT}/{name or _default_name()}.wav"
    path = REPO_ROOT / audio_path
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_wav(path, pcm, sample_rate)
    duration_s = round(len(pcm) / 2 / sample_rate, 2)
    latency_ms = int((time.perf_counter() - start) * 1000)

    logger.info(
        "tts provider=%s words=%d duration_s=%.2f latency_ms=%d shortened=%s",
        provider, len(spoken.split()), duration_s, latency_ms, bool(warnings),
    )
    return {
        "audio_path": audio_path,
        "spoken_text": spoken,
        "duration_s": duration_s,
        "latency_ms": latency_ms,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Text cleanup
# ---------------------------------------------------------------------------

_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL = re.compile(r"https?://\S+")
_LIST_MARKER = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_HEADING = re.compile(r"^\s*#{1,6}\s*")
_SYMBOLS = re.compile(r"[*_`#>|~]")
_SPACES = re.compile(r"\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def clean_for_speech(text: str) -> str:
    """Remove markdown and list markers so the voice does not read symbols aloud.

    Each non-empty line becomes its own sentence, so list items are not run together.
    """
    lines = []
    for line in (text or "").splitlines():
        line = _LINK.sub(r"\1", line)
        line = _URL.sub("", line)
        line = _HEADING.sub("", line)
        line = _LIST_MARKER.sub("", line)
        line = _SYMBOLS.sub("", line)
        line = _SPACES.sub(" ", line).strip(" :;-")
        if line:
            lines.append(line if line[-1] in ".!?" else line + ".")
    return " ".join(lines)


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


# ---------------------------------------------------------------------------
# Length control
# ---------------------------------------------------------------------------


def _synthesize_within(engine, sentences: list[str], max_seconds: float):
    """Synthesize sentences until the next one would not fit; trim the first one if needed."""
    pieces: list[bytes] = []
    kept: list[str] = []
    total_s = 0.0
    sample_rate = None
    warnings: list[str] = []

    for sentence in sentences:
        pcm, rate = engine.synthesize(sentence)
        sample_rate = sample_rate or rate
        pause = _silence(SENTENCE_PAUSE_S, rate) if pieces else b""
        length_s = (len(pause) + len(pcm)) / 2 / rate
        if total_s + length_s <= max_seconds:
            pieces += [pause, pcm]
            kept.append(sentence)
            total_s += length_s
            continue
        if not kept:  # the first sentence alone is too long: keep the words that fit
            words = sentence.split()
            estimate = min(len(words), max(1, math.floor(len(words) * max_seconds / length_s)))
            for keep in range(estimate, 0, -1):
                trimmed = " ".join(words[:keep]).rstrip(",;:.!?") + "."
                pcm, rate = engine.synthesize(trimmed)
                if len(pcm) / 2 / rate <= max_seconds:
                    break
            else:  # not even the first word fits: no speech for this turn
                raise TTSError(
                    f"Not even one word of the spoken summary fits in {max_seconds:g} s; no audio written"
                )
            pieces.append(pcm)
            kept.append(trimmed)
        warnings.append(f"Spoken summary shortened to fit {max_seconds:g} s")
        break

    return b"".join(pieces), sample_rate, " ".join(kept), warnings


def _silence(seconds: float, sample_rate: int) -> bytes:
    return b"\x00\x00" * int(seconds * sample_rate)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _default_name() -> str:
    return f"tts-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"


def _write_wav(path: Path, pcm: bytes, sample_rate: int) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)  # 16-bit
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


def _provider() -> str:
    provider = os.environ.get("TTS_PROVIDER", "").strip().lower() or "piper"
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown TTS_PROVIDER {provider!r}; use one of: {', '.join(PROVIDERS)}")
    return provider


def _model_dir() -> Path:
    return Path(os.environ.get("VOICE_MODEL_DIR") or DEFAULT_MODEL_DIR).expanduser()


@lru_cache(maxsize=2)
def _engine(provider: str, voice: str, model_dir: Path):
    if provider == "fake":
        return _FakeEngine()
    return _PiperEngine(voice, model_dir)


class _PiperEngine:
    def __init__(self, voice: str, model_dir: Path):
        model_path = model_dir / f"{voice}.onnx"
        if not model_path.is_file() or not model_path.with_suffix(".onnx.json").is_file():
            raise TTSError(
                f"Piper voice {voice!r} not found in {model_dir}. Download it with: "
                "scripts/download_voice_models.sh (or python -m piper.download_voices "
                f"{voice} --download-dir {model_dir})"
            )
        from piper import PiperVoice

        start = time.perf_counter()
        self._voice = PiperVoice.load(model_path)
        logger.info("tts voice=%s loaded_in_ms=%d", voice, int((time.perf_counter() - start) * 1000))

    def synthesize(self, text: str) -> tuple[bytes, int]:
        """16-bit mono PCM bytes and the sample rate."""
        pcm, rate = b"", None
        for chunk in self._voice.synthesize(text):
            if chunk.sample_channels != 1 or chunk.sample_width != 2:
                raise TTSError("Piper returned audio that is not 16-bit mono")
            pcm += chunk.audio_int16_bytes
            rate = chunk.sample_rate
        if rate is None:
            raise TTSError(f"Piper produced no audio for: {text!r}")
        return pcm, rate


class _FakeEngine:
    """Silence whose length follows the word count. Test double; not speech."""

    def synthesize(self, text: str) -> tuple[bytes, int]:
        seconds = FAKE_SECONDS_PER_WORD * len(text.split())
        return _silence(seconds, FAKE_SAMPLE_RATE), FAKE_SAMPLE_RATE
