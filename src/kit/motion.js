// Motion helpers: springs, clamped interpolation, beat pulses.
import { interpolate, spring } from "remotion";

export const CLAMP = { extrapolateLeft: "clamp", extrapolateRight: "clamp" };
export const SPRINGS = {
  pop: { damping: 13, stiffness: 170, mass: 0.7 }, // snappy entrance with a small overshoot
  soft: { damping: 20, stiffness: 90 }, // calm slide/fade
  bounce: { damping: 8, stiffness: 200, mass: 0.6 },
};

// 0 → 1 spring starting at frame `delay`.
export const sp = (frame, fps, delay = 0, config = SPRINGS.pop) => spring({ frame: frame - delay, fps, config });

// interpolate(frame, [a, b], [from, to]) with clamping on both sides.
export const lerp = (frame, a, b, from, to) => interpolate(frame, [a, b], [from, to], CLAMP);

// Source time (s) of the media at composition `frame` for a shot that starts
// at `from` seconds and plays at `speed`.
export const srcTime = (frame, fps, from = 0, speed = 1) => from + (frame / fps) * speed;

// 1 on a beat, decaying to 0 over `decayF` frames — scale/brightness punches
// synced to music_beats.py's beat_frames (or downbeats * fps).
export function beatPulse(frame, beatFrames, decayF = 8) {
  let last = -Infinity;
  for (const b of beatFrames) {
    if (b > frame) break;
    last = b;
  }
  const d = frame - last;
  return d >= 0 && d < decayF ? 1 - d / decayF : 0;
}

// Snap a frame to the nearest beat (for placing cuts / hits in code).
export function nearestBeat(frame, beatFrames) {
  let best = frame;
  let dist = Infinity;
  for (const b of beatFrames) {
    const d = Math.abs(b - frame);
    if (d < dist) {
      dist = d;
      best = b;
    }
  }
  return best;
}
