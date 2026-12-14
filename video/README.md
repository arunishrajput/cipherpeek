# CipherPeek: the 3-minute explainer video

A narrated motion-graphics video (1920×1080, 30 fps, about 3:00) for first-time viewers. It
explains the idea (website fingerprinting), the research it builds on, what we built, and the three
acts with our measured results. It is built with [Remotion](https://www.remotion.dev) (React → video).

It is **not** the 11.8 backup video. That one is a screen recording of the live 3-act demo
(DEMO_RUNBOOK §7, fallback rung D).

## Honest numbers

Nothing in the video is typed in by hand:

- `scripts/extract.py` reads every number from `results/**.json` (by JSON pointer) into
  `src/data/results.json`. Each value keeps its source file and its LIVE / SIMULATED label, and the
  video shows that source under the number.
- The narration (`narration/script.template.json`) has placeholders that the script fills from the
  same values (`narration/script.json`). It also asserts the claims made in words: "every single
  time" needs a top-1 of exactly 1.0, "our simulator predicted pure chance" needs the simulated
  within-set accuracy to equal 1/K, and so on.
- The packet visuals are real traces from `data/traces/` (`src/data/traces.json`). They hold only
  `(t, direction, length)`, the observer's view. The Mode 2 loads shown share one template: that is
  the selection rule, and it is written into the file.
- Citations are copied from `docs/RESEARCH.md`.

If a result changes, re-run `extract.py`. If a narrated number changes, the narration must be
regenerated, because the audio says the old number.

## Audio

| What | Source |
|---|---|
| Narration | ElevenLabs, voice "Rishab – Warm Documentary Narrator" (`MTqBov4zzTaS7e2ZO6wS`), model `eleven_v4`, one clip per scene: `public/voiceover/s*.mp3`. Word timestamps from ElevenLabs are in `src/data/words.json`; every animation beat and caption is keyed to them. |
| Music | ElevenLabs Music `eleven_music_v2_5`, instrumental, 192 s: `public/music/bed.mp3`. The prompt and parameters are in `narration/music.json`. |
| SFX | The Remotion sound set (remotion.media), fetched by `scripts/assets.sh`. |

`scripts/audio.sh` normalises each narration clip to −16 LUFS and speeds it up 5 % with a
pitch-preserving filter (`TEMPO` in `src/timeline.ts`) so the cut fits 3:00. It also time-stretches
the music so its own fade-out ends with the video. The music ducks under speech (`src/Soundtrack.tsx`).

## Rebuild

```bash
cd video
npm ci
./scripts/assets.sh                              # fonts, dashboard screenshots, sfx → public/
(cd .. && uv run python video/scripts/extract.py)  # numbers + traces + narration text (needs data/)
./scripts/audio.sh                               # derived audio → public/
npx remotion studio                              # preview
npx remotion render CipherPeekDemo out/cipherpeek-demo.mp4 --codec=h264 --crf=17 --audio-bitrate=320k
./scripts/master.sh out/cipherpeek-demo.mp4 out/CipherPeek-Demo-3min.mp4   # audio to -14 LUFS / -1.5 dBTP
```

`CipherPeekDemoNoCaptions` renders the same video without burned-in captions.

## Layout

- `src/timeline.ts`: scene order and timing, built from the narration lengths.
- `src/scenes/`: one file per scene (S1 hook … S9 close, plus the title sting).
- `src/components/`: the packet-trace renderer (`TraceBars`), captions, HUD, scene wipes, UI parts.
- `src/lib/beats.ts`: `beat("53")` gives the frame where the narrator starts saying "53".
