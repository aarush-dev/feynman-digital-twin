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
RESUME="${RESUME:-1}"

mkdir -p "$TARGET_DIR"/{transcripts,logs,batches,state}

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$TARGET_DIR/logs/transcribe.log"
}

if [ -z "$GROQ_API_KEY" ]; then
  echo "ERROR: Set GROQ_API_KEY before running." >&2
  echo "Example: export GROQ_API_KEY=your_key_here" >&2
  exit 1
fi

command -v ffmpeg >/dev/null 2>&1 || { echo "ERROR: ffmpeg is required." >&2; exit 1; }
command -v ffprobe >/dev/null 2>&1 || { echo "ERROR: ffprobe is required." >&2; exit 1; }

if ! python3 -c "import requests" >/dev/null 2>&1; then
  pip install -q requests
fi

echo "===================================================="
echo " Feynman Groq batched transcription with resume "
echo "===================================================="
log "Target directory: $TARGET_DIR"
log "Model: $WHISPER_MODEL"
log "Batch size: $BATCH_SIZE"
log "Batch seconds: $BATCH_SECONDS"
log "Resume enabled: $RESUME"

MANIFEST="$TARGET_DIR/transcripts/batch_manifest.jsonl"
CHECKPOINT_JSON="$TARGET_DIR/state/checkpoint.json"
DONE_BATCHES_TXT="$TARGET_DIR/state/done_batches.txt"
FAILED_BATCHES_TXT="$TARGET_DIR/state/failed_batches.txt"
LAST_BATCH_TXT="$TARGET_DIR/state/last_batch.txt"
mkdir -p "$TARGET_DIR/state"
touch "$DONE_BATCHES_TXT" "$FAILED_BATCHES_TXT"

build_batches() {
  python3 - "$TARGET_DIR" "$BATCH_SIZE" "$BATCH_SECONDS" "$MANIFEST" <<'PY'
import json, subprocess, sys
from pathlib import Path

base = Path(sys.argv[1])
batch_size = int(sys.argv[2])
batch_seconds = int(sys.argv[3])
manifest = Path(sys.argv[4])
skip_prefixes = [base/'transcripts', base/'logs', base/'metadata', base/'batches', base/'state']
exts = {'.wav', '.mp3', '.m4a', '.ogg', '.flac', '.webm', '.mp4'}

files = []
for p in sorted(base.rglob('*')):
    if not p.is_file():
        continue
    if any(str(p).startswith(str(s)) for s in skip_prefixes):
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

save_checkpoint() {
  local batch_num="$1"
  local phase="$2"
  local batch_audio="$3"
  local transcript_json="$4"
  python3 - "$CHECKPOINT_JSON" "$batch_num" "$phase" "$batch_audio" "$transcript_json" <<'PY'
import json, sys
path, batch_num, phase, batch_audio, transcript_json = sys.argv[1:6]
payload = {
    'last_batch_index': int(batch_num),
    'phase': phase,
    'batch_audio': batch_audio,
    'transcript_json': transcript_json,
}
with open(path, 'w', encoding='utf-8') as f:
    json.dump(payload, f, indent=2)
PY
  echo "$batch_num" > "$LAST_BATCH_TXT"
}

mark_done() {
  local batch_num="$1"
  grep -qx "$batch_num" "$DONE_BATCHES_TXT" || echo "$batch_num" >> "$DONE_BATCHES_TXT"
  python3 - "$FAILED_BATCHES_TXT" "$batch_num" <<'PY'
import sys
path, batch = sys.argv[1:3]
try:
    with open(path, 'r', encoding='utf-8') as f:
        lines = [x.strip() for x in f if x.strip() and x.strip() != batch]
    with open(path, 'w', encoding='utf-8') as f:
        for line in lines:
            f.write(line + '\n')
except FileNotFoundError:
    pass
PY
}

mark_failed() {
  local batch_num="$1"
  grep -qx "$batch_num" "$FAILED_BATCHES_TXT" || echo "$batch_num" >> "$FAILED_BATCHES_TXT"
}

create_concat_batch() {
  local batch_index="$1"
  local manifest_line="$2"
  python3 - "$TARGET_DIR" "$batch_index" "$manifest_line" <<'PY'
import json, subprocess, sys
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
        safe = str(Path(item['path']).resolve()).replace("'", "'\\''")
        f.write("file '{}'\n".format(safe))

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

if not out_audio.exists():
    subprocess.check_call([
        'ffmpeg','-nostdin','-y','-loglevel','error',
        '-f','concat','-safe','0','-i', str(list_path),
        '-ar','16000','-ac','1','-c:a','pcm_s16le', str(out_audio)
    ])

print(str(out_audio))
print(str(segments_path))
PY
}

transcribe_batch() {
  local batch_audio="$1"
  local out_json="$2"
  local attempt=0
  while true; do
    attempt=$((attempt+1))
    log "Transcribing batch $(basename "$batch_audio") attempt $attempt"
    local pyout
    set +e
    pyout=$(python3 - "$batch_audio" "$out_json" "$GROQ_API_KEY" "$WHISPER_MODEL" "$LANGUAGE" <<'PY'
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
        print('RATE_LIMIT:' + r.headers.get('retry-after', '60'))
        sys.exit(29)
    r.raise_for_status()
    with open(out_json, 'w', encoding='utf-8') as out:
        out.write(r.text)
    print('OK')
PY
 2>&1)
    status=$?
    set -e
    if [ "$status" -eq 0 ]; then
      break
    elif [ "$status" -eq 29 ]; then
      retry_after=$(printf '%s\n' "$pyout" | awk -F: '/RATE_LIMIT:/{print $2}' | tail -n1)
      retry_after="${retry_after:-60}"
      log "Hit 429 rate limit. Sleeping for ${retry_after}s"
      sleep "$retry_after"
    else
      printf '%s\n' "$pyout" >&2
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
    safe = src.replace('/', '__')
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
  if [ "$RESUME" = "1" ] && grep -qx "$batch_num" "$DONE_BATCHES_TXT" && [ "$FORCE" != "1" ]; then
    log "Skipping completed batch $batch_num"
    continue
  fi

  out_json="$TARGET_DIR/batches/batch_$(printf '%04d' "$batch_num")_transcript.json"
  created_output=$(create_concat_batch "$batch_num" "$manifest_line")
  batch_audio=$(printf '%s\n' "$created_output" | sed -n '1p')
  segments_json=$(printf '%s\n' "$created_output" | sed -n '2p')

  save_checkpoint "$batch_num" "prepared" "$batch_audio" "$out_json"

  if [ -s "$out_json" ] && [ "$FORCE" != "1" ]; then
    log "Skipping existing batch transcript $out_json"
  else
    if ! transcribe_batch "$batch_audio" "$out_json"; then
      mark_failed "$batch_num"
      save_checkpoint "$batch_num" "failed_transcribe" "$batch_audio" "$out_json"
      log "Batch $batch_num failed during transcription"
      exit 1
    fi
  fi

  save_checkpoint "$batch_num" "transcribed" "$batch_audio" "$out_json"

  if ! split_batch_output "$out_json" "$segments_json"; then
    mark_failed "$batch_num"
    save_checkpoint "$batch_num" "failed_split" "$batch_audio" "$out_json"
    log "Batch $batch_num failed during split"
    exit 1
  fi

  mark_done "$batch_num"
  save_checkpoint "$batch_num" "done" "$batch_audio" "$out_json"
  sleep "$SLEEP_BETWEEN_REQUESTS"
done < "$MANIFEST"

log "Batched transcription stage complete"
