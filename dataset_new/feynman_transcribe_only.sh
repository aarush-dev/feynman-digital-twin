#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${1:-./feynman_data}"
OPENROUTER_API_KEY="${OPENROUTER_API_KEY:-}"
WHISPER_MODEL="${WHISPER_MODEL:-openai/whisper-large-v3}"
MAX_FILES="${MAX_FILES:-0}"
LANGUAGE="${LANGUAGE:-en}"

mkdir -p "$TARGET_DIR"/{transcripts,logs}

log() {
  printf '[%s] %s
' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$TARGET_DIR/logs/transcribe.log"
}

if [ -z "$OPENROUTER_API_KEY" ]; then
  echo "ERROR: Set OPENROUTER_API_KEY before running." >&2
  echo "Example: export OPENROUTER_API_KEY=your_key_here" >&2
  exit 1
fi

if ! python3 -c "import requests" >/dev/null 2>&1; then
  pip install -q requests
fi

echo "========================================"
echo " Feynman Whisper transcription stage "
echo "========================================"
log "Target directory: $TARGET_DIR"
log "Model: $WHISPER_MODEL"

transcribe_one() {
  local audio_file="$1"
  local rel out_json out_txt
  rel="${audio_file#$TARGET_DIR/}"
  out_json="$TARGET_DIR/transcripts/${rel//\//__}.json"
  out_txt="$TARGET_DIR/transcripts/${rel//\//__}.txt"

  if [ -s "$out_json" ]; then
    log "Skipping existing transcript: $audio_file"
    return 0
  fi

  log "Transcribing: $audio_file"
  python3 - "$audio_file" "$out_json" "$out_txt" "$OPENROUTER_API_KEY" "$WHISPER_MODEL" "$LANGUAGE" <<'PY'
import base64, json, sys, requests
from pathlib import Path

audio_file, out_json, out_txt, api_key, model, language = sys.argv[1:7]
fmt = Path(audio_file).suffix.lower().lstrip('.')
with open(audio_file, 'rb') as f:
    b64 = base64.b64encode(f.read()).decode('ascii')

payload = {
    'model': model,
    'input_audio': {'data': b64, 'format': fmt},
    'language': language,
}

r = requests.post(
    'https://openrouter.ai/api/v1/audio/transcriptions',
    headers={
        'Authorization': f'Bearer {api_key}',
        'Content-Type': 'application/json',
    },
    json=payload,
    timeout=1800,
)
r.raise_for_status()
text = r.text
with open(out_json, 'w', encoding='utf-8') as f:
    f.write(text)
try:
    data = json.loads(text)
    transcript = data.get('text') or data.get('transcript') or ''
except Exception:
    transcript = ''
with open(out_txt, 'w', encoding='utf-8') as f:
    f.write(transcript)
PY
}

count=0
while IFS= read -r -d '' f; do
  transcribe_one "$f"
  count=$((count+1))
  if [ "$MAX_FILES" -gt 0 ] && [ "$count" -ge "$MAX_FILES" ]; then
    log "Reached MAX_FILES=$MAX_FILES"
    break
  fi
done < <(find "$TARGET_DIR"   \( -path "$TARGET_DIR/transcripts" -o -path "$TARGET_DIR/logs" -o -path "$TARGET_DIR/metadata" \) -prune -o   -type f \( -iname '*.wav' -o -iname '*.mp3' -o -iname '*.m4a' -o -iname '*.ogg' -o -iname '*.flac' -o -iname '*.webm' -o -iname '*.mp4' \) -print0)

log "Transcription stage complete"
