---
name: remotion-smooth-playback
description: >-
  Keep Remotion Studio / Player preview from flashing black (≈1s) at cuts and from
  stuttering audio. Use whenever writing or editing any composition that sequences
  video/audio/image clips back-to-back (reels, vlogs, jump cuts, b-roll montages),
  or when the user reports black frames, gaps, or choppy playback in preview.
---

# Smooth preview playback in Remotion

Source: https://www.remotion.dev/docs/player/playback-issues

A cut shows black in preview when the next `<Sequence>`'s media only starts loading
on the frame it appears. The render (`remotion render`) is never affected — this is
a preview-only problem, but it makes reviewing in Studio painful, so always apply it.

## Rules (apply to every composition you write or touch)

1. **Premount every media `<Sequence>`** so the next clip is mounted (invisible)
   and already loaded/seeked before its first frame:
   ```jsx
   <Sequence from={shot.startF} durationInFrames={shot.durF} premountFor={FPS}>
     <OffthreadVideo ... pauseWhenBuffering />
   </Sequence>
   ```
   `premountFor={FPS}` (1s) is enough for short-form clips. Don't go much higher on
   reels with dozens of shots — every premounted sequence holds a decoder/memory.

2. **Buffer-aware media** — preview pauses for a moment instead of showing black:
   - `<OffthreadVideo>`, `<Html5Video>`, `<Html5Audio>`/`<Audio>` (from `remotion`):
     add `pauseWhenBuffering`.
   - `<Img>`: add `pauseWhenLoading`.
   - `<Video>` / `<Audio>` from `@remotion/media` already use the buffer state by
     default (no prop needed) — an option when the source is a web-friendly mp4/webm.

3. **Don't `prefetch()`** media that a mounted Player/Studio composition already
   loads, and don't over-premount — both just burn resources.

4. **Source files**: keep preview assets web-friendly (H.264 SDR, `+faststart`, not
   HEVC/HDR straight off an iPhone). Heavy HEVC/HLG sources seek slowly and are the
   other big cause of black frames at cuts. On macOS:
   `avconvert -s in.MOV -o out.mov -p Preset1920x1080` (tone-maps HDR → SDR;
   `PresetHighestQuality` leaves iPhone Dolby Vision clips HDR).
   Also: **short GOP + `+faststart`, 30fps**. A long GOP (ffmpeg's default
   keyint 250, or a single keyframe in a short clip) means every seek into a
   cut decodes seconds of frames; `moov` at the end means the browser must
   fetch the file's tail before it can play; 60fps 15-20 Mbps phone clips
   (worse at `speed` > 1) double the decode work for nothing in a 30fps reel.
   `tools/video/prep_media.sh <src_dir> <media_dir>` does all of
   it (numbering, tone-map, 1080w / 30fps / keyframe every 0.5s / faststart,
   photos capped at 2560px); `--normalize <media_dir>` fixes an existing set.

## Debugging

- Player: `<Player ... logLevel="trace" />` logs mounting, loading, seeking, buffering.
- `prefetch(src, { logLevel: "trace" })` for prefetch calls.
- Turn trace logging off afterwards (it slows playback).
- Bug reports need Remotion ≥ 4.0.302 + the rules above applied + the trace logs.
