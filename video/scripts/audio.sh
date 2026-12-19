#!/usr/bin/env bash
# Derive the audio the composition plays from the ElevenLabs originals (committed as mp3):
#   narration → loudness-normalised to -16 LUFS → sped up by TEMPO (pitch-preserving)  → public/voiceover/final/*.wav
#   music     → time-stretched to the video length so its own fade-out ends with the video → public/music/bed_fit.wav
# TEMPO and the total length must match src/timeline.ts (TEMPO, TOTAL_FRAMES / FPS).
set -euo pipefail
cd "$(dirname "$0")/.."
TEMPO=1.05
TOTAL_S=$(node -e "import('./src/timeline.ts').then(m=>console.log(m.TOTAL_FRAMES/m.FPS))" 2>/dev/null)

mkdir -p public/voiceover/norm public/voiceover/final
for f in public/voiceover/s*.mp3; do
  b=$(basename "$f" .mp3)
  ffmpeg -v error -y -i "$f" -af "loudnorm=I=-16:TP=-1.5:LRA=11" -ar 48000 -ac 1 "public/voiceover/norm/$b.wav"
  ffmpeg -v error -y -i "public/voiceover/norm/$b.wav" -af "atempo=$TEMPO" -ar 48000 -ac 1 "public/voiceover/final/$b.wav"
  printf '%-12s %s s\n' "$b" "$(ffprobe -v error -show_entries format=duration -of csv=p=0 "public/voiceover/final/$b.wav")"
done
ffmpeg -v error -y -i public/music/bed.mp3 -af "atempo=$(python3 -c "print(192/$TOTAL_S)")" -ar 48000 -ac 2 public/music/bed_fit.wav
echo "music: $(ffprobe -v error -show_entries format=duration -of csv=p=0 public/music/bed_fit.wav) s (video $TOTAL_S s)"
