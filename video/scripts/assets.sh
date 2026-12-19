#!/usr/bin/env bash
# Copy the local assets the video needs into public/ (fonts from node_modules, dashboard screenshot
# from docs/screenshots, sound effects). Run from video/: ./scripts/assets.sh   (after npm ci)
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p public/fonts public/shots public/sfx
fs=node_modules/@fontsource
cp $fs/b612/files/b612-latin-400-normal.woff2 public/fonts/
cp $fs/b612/files/b612-latin-700-normal.woff2 public/fonts/
cp $fs/b612-mono/files/b612-mono-latin-400-normal.woff2 public/fonts/
cp $fs/b612-mono/files/b612-mono-latin-700-normal.woff2 public/fonts/
cp $fs/barlow-condensed/files/barlow-condensed-latin-500-normal.woff2 public/fonts/
cp $fs/barlow-condensed/files/barlow-condensed-latin-600-normal.woff2 public/fonts/
cp $fs/barlow-condensed/files/barlow-condensed-latin-700-normal.woff2 public/fonts/
cp $fs/barlow/files/barlow-latin-400-normal.woff2 public/fonts/
cp $fs/barlow/files/barlow-latin-500-normal.woff2 public/fonts/
cp $fs/barlow/files/barlow-latin-600-normal.woff2 public/fonts/

# The dashboard screenshot (docs/screenshots, from scripts/dashboard_screens.py --replay)
cp ../docs/screenshots/replay-act1-1920x1080.png public/shots/

# Sound effects from remotion.media (the Remotion sfx set)
for s in whoosh switch mouse-click shutter-modern ding page-turn; do
  [ -f "public/sfx/$s.wav" ] || curl -sSfL -o "public/sfx/$s.wav" "https://remotion.media/$s.wav"
done
ls -la public/fonts public/shots public/sfx
