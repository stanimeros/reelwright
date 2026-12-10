// Layout pieces for 1080×1920 reels.
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { CLAMP } from "./motion";

export const REEL = { W: 1080, H: 1920, FPS: 30 };
// Platform UI covers parts of the frame (published safe-zone guides, 2025-26):
// IG Reels top 250 / bottom 380 / right rail 140; TikTok top 220 / bottom 480 /
// right 140 / left 60; Meta Reels ads (tightest) top 269 / bottom 672 / sides 65.
// SAFE = the strictest of them; exact per-platform zones live in
// tools/video/check_export.py (ZONES) — run it on stills and exports.
export const SAFE = { top: 269, bottom: 672, side: 65, rightRail: 140 };

// Two stacked halves; `flip` swaps them. Renders a seam line between.
export function Split({ top, bottom, flip = false, seam = "#FFD000", ratio = 0.5 }) {
  const h = REEL.H * ratio;
  const box = (y, hh) => ({ position: "absolute", left: 0, top: y, width: REEL.W, height: hh, overflow: "hidden" });
  const [a, b] = flip ? [bottom, top] : [top, bottom];
  return (
    <AbsoluteFill style={{ background: "#000" }}>
      <div style={box(0, h)}>{a}</div>
      <div style={box(h, REEL.H - h)}>{b}</div>
      {seam && <div style={{ position: "absolute", left: 0, right: 0, top: h - 3, height: 6, background: seam, boxShadow: `0 0 24px ${seam}88` }} />}
    </AbsoluteFill>
  );
}

// Black fade over the last `durF` frames (and optional fade-in).
export function FadeOut({ total, durF = 12, inF = 0 }) {
  const frame = useCurrentFrame();
  const out = interpolate(frame, [total - durF, total - 1], [0, 1], CLAMP);
  const inn = inF ? interpolate(frame, [0, inF], [1, 0], CLAMP) : 0;
  const o = Math.max(out, inn);
  return o > 0 ? <AbsoluteFill style={{ background: "#000", opacity: o, pointerEvents: "none" }} /> : null;
}

// Short flash/zoom transition at a cut (place it in a Sequence at the cut frame).
export function Flash({ durF = 6, color = "#fff", max = 0.6 }) {
  const frame = useCurrentFrame();
  const o = interpolate(frame, [0, 1, durF], [0, max, 0], CLAMP);
  return <AbsoluteFill style={{ background: color, opacity: o, pointerEvents: "none" }} />;
}

// Fit a fixed-size design (e.g. a 1080×960 panel built for the full half) into
// a smaller box, scaled uniformly and centered horizontally — the cheap way to
// pull existing content out of a platform UI zone without redesigning it.
//   <FitInto box={{ x: 0, y: SAFE.top, w: 1080, h: 960 - SAFE.top }} design={{ w: 1080, h: 960 }}>…</FitInto>
// Coordinates are relative to the parent; anchor "top" | "center" | "bottom".
export function FitInto({ box, design, anchor = "top", children }) {
  const s = Math.min(box.w / design.w, box.h / design.h);
  const left = box.x + (box.w - design.w * s) / 2;
  const slack = box.h - design.h * s;
  const top = box.y + (anchor === "top" ? 0 : anchor === "bottom" ? slack : slack / 2);
  return (
    <div style={{ position: "absolute", left, top, width: design.w, height: design.h, transform: `scale(${s})`, transformOrigin: "0 0" }}>
      {children}
    </div>
  );
}

// BlurPatch — hide a notification, a face, a logo or a number on the footage behind it,
// through a FEATHERED mask so no rectangle shows (better than re-cropping, which can cut
// the real headline). Put it right after the footage, before text. Composition px. Make the
// patch ~15% bigger than what it hides: `feather` (fraction of each side) fades its edges.
//   <BlurPatch x={700} y={120} w={340} h={130} />                   // soft rectangle, whole clip
//   <BlurPatch x={380} y={300} w={320} h={320} round />             // soft ellipse (a face)
//   <BlurPatch x={0} y={0} w={1080} h={700} band="top" blur={18} />  // graduated: full blur at
//        the top fading to sharp — hides distant faces/screens, reads as depth of field
//   from / durF (frames) limit it in time; fadeF eases it in/out.
export function BlurPatch({ x, y, w, h, blur = 28, feather = 0.15, band, round = false, from = 0, durF, fadeF = 0, radius = 0 }) {
  const frame = useCurrentFrame();
  const end = durF != null ? from + durF : Infinity;
  if (frame < from || frame >= end) return null;
  const o = fadeF > 0
    ? Math.min(interpolate(frame, [from, from + fadeF], [0, 1], CLAMP), durF != null ? interpolate(frame, [end - fadeF, end], [1, 0], CLAMP) : 1)
    : 1;
  const f = Math.round(Math.min(0.45, Math.max(0, feather)) * 100);
  const edge = (dir) => `linear-gradient(${dir}, transparent 0%, #000 ${f}%, #000 ${100 - f}%, transparent 100%)`;
  const mask = band
    ? `linear-gradient(${{ top: "to bottom", bottom: "to top", left: "to right", right: "to left" }[band]}, #000 0%, #000 ${100 - 2 * f}%, transparent 100%)`
    : round
      ? `radial-gradient(closest-side, #000 ${100 - 2 * f}%, transparent 100%)`
      : `${edge("to right")}, ${edge("to bottom")}`; // soft rectangle: both edge fades intersected
  return (
    <div
      style={{
        position: "absolute", left: x, top: y, width: w, height: h, opacity: o, borderRadius: radius,
        backdropFilter: `blur(${blur}px)`, WebkitBackdropFilter: `blur(${blur}px)`,
        maskImage: mask, WebkitMaskImage: mask, pointerEvents: "none",
        ...(band || round ? {} : { maskComposite: "intersect", WebkitMaskComposite: "source-in" }),
      }}
    />
  );
}
