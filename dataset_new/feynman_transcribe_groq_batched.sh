#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${1:-./feynman_data}"
GROQ_API_KEY="${GROQ_API_KEY:-}"
WHISPER_MODEL="${WHISPER_MODEL:-whisper-large-v3-turbo}"
LANGUAGE="${LANGUAGE:-en}"
BATCH_SIZE="${BATCH_SIZE:-10}"
BATCH_SECONDS="${BATCH_SECONDS:-0}"
SLEEP_BETWEEN_REQUESTS="${SLEEP_BETWEEN_REQUESTS:-4}"
FORCE="${FORCE:-0}"

mkdir -p "$TARGET_DIR"/{transcripts,logs,batches}

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$TARGET_DIR/logs/transcribe.log"
}

if [ -z "$GROQ_API_KEY" ]; then
  echo "ERROR: Set GROQ_API_KEY before running." >&2
  echo "Example: export GROQ_API_KEY=your_key_here" >&2
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ERROR: ffmpeg is required for concatenation." >&2
  exit 1
fi

if ! command -v ffprobe >/dev/null 2>&1; then
  echo "ERROR: ffprobe is required." >&2
  exit 1
fi

if ! python3 -c "import requests" >/dev/null 2>&1; then
  pip install -q requests
fi

echo "=============================================="
echo " Feynman Groq batched transcription pipeline "
echo "=============================================="
log "Target directory: $TARGET_DIR"
log "Model: $WHISPER_MODEL"
log "Batch size: $BATCH_SIZE"
log "Batch seconds: $BATCH_SECONDS"

MANIFEST="$TARGET_DIR/transcripts/batch_manifest.jsonl"
: > "$MANIFEST"

get_duration() {
  ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$1" | awk '{print int($1+0.5)}'
}

collect_audio_files() {
  find "$TARGET_DIR" \
    \( -path "$TARGET_DIR/transcripts" -o -path "$TARGET_DIR/logs" -o -path "$TARGET_DIR/metadata" -o -path "$TARGET_DIR/batches" \) -prune -o \
    -type f \( -iname '*.wav' -o -iname '*.mp3' -o -iname '*.m4a' -o -iname '*.ogg' -o -iname '*.flac' -o -iname '*.webm' -o -iname '*.mp4' \) -print0 | sort -z
}

build_batches() {
  python3 - "$TARGET_DIR" "$BATCH_SIZE" "$BATCH_SECONDS" "$MANIFEST" <<'PY'
import json, os, subprocess, sys
from pathlib import Path

base = Path(sys.argv[1])
batch_size = int(sys.argv[2])
batch_seconds = int(sys.argv[3])
manifest = Path(sys.argv[4])

skip = {base/'transcripts', base/'logs', base/'metadata', base/'batches'}
exts = {'.wav', '.mp3', '.m4a', '.ogg', '.flac', '.webm', '.mp4'}
files = []
for p in sorted(base.rglob('*')):
    if not p.is_file():
        continue
    if any(str(p).startswith(str(s)) for s in skip):
        continue
    if p.suffix.lower() in exts:
        files.append(p)

def duration(path):
    out = subprocess.check_output([
        'ffprobe','-v','error','-show_entries','format=duration',
        '-of','default=noprint_wrappers=1:nokey=1', str(path)
    ], text=True).strip()
    try:
        return float(out)
    except:
        return 0.0

entries = []
current = []
current_dur = 0.0
batch_idx = 1
for f in files:
    d = duration(f)
    hit_size = batch_size > 0 and len(current) >= batch_size
    hit_time = batch_seconds > 0 and current and (current_dur + d) > batch_seconds
    if hit_size or hit_time:
        entries.append({'batch_index': batch_idx, 'files': current, 'duration_seconds': round(current_dur, 3)})
        batch_idx += 1
        current = []
        current_dur = 0.0
    current.append({'path': str(f), 'duration_seconds': round(d, 3), 'name': f.name})
    current_dur += d
if current:
    entries.append({'batch_index': batch_idx, 'files': current, 'duration_seconds': round(current_dur, 3)})

with manifest.open('w', encoding='utf-8') as fp:
    for e in entries:
        fp.write(json.dumps(e, ensure_ascii=False) + '\n')
print(len(entries))
PY
}

create_concat_batch() {
  local batch_index="$1"
  local manifest_line="$2"
  python3 - "$TARGET_DIR" "$batch_index" "$manifest_line" <<'PY'
import json, os, shlex, subprocess, sys
from pathlib import Path

base = Path(sys.argv[1])
batch_index = int(sys.argv[2])
entry = json.loads(sys.argv[3])
batch_dir = base / 'batches'
batch_dir.mkdir(parents=True, exist_ok=True)
list_path = batch_dir / f'batch_{batch_index:04d}.txt'
out_audio = batch_dir / f'batch_{batch_index:04d}.wav'
segments_path = batch_dir / f'batch_{batch_index:04d}_segments.json'

with list_path.open('w', encoding='utf-8') as f:
    for item in entry['files']:
        f.write("file '{}'\n".format(str(Path(item['path']).resolve()).replace("'", "'\\''")))

segments = []
cursor = 0.0
for item in entry['files']:
    start = cursor
    end = cursor + float(item['duration_seconds'])
    segments.append({
        'source_path': item['path'],
        'name': item['name'],
        'start_seconds': round(start, 3),
        'end_seconds': round(end, 3),
        'duration_seconds': round(float(item['duration_seconds']), 3)
    })
    cursor = end

with segments_path.open('w', encoding='utf-8') as f:
    json.dump({'batch_index': batch_index, 'segments': segments}, f, indent=2)

subprocess.check_call([
    'ffmpeg','-y','-f','concat','-safe','0','-i', str(list_path),
    '-ar','16000','-ac','1','-c:a','pcm_s16le', str(out_audio)
])

print(str(out_audio))
print(str(segments_path))
PY
}

transcribe_batch() {
  local batch_audio="$1"
  local out_json="$2"
  local tmp_response
  tmp_response=$(mktemp)
  local attempt=0
  while true; do
    attempt=$((attempt+1))
    log "Transcribing batch $(basename "$batch_audio") attempt $attempt"
    set +e
    python3 - "$batch_audio" "$tmp_response" "$GROQ_API_KEY" "$WHISPER_MODEL" "$LANGUAGE" <<'PY'
import sys, requests
batch_audio, out_json, api_key, model, language = sys.argv[1:6]
with open(batch_audio, 'rb') as f:
    files = {'file': (batch_audio.split('/')[-1], f, 'audio/wav')}
    data = {
        'model': model,
        'response_format': 'verbose_json',
        'timestamp_granularities[]': 'word',
        'language': language,
    }
    r = requests.post(
        'https://api.groq.com/openai/v1/audio/transcriptions',
        headers={'Authorization': f'Bearer {api_key}'},
        files=files,
        data=data,
        timeout=3600,
    )
    if r.status_code == 429:
        retry_after = r.headers.get('retry-after', '60')
        print(retry_after)
        sys.exit(29)
    r.raise_for_status()
    with open(out_json, 'w', encoding='utf-8') as out:
        out.write(r.text)
PY
    status=$?
    set -e
    if [ "$status" -eq 0 ]; then
      mv "$tmp_response" "$out_json"
      break
    elif [ "$status" -eq 29 ]; then
      retry_after=$(cat "$tmp_response" 2>/dev/null || echo 60)
      rm -f "$tmp_response"
      log "Hit 429 rate limit. Sleeping for ${retry_after}s"
      sleep "$retry_after"
    else
      rm -f "$tmp_response"
      return "$status"
    fi
  done
}

split_batch_output() {
  local transcript_json="$1"
  local segments_json="$2"
  python3 - "$transcript_json" "$segments_json" "$TARGET_DIR/transcripts" <<'PY'
import json, sys
from pathlib import Path

transcript_path = Path(sys.argv[1])
segments_path = Path(sys.argv[2])
out_dir = Path(sys.argv[3])

transcript = json.loads(transcript_path.read_text(encoding='utf-8'))
segments_meta = json.loads(segments_path.read_text(encoding='utf-8'))['segments']
text = transcript.get('text', '')
words = transcript.get('words', []) or []
segments_verbose = transcript.get('segments', []) or []

for item in segments_meta:
    start = item['start_seconds']
    end = item['end_seconds']
    matched_words = [w.get('word','') for w in words if float(w.get('start', -1)) >= start and float(w.get('end', -1)) <= end]
    if matched_words:
        piece = ' '.join(matched_words).strip()
    else:
        matched_segments = [s.get('text','') for s in segments_verbose if float(s.get('start', -1)) < end and float(s.get('end', -1)) > start]
        piece = ' '.join(matched_segments).strip() if matched_segments else ''
    src = item['source_path']
    rel = src.split('/feynman_data/', 1)[-1] if '/feynman_data/' in src else Path(src).name
    safe = rel.replace('/', '__')
    out_txt = out_dir / f'{safe}.txt'
    out_json = out_dir / f'{safe}.json'
    payload = {
        'source_path': src,
        'start_seconds': start,
        'end_seconds': end,
        'text': piece,
        'batch_transcript_file': str(transcript_path),
    }
    out_txt.write_text(piece, encoding='utf-8')
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
PY
}

batch_count=$(build_batches)
log "Prepared $batch_count batches"

batch_num=0
while IFS= read -r manifest_line; do
  batch_num=$((batch_num+1))
  out_json="$TARGET_DIR/batches/batch_$(printf '%04d' "$batch_num")_transcript.json"
  if [ -s "$out_json" ] && [ "$FORCE" != "1" ]; then
    log "Skipping existing batch transcript $out_json"
  else
    mapfile -t created < <(create_concat_batch "$batch_num" "$manifest_line")
    batch_audio="${created[0]}"
    segments_json="${created[1]}"
    transcribe_batch "$batch_audio" "$out_json"
    split_batch_output "$out_json" "$segments_json"
    sleep "$SLEEP_BETWEEN_REQUESTS"
  fi
done < "$MANIFEST"

log "Batched transcription stage complete"
