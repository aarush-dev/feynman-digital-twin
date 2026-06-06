#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${1:-./feynman_data}"
mkdir -p "$TARGET_DIR"/{audio,hf_audio,metadata,logs}

log() {
  printf '[%s] %s
' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$TARGET_DIR/logs/download.log"
}

need_or_install() {
  local cmd="$1"
  local install_cmd="$2"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    log "Installing $cmd"
    eval "$install_cmd"
  fi
}

echo "===================================="
echo " Feynman dataset download pipeline "
echo "===================================="
log "Target directory: $TARGET_DIR"

need_or_install kaggle "pip install -q kaggle"
need_or_install hf "pip install -q 'huggingface_hub[cli]'"
need_or_install unzip "python3 - <<'PY'
import shutil, subprocess
if not shutil.which('unzip') and shutil.which('apt-get'):
    subprocess.check_call(['apt-get','update'])
    subprocess.check_call(['apt-get','install','-y','unzip'])
PY"

if [ -f "$HOME/.kaggle/kaggle.json" ]; then
  chmod 600 "$HOME/.kaggle/kaggle.json" 2>/dev/null || true
  log "Kaggle credentials found"
else
  log "No Kaggle credentials found at ~/.kaggle/kaggle.json"
  log "Create one from https://www.kaggle.com/settings/api"
fi

KAGGLE_DATASETS=(
  "naifaganadily/fun-to-imagine-with-richard-feynman-audio-clips"
  "naifaganadily/fun-to-imagine-with-richard-feynman-video-clips"
)

HF_DATASETS=(
  "NoeFlandre/feynman-audio-lectures-dataset"
  "T-T-S/FunToImagineWithRichardFeynmanAudioClips"
)

for ds in "${KAGGLE_DATASETS[@]}"; do
  name="${ds##*/}"
  zip_path="$TARGET_DIR/audio/${name}.zip"
  out_dir="$TARGET_DIR/audio/${name}"
  mkdir -p "$out_dir"
  log "Kaggle download: $ds"
  if kaggle datasets download -d "$ds" -p "$TARGET_DIR/audio" 2>&1 | tee -a "$TARGET_DIR/logs/download.log"; then
    if [ -f "$zip_path" ]; then
      unzip -o "$zip_path" -d "$out_dir" 2>&1 | tee -a "$TARGET_DIR/logs/download.log" || true
    else
      log "Expected zip not found: $zip_path"
    fi
  else
    log "Kaggle download failed: $ds"
  fi
done

for ds in "${HF_DATASETS[@]}"; do
  name="${ds##*/}"
  out_dir="$TARGET_DIR/hf_audio/${name}"
  mkdir -p "$out_dir"
  log "HF download: $ds"
  hf download "$ds" --repo-type dataset --local-dir "$out_dir" 2>&1 | tee -a "$TARGET_DIR/logs/download.log" || log "HF download failed: $ds"
done

curl -L --fail --retry 3 https://www.feynmanlectures.caltech.edu/recordings.html -o "$TARGET_DIR/metadata/caltech_recordings.html" 2>/dev/null || true
curl -L --fail --retry 3 https://www.feynmanlectures.caltech.edu/ -o "$TARGET_DIR/metadata/caltech_home.html" 2>/dev/null || true

cat > "$TARGET_DIR/metadata/README.md" <<EOF
# Downloaded assets

- audio/: Kaggle downloads and extracted archives
- hf_audio/: Hugging Face CLI dataset downloads
- metadata/: Caltech reference pages
- logs/: CLI logs

Kaggle CLI supports dataset downloads after authentication, and Hugging Face documents dataset downloads through the CLI with \`hf download ... --repo-type dataset\`.
EOF

log "Download stage complete"
