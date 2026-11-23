#!/usr/bin/env bash
# Download the speech models used by voice/asr.py and voice/tts.py (issue A10). Run once per machine;
# afterwards ASR and TTS run offline. Nothing is written inside the repo:
#   Piper voice    -> VOICE_MODEL_DIR (default ~/.cache/voice-aisle-agent/piper), about 63 MB
#   Whisper model  -> the Hugging Face cache (~/.cache/huggingface), about 145 MB for base.en
# Settings come from the environment or .env: TTS_VOICE, VOICE_MODEL_DIR, ASR_MODEL.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -z "${VIRTUAL_ENV:-}" ] && [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  . .venv/bin/activate
fi
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

VOICE="${TTS_VOICE:-en_US-lessac-medium}"
MODEL_DIR="${VOICE_MODEL_DIR:-$HOME/.cache/voice-aisle-agent/piper}"
WHISPER="${ASR_MODEL:-base.en}"

mkdir -p "$MODEL_DIR"
echo "Piper voice $VOICE -> $MODEL_DIR"
python -m piper.download_voices "$VOICE" --download-dir "$MODEL_DIR"

echo "Whisper model $WHISPER -> Hugging Face cache"
python -c "import sys; from faster_whisper import WhisperModel; WhisperModel(sys.argv[1], device='cpu', compute_type='int8')" "$WHISPER"

echo "Done. Check with: VOICE_LIVE=1 python -m pytest tests/unit/test_voice.py -k live"
