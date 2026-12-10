// Audio: one-shot sound effects and a background music bed.
import { Audio, Sequence, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Audio as MediaAudio } from "@remotion/media";
import { CLAMP } from "./motion";
import { SFX_LUFS } from "./sfx_levels";
import { soundDb, soundSrc } from "./sounds";

// Loudest moment (peak momentary LUFS) of a raw talking take — median of 27 takes,
// 2026-10-26. <Sfx db> levels are relative to it.
export const VOICE_LUFS = -18;
export const SFX_DB = -12; // sfxVolume() default

// volume multiplier that puts a library sound's loudest moment `db` dB from the voice
export function sfxVolume(src, db = SFX_DB) {
  const lufs = SFX_LUFS[src];
  if (lufs == null) {
    console.warn(`[Sfx] ${src} not measured — run tools/video/sfx_levels.py; using volume 0.2`);
    return 0.2;
  }
  return Math.min(1, 10 ** ((VOICE_LUFS + db - lufs) / 20));
}

// <Sfx src="ding" at={frame} /> — `src` is a catalogue name (kit sounds.js: pick by meaning;
// its default db applies) or a "library/sounds/x.mp3" path.
// <Sfx src="library/sounds/x.mp3" at={frame} db={-10} /> — plays once from `at`, its loudest
// moment `db` dB relative to the voice (levels measured by tools/video/sfx_levels.py — the
// library files differ by ~26 dB, so never a raw `volume`). Guide: hook whoosh −9, impact −7,
// swell −9, pops −16…−20. `volume` (raw multiplier) only for files outside the library.
// `from` (s) starts inside the file and `durF` cuts it, e.g. one burst of a long typing recording.
export function Sfx({ src: name, at = 0, db: dbProp, volume: rawVolume, durF, from = 0 }) {
  const { fps } = useVideoConfig();
  const src = soundSrc(name);
  if (!src) return null;
  const db = dbProp ?? soundDb(name);
  // neither given → the old fixed 0.25, so reels made before dB levels sound unchanged
  const volume = rawVolume ?? (db != null ? sfxVolume(src, db) : 0.25);
  return (
    // premounted a second ahead + @remotion/media (Web Audio): an HTML <audio> that only starts loading on
    // its frame made Studio pause to buffer (an fps drop at every sound) and re-sync (the sound twice);
    // a short effect must never stall playback, so no pauseWhenBuffering either. Renders were never affected.
    <Sequence from={Math.max(0, Math.round(at))} durationInFrames={durF ?? 3 * fps} premountFor={fps} layout="none">
      <MediaAudio src={staticFile(src)} volume={volume} trimBefore={Math.round(from * fps)} />
    </Sequence>
  );
}

// Music bed: starts the track at `startAt` s (music_beats.py "loudest"/drop),
// fades in over fadeInF and out over the last fadeOutF frames of `total`.
// For montages where the song IS the edit; reels get their bed from render.py after the render.
// duckUnder: [[startF, endF], ...] ranges where the bed dips to duckTo (voice).
export function Music({ src, total, volume = 0.1, startAt = 0, fadeInF = 0, fadeOutF = 12, muted, duckUnder = [], duckTo = 0.4 }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!src || muted) return null;
  const fade = Math.min(
    fadeInF ? interpolate(frame, [0, fadeInF], [0, 1], CLAMP) : 1,
    interpolate(frame, [total - fadeOutF, total - 1], [1, 0], CLAMP),
  );
  const ducked = duckUnder.some(([a, b]) => frame >= a && frame < b) ? duckTo : 1;
  return <Audio src={staticFile(src)} startFrom={Math.round(startAt * fps)} volume={volume * fade * ducked} loop pauseWhenBuffering />;
}

// Voice-over: audio-only takes on the timeline (a VO read, no picture).
// clips = [{ src, from, to, at, volume? }] — src/from/to as in takes.js
// (make_takes.py; verify with check_cuts.py), at = composition frame where the
// take starts playing. Same frame rounding as ShotTrack (startFrom = from·fps).
//   <VoiceTrack dir={MEDIA} clips={[{ ...TAKES.VO1, at: 0 }, { ...TAKES.C1, at: 830 }]} />
export function VoiceTrack({ clips, dir, volume = 1 }) {
  const { fps } = useVideoConfig();
  return (
    <>
      {clips.map((c, i) => {
        const path = dir ? `${dir}/${c.src}` : c.src;
        return (
          <Sequence key={i} from={Math.round(c.at)} durationInFrames={Math.round((c.to - c.from) * fps)} premountFor={fps} layout="none">
            <Audio src={staticFile(/\.\w+$/.test(path) ? path : `${path}.mov`)} startFrom={Math.round(c.from * fps)} volume={c.volume ?? volume} pauseWhenBuffering />
          </Sequence>
        );
      })}
    </>
  );
}
