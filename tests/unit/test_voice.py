"""Tests for the ASR and TTS functions (issue A10), against docs/contracts/voice_interface.md.

They use the "fake" providers and audio generated in a temp folder, so they need no models, no API
keys, and no committed audio. One opt-in test runs the real models: set VOICE_LIVE=1 after
running scripts/download_voice_models.sh.
"""
import json
import math
import os
import re
import struct
import wave
from pathlib import Path

import jsonschema
import pytest

from voice_aisle_agent.voice import asr, tts
from voice_aisle_agent.voice.asr import AudioInputError, transcribe
from voice_aisle_agent.voice.tts import TTSError, clean_for_speech, split_sentences, synthesize

ASR_KEYS = {"text", "language", "segments", "latency_ms"}
TTS_CONTRACT_KEYS = {"audio_path", "spoken_text", "duration_s", "latency_ms"}
TRACE_SCHEMA = Path(__file__).resolve().parents[2] / "docs" / "contracts" / "trace.schema.json"


@pytest.fixture(autouse=True)
def fake_providers(monkeypatch, tmp_path):
    monkeypatch.setenv("ASR_PROVIDER", "fake")
    monkeypatch.setenv("TTS_PROVIDER", "fake")
    monkeypatch.setattr(tts, "REPO_ROOT", tmp_path)  # audio_out/ goes to the temp folder, not the repo
    asr._engine.cache_clear()
    tts._engine.cache_clear()
    yield
    asr._engine.cache_clear()
    tts._engine.cache_clear()


def write_tone(path, seconds=1.0, rate=16_000):
    """A 440 Hz tone as a 16-bit mono WAV."""
    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(frames)))
    return path


def wav_seconds(path):
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


# --- transcribe ------------------------------------------------------------------


def test_transcribe_returns_the_contract_fields(tmp_path):
    result = transcribe(str(write_tone(tmp_path / "q.wav", seconds=1.5)))
    assert set(result) == ASR_KEYS
    assert isinstance(result["text"], str) and result["text"]
    assert result["language"] == "en"
    assert isinstance(result["latency_ms"], int) and result["latency_ms"] >= 0
    for seg in result["segments"]:
        assert set(seg) == {"start", "end", "text"}
        assert 0 <= seg["start"] <= seg["end"] <= 1.5 + 0.05


def test_transcribe_resamples_other_rates(tmp_path):
    result = transcribe(str(write_tone(tmp_path / "q.wav", seconds=2.0, rate=44_100)))
    assert result["segments"][-1]["end"] == pytest.approx(2.0, abs=0.05)


def test_transcribe_without_language_reports_one(tmp_path):
    assert transcribe(str(write_tone(tmp_path / "q.wav")), language=None)["language"]


def test_transcribe_rejects_a_missing_file(tmp_path):
    with pytest.raises(AudioInputError, match="not found"):
        transcribe(str(tmp_path / "nope.wav"))


def test_transcribe_rejects_an_empty_file(tmp_path):
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    with pytest.raises(AudioInputError, match="empty"):
        transcribe(str(empty))


def test_transcribe_rejects_a_file_that_is_not_audio(tmp_path):
    fake = tmp_path / "notes.wav"
    fake.write_text("this is not audio", encoding="utf-8")
    with pytest.raises(AudioInputError, match="Cannot decode"):
        transcribe(str(fake))


def test_transcribe_rejects_audio_without_frames(tmp_path):
    with pytest.raises(AudioInputError, match="no sound frames"):
        transcribe(str(write_tone(tmp_path / "silent.wav", seconds=0)))


class _LoaderMustNotRun:
    """Stands in for the Whisper model: a cold-start loader that fails, and records that it ran."""

    calls = 0

    def __init__(self, model):
        type(self).calls += 1
        raise RuntimeError("model loader ran")


@pytest.mark.parametrize("kind", ["missing", "empty", "not audio", "no frames"])
def test_bad_audio_is_rejected_before_the_model_loads(monkeypatch, tmp_path, kind):
    monkeypatch.setenv("ASR_PROVIDER", "faster-whisper")
    monkeypatch.setattr(asr, "_FasterWhisperEngine", _LoaderMustNotRun)
    _LoaderMustNotRun.calls = 0
    path = tmp_path / "q.wav"
    if kind == "empty":
        path.write_bytes(b"")
    elif kind == "not audio":
        path.write_text("this is not audio", encoding="utf-8")
    elif kind == "no frames":
        write_tone(path, seconds=0)
    with pytest.raises(AudioInputError):
        transcribe(str(path))
    assert _LoaderMustNotRun.calls == 0


def test_good_audio_does_reach_the_model(monkeypatch, tmp_path):
    # Control for the test above: with valid audio the (failing) loader is called.
    monkeypatch.setenv("ASR_PROVIDER", "faster-whisper")
    monkeypatch.setattr(asr, "_FasterWhisperEngine", _LoaderMustNotRun)
    with pytest.raises(RuntimeError, match="model loader ran"):
        transcribe(str(write_tone(tmp_path / "q.wav")))


def test_unknown_asr_provider_is_a_clear_error(monkeypatch, tmp_path):
    monkeypatch.setenv("ASR_PROVIDER", "nope")
    with pytest.raises(ValueError, match="ASR_PROVIDER"):
        transcribe(str(write_tone(tmp_path / "q.wav")))


# --- text cleanup ------------------------------------------------------------------


def test_clean_for_speech_removes_markdown_links_and_list_markers():
    text = "**Top pick:** the [Brightwood kit](https://shop.example.com/p/1) at $23.99\n1. EcoPlanet set\n- Starfield `projector`"
    assert clean_for_speech(text) == "Top pick: the Brightwood kit at $23.99. EcoPlanet set. Starfield projector."


def test_clean_for_speech_drops_bare_urls_and_headings():
    assert clean_for_speech("## Sources\nSee https://shop.example.com/p/1 for more!") == "Sources. See for more!"


def test_split_sentences():
    assert split_sentences("One. Two! Three? Four") == ["One.", "Two!", "Three?", "Four"]


# --- synthesize ------------------------------------------------------------------


def test_synthesize_returns_the_contract_fields_and_a_real_wav(tmp_path):
    result = synthesize("I found three science kits. My top pick is the volcano kit.")
    assert set(result) == TTS_CONTRACT_KEYS | {"warnings"}
    assert re.fullmatch(r"audio_out/tts-[0-9-]+-[0-9a-f]{8}\.wav", result["audio_path"])
    assert result["duration_s"] == pytest.approx(wav_seconds(tmp_path / result["audio_path"]), abs=0.01)
    assert isinstance(result["latency_ms"], int)
    assert result["warnings"] == []
    assert result["spoken_text"] == "I found three science kits. My top pick is the volcano kit."


def test_synthesize_names_the_file_after_name(tmp_path):
    result = synthesize("Hello there.", name="trace-0001")
    assert result["audio_path"] == "audio_out/trace-0001.wav"
    assert (tmp_path / "audio_out" / "trace-0001.wav").is_file()


@pytest.mark.parametrize("name", ["../escape", "a/b", "", "trace 0001"])
def test_synthesize_rejects_a_name_that_is_not_a_plain_file_name(name):
    with pytest.raises(ValueError, match="Invalid audio name"):
        synthesize("Hello there.", name=name)


def test_synthesize_result_fits_the_trace_tts_schema():
    # What the agent copies into trace.tts (everything but warnings) must pass the trace contract.
    tts_schema = json.loads(TRACE_SCHEMA.read_text(encoding="utf-8"))["properties"]["tts"]
    result = synthesize("My top pick is the volcano kit.", name="trace-0001")
    jsonschema.validate({k: result[k] for k in TTS_CONTRACT_KEYS}, tts_schema)


def test_synthesize_keeps_whole_sentences_that_fit():
    # Fake voice: 0.4 s per word. Ten words is 4 s; adding the second sentence would pass 5 s.
    sentence = "one two three four five six seven eight nine ten."
    result = synthesize(f"{sentence} {sentence} {sentence}", max_seconds=5)
    assert result["spoken_text"] == sentence
    assert result["duration_s"] <= 5
    assert result["warnings"] == ["Spoken summary shortened to fit 5 s"]


def test_synthesize_trims_a_first_sentence_that_is_too_long(tmp_path):
    words = " ".join(f"w{i}" for i in range(20))  # 8 s with the fake voice
    result = synthesize(words + ".", max_seconds=5)
    # 0.4 s per word: 12 words is 4.8 s, 13 would be 5.2 s.
    assert result["spoken_text"] == " ".join(f"w{i}" for i in range(12)) + "."
    assert wav_seconds(tmp_path / result["audio_path"]) == pytest.approx(4.8, abs=0.001)
    assert result["duration_s"] == pytest.approx(4.8, abs=0.01)
    assert result["warnings"] == ["Spoken summary shortened to fit 5 s"]


def test_synthesize_trims_to_a_single_word_without_doubling_the_full_stop(tmp_path):
    result = synthesize("Blue. Green.", max_seconds=0.5)  # one word is 0.4 s; two do not fit
    assert result["spoken_text"] == "Blue."
    assert wav_seconds(tmp_path / result["audio_path"]) <= 0.5
    assert result["warnings"] == ["Spoken summary shortened to fit 0.5 s"]

    result = synthesize("Blue green.", max_seconds=0.5)  # the first sentence itself is trimmed
    assert result["spoken_text"] == "Blue."
    assert wav_seconds(tmp_path / result["audio_path"]) <= 0.5


def test_synthesize_writes_nothing_when_not_even_one_word_fits(tmp_path):
    # No speech for the turn: the caller sets trace tts to null and lists the error.
    with pytest.raises(TTSError, match="Not even one word"):
        synthesize("Blue.", max_seconds=0.2)  # one word is 0.4 s with the fake voice
    assert not (tmp_path / "audio_out").exists() or not any((tmp_path / "audio_out").iterdir())


def test_synthesize_rejects_text_with_nothing_to_say():
    with pytest.raises(ValueError, match="empty"):
        synthesize("** - `` **")


def test_unknown_tts_provider_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("TTS_PROVIDER", "nope")
    with pytest.raises(ValueError, match="TTS_PROVIDER"):
        synthesize("Hello.")


def test_empty_settings_mean_the_defaults(monkeypatch, tmp_path):
    # .env.example leaves these lines empty; empty must select the default provider and voice.
    for key in ("TTS_PROVIDER", "TTS_VOICE"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("VOICE_MODEL_DIR", str(tmp_path / "no-voices"))
    with pytest.raises(TTSError, match="en_US-lessac-medium"):
        synthesize("Hello.")


def test_piper_without_voice_files_explains_how_to_get_them(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_PROVIDER", "piper")
    monkeypatch.setenv("VOICE_MODEL_DIR", str(tmp_path / "no-voices"))
    with pytest.raises(TTSError, match="download_voice_models.sh"):
        synthesize("Hello.")


# --- real models (opt-in) ----------------------------------------------------------


@pytest.mark.skipif(os.environ.get("VOICE_LIVE") != "1", reason="set VOICE_LIVE=1 to run the real models")
def test_live_round_trip_piper_then_whisper(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_PROVIDER", "piper")
    monkeypatch.setenv("ASR_PROVIDER", "faster-whisper")
    spoken = synthesize("My top pick is the volcano science kit for a nine year old.", name="live")
    assert 1 < spoken["duration_s"] < 15
    heard = transcribe(str(tmp_path / spoken["audio_path"]))["text"].lower()
    for word in ("top pick", "volcano", "science kit"):
        assert word in heard, heard
