// Camera: keyframed push-ins, pans and 3D tilts for a "product presentation"
// look (phone mockups, cards, screenshots) — gentle ease-in-out between
// keyframes (keep moves ≥ ~25 frames apart and few per scene: short hops read as jerks), perspective 3D, an idle sway so a held shot never freezes.
//
//   const cam = cameraAt(frame, [
//     { f: 0, s: 0.9, y: 500, ry: -28, o: 0 },        // swivel in from below
//     { f: 18, s: 1, ry: 0, o: 1 },
//     { f: 40, s: 1.45, ...focus([540, 1480], 1.45) }, // push in on the input bar
//     { f: 80, s: 1 },                                 // pull back
//   ]);
//   <Camera cam={cam}><Phone>…</Phone></Camera>
//   <Camera cam={cam} sway={0}><Background /><Scene /></Camera>   // one camera over the whole picture (preferred)
//   <Camera cam={cam} depth={0.3} overscan={0.12}><Background /></Camera>   // or a parallax layer
//
// Keys: f (frame), s (scale), x / y (px translation), rx / ry / rz (deg), o (opacity),
// plus any number you want to animate along (e.g. a title fade). A key only
// lists what changes; missing values carry over from the previous key.
// focus([px, py], s, [tx, ty]) = the x/y that put canvas point [px, py] (as laid
// out at rest) at [tx, ty] when scaled by s around `center` (default the frame centre).
import { Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

export const EASE_APPLE = Easing.bezier(0.65, 0, 0.35, 1); // slow in, slow out, quick middle
export const EASE_SMOOTH = Easing.bezier(0.45, 0, 0.55, 1); // gentle in/out — default for camera moves
const DEFAULTS = { s: 1, x: 0, y: 0, rx: 0, ry: 0, rz: 0, o: 1 };

/** Values of every key property at `frame` (eased between keys, held before the first / after the last). */
export function cameraAt(frame, keys, ease = EASE_SMOOTH) {
  const filled = [];
  let acc = { ...DEFAULTS };
  for (const k of keys) {
    acc = { ...acc, ...k };
    filled.push(acc);
  }
  if (frame <= filled[0].f) return filled[0];
  for (let i = 1; i < filled.length; i++) {
    const a = filled[i - 1], b = filled[i];
    if (frame <= b.f) {
      const t = ease(interpolate(frame, [a.f, b.f], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }));
      const out = { f: frame };
      for (const key of Object.keys(b)) if (key !== "f") out[key] = (a[key] ?? b[key]) + (b[key] - (a[key] ?? b[key])) * t;
      return out;
    }
  }
  return filled[filled.length - 1];
}

/** Translation that brings canvas point `p` to `target` at scale `s` (scaled around `center`).
 *  keep = { rect: [x, y, w, h], area: [x0, y0, x1, y1], cover: [w, h] }: never push that rect (e.g. the
 *  phone + title at rest) out of `area` (default: the 1080×1920 frame minus `margin`, 40), and with
 *  `cover` never pan so far that a world layer of that size stops filling the frame (camera over a
 *  whole scene: no background edge ever shows). The move stops at the limit. */
export function focus(p, s, target = [540, 960], center = [540, 960], keep) {
  const t = [target[0] - (center[0] + s * (p[0] - center[0])), target[1] - (center[1] + s * (p[1] - center[1]))];
  if (keep) {
    const { rect, margin = 40, cover } = keep;
    const area = keep.area ?? [margin, margin, 1080 - margin, 1920 - margin];
    for (const i of [0, 1]) {
      let min = -Infinity, max = Infinity;
      if (rect) {
        const lo = center[i] + s * (rect[i] - center[i]); // scaled rect edges before translation
        const hi = center[i] + s * (rect[i] + rect[i + 2] - center[i]);
        [min, max] = [area[i] - lo, area[i + 2] - hi];
        if (min > max) min = max = (min + max) / 2;
      }
      if (cover) { // the whole world layer (cover = its size, e.g. [1080, 1920]) must still fill the frame
        const cMin = (cover[i] - center[i]) * (1 - s), cMax = center[i] * (s - 1);
        [min, max] = [Math.max(min, cMin), Math.min(max, cMax)];
        if (min > max) min = max = (cMin + cMax) / 2;
      }
      t[i] = Math.min(max, Math.max(min, t[i]));
    }
  }
  return { x: t[0], y: t[1] };
}

/** Blend two cameraAt() results (t 0 → a, 1 → b), e.g. across a crossfade between two scenes' cameras. */
export function blendCams(a, b, t) {
  const k = EASE_SMOOTH(Math.min(1, Math.max(0, t)));
  const out = {};
  for (const key of Object.keys(DEFAULTS)) out[key] = (a[key] ?? DEFAULTS[key]) + ((b[key] ?? DEFAULTS[key]) - (a[key] ?? DEFAULTS[key])) * k;
  return out;
}

/** Applies a cameraAt() result to its children (full-frame layer). `sway` = idle drift in degrees.
 *  depth < 1 = a layer further back (background): it follows the move at that fraction — parallax, so
 *  it reads as the camera moving, not just the object — ignores the key's opacity, and `overscan`
 *  (e.g. 0.12) enlarges it so the edges never show. */
export function Camera({ cam, depth = 1, overscan = 0, perspective = 2600, center = [540, 960], sway = 1.2, children, style }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const ry = (cam.ry + Math.sin(t * 0.9) * sway) * depth;
  const rx = (cam.rx + Math.sin(t * 0.7 + 1) * sway * 0.6) * depth;
  const s = (1 + (cam.s - 1) * depth) * (1 + overscan);
  return (
    <div style={{ position: "absolute", inset: 0, perspective, perspectiveOrigin: `${center[0]}px ${center[1]}px`, ...style }}>
      <div style={{ position: "absolute", inset: 0, opacity: depth < 1 ? 1 : cam.o, transformOrigin: `${center[0]}px ${center[1]}px`,
        transform: `translate(${cam.x * depth}px, ${cam.y * depth}px) scale(${s}) rotateX(${rx}deg) rotateY(${ry}deg) rotateZ(${cam.rz * depth}deg)` }}>
        {children}
      </div>
    </div>
  );
}
