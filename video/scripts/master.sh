#!/usr/bin/env bash
# Two-pass loudness mastering of the rendered video's audio (-14 LUFS, -1.5 dBTP); video copied as is.
#   ./scripts/master.sh out/cipherpeek-demo.mp4 out/CipherPeek-Demo-3min.mp4
set -euo pipefail
IN=${1:-out/cipherpeek-demo.mp4}
OUT=${2:-out/CipherPeek-Demo-3min.mp4}
read -r MI MTP MLRA MTH OFF < <(ffmpeg -hide_banner -i "$IN" -vn -af loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json -f null - 2>&1 |
  sed -n '/^{/,/^}/p' | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['input_i'],d['input_tp'],d['input_lra'],d['input_thresh'],d['target_offset'])")
ffmpeg -v error -y -i "$IN" -c:v copy \
  -af "loudnorm=I=-14:TP=-1.5:LRA=11:measured_I=${MI}:measured_TP=${MTP}:measured_LRA=${MLRA}:measured_thresh=${MTH}:offset=${OFF}:linear=true" \
  -ar 48000 -c:a aac -b:a 320k -movflags +faststart "$OUT"
ffmpeg -hide_banner -i "$OUT" -af ebur128=peak=true -f null - 2>&1 | sed -n '/Summary/,$p' | grep -E " I:|Peak:"
echo "→ $OUT ($(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT") s)"
