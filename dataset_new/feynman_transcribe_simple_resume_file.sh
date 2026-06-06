#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${1:-./feynman_data}"
GROQ_API_KEY="${GROQ_API_KEY:-}"
WHISPER_MODEL="${WHISPER_MODEL:-whisper-large-v3-turbo}"
LANGUAGE="${LANGUAGE:-en}"
SLEEP_BETWEEN_REQUESTS="${SLEEP_BETWEEN_REQUESTS:-3}"
CLIP_DIR="$TARGET_DIR/audio/fun-to-imagine-with-richard-feynman-video-clips"
TRANSCRIPT_DIR="$TARGET_DIR/transcripts"
LOG_DIR="$TARGET_DIR/logs"
STATE_DIR="$TARGET_DIR/state"

CLIP_NUMBERS=(21 25 26 30 31 33 34 39 43 46 51 54 57 62 65 69 71 73 76 79 82 84 87 92 95 98 125 127 132 135 138 142 145 148 150 153 156 159 162 166 169 171 174 178 181 183 186 189 191 194 196 200 204 207 211 214 217 222 225 228 230 233 238 241 243 246 251 254 257 262 265 268 273 276 278 280 283 285 288 290 293 295 298 302 305 307 313 316 319 321 324 327 332 335 338 342 344 348 350 353 356 359 361 364 367 370 373 376 379 381 384 387 392 395 399 400)

mkdir -p "$TRANSCRIPT_DIR" "$LOG_DIR" "$STATE_DIR"

log() {
  printf '[%s] %s
' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_DIR/retranscribe_hardcoded_clips.log"
}

if [ -z "$GROQ_API_KEY" ]; then
  echo "ERROR: Set GROQ_API_KEY before running." >&2
  exit 1
fi

python3 - <<'PY' >/dev/null 2>&1 || pip install -q requests
import requests
PY

safe_name() {
  python3 - "$1" "$TARGET_DIR" <<'PY'
import os, re, sys
p, target = sys.argv[1], sys.argv[2]
rel = os.path.relpath(p, target)
name = rel.replace(os.sep, '__')
name = re.sub(r'[^A-Za-z0-9_.-]+', '_', name)
print(name)
PY
}

out_json_path() { echo "$TRANSCRIPT_DIR/$(safe_name "$1").json"; }
out_txt_path() { echo "$TRANSCRIPT_DIR/$(safe_name "$1").txt"; }

transcribe_file() {
  local audio_file="$1"
  local out_json out_txt tmpjson pyout status retry_after
  out_json=$(out_json_path "$audio_file")
  out_txt=$(out_txt_path "$audio_file")
  tmpjson="$out_json.tmp"

  rm -f "$out_json" "$out_txt" "$tmpjson"
  log "Force retranscribing: $audio_file"

  set +e
  pyout=$(python3 - "$audio_file" "$tmpjson" "$GROQ_API_KEY" "$WHISPER_MODEL" "$LANGUAGE" <<'PY'
import os, sys, mimetypes, requests

audio_file, tmpjson, api_key, model, language = sys.argv[1:6]
mime = mimetypes.guess_type(audio_file)[0] or 'application/octet-stream'
with open(audio_file, 'rb') as f:
    files = {'file': (os.path.basename(audio_file), f, mime)}
    data = {'model': model, 'response_format': 'json', 'language': language}
    r = requests.post(
        'https://api.groq.com/openai/v1/audio/transcriptions',
        headers={'Authorization': f'Bearer {api_key}'},
        files=files,
        data=data,
        timeout=1800,
    )
    if r.status_code == 429:
        print('RATE_LIMIT:' + r.headers.get('retry-after', '60'))
        sys.exit(29)
    r.raise_for_status()
    with open(tmpjson, 'w', encoding='utf-8') as out:
        out.write(r.text)
PY
  2>&1)
  status=$?
  set -e

  if [ "$status" -eq 0 ]; then
    mv "$tmpjson" "$out_json"
    python3 - "$out_json" "$out_txt" <<'PY'
import json, sys
src, dst = sys.argv[1:3]
with open(src, 'r', encoding='utf-8') as f:
    data = json.load(f)
text = data.get('text') or data.get('transcript') or ''
with open(dst, 'w', encoding='utf-8') as f:
    f.write(text)
PY
    return 0
  elif [ "$status" -eq 29 ]; then
    retry_after=$(printf '%s
' "$pyout" | awk -F: '/RATE_LIMIT:/{print $2}' | tail -n1)
    retry_after="${retry_after:-60}"
    log "Rate limited. Sleeping ${retry_after}s"
    rm -f "$tmpjson"
    sleep "$retry_after"
    return 29
  else
    printf '%s
' "$pyout" >&2
    rm -f "$tmpjson"
    return "$status"
  fi
}

for n in "${CLIP_NUMBERS[@]}"; do
  audio_file="$CLIP_DIR/clip${n}.wav"
  if [ ! -f "$audio_file" ]; then
    log "Missing source file: $audio_file"
    continue
  fi
  retries=0
  while true; do
    if transcribe_file "$audio_file"; then
      echo "$audio_file" > "$STATE_DIR/last_done_file.txt"
      break
    else
      rc=$?
      if [ "$rc" -eq 29 ]; then
        continue
      fi
      retries=$((retries+1))
      if [ "$retries" -ge 3 ]; then
        echo "$audio_file" >> "$STATE_DIR/failed_hardcoded.txt"
        log "FAILED after $retries retries: $audio_file"
        break
      fi
      log "Retrying $retries/3: $audio_file"
      sleep "$SLEEP_BETWEEN_REQUESTS"
    fi
  done
  sleep "$SLEEP_BETWEEN_REQUESTS"
done

log "Hardcoded clip retranscription complete"
