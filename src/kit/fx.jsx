// FX for talking footage: a camera that zooms on the FACE (punch-ins on
// spoken words, punch at every jump cut, slow drifts) plus edit effects. The
// look effects are Remotion's official WebGL shaders (@remotion/effects:
// light leak, zoom blur, chromatic aberration, shine, glow, TV glitch) applied
// to the footage itself — inside TalkCamera the kit Shot renders
// @remotion/media <Video>, which takes `effects`. Every fx should land on a
// word AND a sound (each item may carry an sfx; makeCutawayReel plays it on
// the same frame).
//
//   <TalkCamera shots={shots} faces={{ CH1: [602, 934] }} punch={1.08}
//               keys={[{ f: 120, s: 1.22, ease: 0 }]}              // snap-zoom to 1.22 at frame 120
//               fx={[{ f: 0, kind: "zoomIn" }, { f: 148, kind: "leak", seed: 3 }]}>
//     <ShotTrack shots={shots} dir={MEDIA} />
//   </TalkCamera>
//   <FxOverlays fx={fx} />          // flash items, over the footage, under text
//
// keys: { f, s, ease } — from frame f the zoom moves to s over `ease` frames
//   (0 = snap cut; ~60–90 = a slow drift). Zoom state resets to 1 at every take
//   change. No rotation anywhere (user's rule).
// punch: extra scale on every 2nd shot (a take or a pause-cut part), so a jump
//   cut reads as a deliberate camera change instead of a glitch.
// faces: code → [x, y] composition px (grade_footage.py writes them into grade.js);
//   zooms and zoom blurs center on that point.
//
// fx kinds — camera moves:
//   zoomIn  {durF 9,  amt 0.25, blur 40}  starts tight + radial zoom blur, snaps sharp
//   zoomOut {durF 18, amt 0.22}           starts tight on the face, eases back wide
//   shake   {durF 10, amp 16}             decaying camera shake (no rotation)
//   whip    {durF 6,  amp 22, dir}        sideways slide + zoom-blur streak
//   bounce  {durF 14, amp 0.06}           elastic scale pop
// fx kinds — WebGL looks (@remotion/effects), strength rises then decays:
//   leak    {durF 24, amt 0.12, seed 0, hue 0}  film light leak from the edges: amt = how far it
//                                         reaches in (0.5 = whole frame — far too much over a face)
//   rgb     {durF 8,  amp 14}             chromatic aberration (0–100)
//   zblur   {durF 8,  amt 60}             radial zoom blur on the face (0–200)
//   shine   {durF 18, angle 30}           a light sweep across the frame
//   glow    {durF 14, amp 1.2}            bloom on the bright parts
// overlay: flash {durF 6, color, max 0.55} · sound only: sound (sfx + sfxFrom)
import { AbsoluteFill, Sequence, useCurrentFrame } from "remotion";
import { chromaticAberration } from "@remotion/effects/chromatic-aberration";
import { glow } from "@remotion/effects/glow";
import { lightLeak } from "@remotion/effects/light-leak";
import { shine } from "@remotion/effects/shine";
import { zoomBlur } from "@remotion/effects/zoom-blur";
import { EASE_SMOOTH } from "./camera";
import { FootageFxContext } from "./media";
import { lerp } from "./motion";

const MOVE_FX = new Set(["zoomIn", "zoomOut", "shake", "whip", "bounce"]);
// (tvSignalOff is not here on purpose: it draws TV colour bars, not a glitch)
const LOOK_FX = new Set(["leak", "rgb", "zblur", "shine", "glow"]);
export const OVERLAY_FX = new Set(["flash"]);
const FX_DUR = { zoomIn: 9, zoomOut: 18, shake: 10, whip: 6, bounce: 14, leak: 24, rgb: 8, zblur: 8, shine: 18, glow: 14 };
export const durOf = (e) => e.durF ?? FX_DUR[e.kind] ?? 10;

// 1 → 0 over [f, f + durF]
const decay = (frame, f, durF) => (frame < f || frame >= f + durF ? 0 : 1 - (frame - f) / durF);
// 0 → 1 over [f, f + durF] (progress)
const prog = (frame, f, durF) => (frame < f || frame >= f + durF ? -1 : (frame - f) / durF);
// cheap deterministic wobble
const wob = (t, seed) => Math.sin(t * 2.3 + seed) * 0.6 + Math.sin(t * 5.1 + seed * 1.7) * 0.4;

function zoomAt(frame, shot, keys) {
  const takeStart = shot.takeStartF ?? shot.startF;
  let s = 1;
  for (const k of keys) {
    if (k.f > frame) break;
    if (k.f < takeStart) continue;
    const ease = k.ease ?? 8;
    const t = ease <= 0 ? 1 : EASE_SMOOTH(Math.min(1, (frame - k.f) / ease));
    s = s + ((k.s ?? s) - s) * t;
  }
  return s;
}

const shotAt = (shots, frame) => shots[Math.max(0, shots.findIndex((s) => frame >= s.startF && frame < s.startF + s.durF))] ?? shots[0];
const uv = (face) => [Math.min(1, Math.max(0, face[0] / 1080)), Math.min(1, Math.max(0, face[1] / 1920))];

// The WebGL effects active at composition frame `frame` (empty = none).
function looksAt(frame, fx, face) {
  const out = [];
  for (const e of fx) {
    const p = prog(frame, e.f, durOf(e));
    if (p < 0) continue;
    const up = Math.sin(Math.PI * p); // rises then falls
    const d = 1 - p; // decays from the hit
    if (e.kind === "zoomIn") out.push(zoomBlur({ amount: (e.blur ?? 40) * d * d, center: uv(face) }));
    else if (e.kind === "whip") out.push(zoomBlur({ amount: (e.amp ?? 22) * 2 * d * d, center: [e.dir === -1 ? 1 : 0, 0.5] }));
    else if (e.kind === "zblur") out.push(zoomBlur({ amount: (e.amt ?? 60) * d, center: uv(face) }));
    else if (e.kind === "rgb") out.push(chromaticAberration({ amount: (e.amp ?? 14) * d, angle: e.angle ?? 0 }));
    else if (e.kind === "glow") out.push(glow({ intensity: (e.amp ?? 1.2) * up, radius: e.radius ?? 30, threshold: e.threshold ?? 0.6 }));
    else if (e.kind === "shine") out.push(shine({ progress: p, angle: e.angle ?? 30 }));
  }
  // light leaks last: they light the already-processed picture
  for (const e of fx) {
    const p = prog(frame, e.f, durOf(e));
    // lightLeak: progress 0 → 0.5 reveals (0.5 = full frame), so stay below and go back
    if (e.kind === "leak" && p >= 0) out.push(lightLeak({ seed: e.seed ?? 0, hueShift: e.hue ?? 0, progress: (e.amt ?? 0.12) * Math.sin(Math.PI * p) }));
  }
  return out;
}

export function TalkCamera({ shots, keys = [], fx = [], faces = {}, punch = 1, defaultFace = [540, 820], children }) {
  const frame = useCurrentFrame();
  const sorted = [...keys].sort((a, b) => a.f - b.f);
  const i = shots.indexOf(shotAt(shots, frame));
  const shot = shots[i] ?? shots[0];
  const face = faces[shot.code] ?? defaultFace;
  let s = (i % 2 ? punch : 1) * zoomAt(frame, shot, sorted);
  let x = 0, y = 0;
  for (const e of fx) {
    if (!MOVE_FX.has(e.kind)) continue;
    const durF = durOf(e);
    const d = decay(frame, e.f, durF);
    if (!d) continue;
    const t = frame - e.f;
    if (e.kind === "zoomIn") s *= 1 + (e.amt ?? 0.25) * d * d;
    else if (e.kind === "zoomOut") s *= 1 + (e.amt ?? 0.22) * EASE_SMOOTH(d);
    else if (e.kind === "bounce") s *= 1 + (e.amp ?? 0.06) * Math.sin((t / durF) * Math.PI * 2.5) * d;
    else if (e.kind === "shake") {
      const a = (e.amp ?? 16) * d;
      x += wob(t, 1) * a;
      y += wob(t, 4) * a * 0.7;
    } else if (e.kind === "whip") x += (e.dir ?? 1) * (e.amp ?? 22) * 6 * d * d;
  }
  // effects are looked up per shot frame (Shot passes its composition frame)
  const looks = fx.filter((e) => LOOK_FX.has(e.kind) || e.kind === "zoomIn" || e.kind === "whip");
  const fxAt = (f) => looksAt(f, looks, faces[shotAt(shots, f).code] ?? defaultFace);
  return (
    <FootageFxContext.Provider value={fxAt}>
      <AbsoluteFill style={{ overflow: "hidden" }}>
        {/* zoomed / shaken: the picture is scaled so it always covers the frame */}
        <AbsoluteFill style={{ transformOrigin: `${face[0]}px ${face[1]}px`, transform: `translate(${x}px, ${y}px) scale(${Math.max(1, s) + (Math.abs(x) + Math.abs(y)) / 900})` }}>
          {children}
        </AbsoluteFill>
      </AbsoluteFill>
    </FootageFxContext.Provider>
  );
}

// Flash items of an fx list, each in its own Sequence.
export function FxOverlays({ fx = [] }) {
  return (
    <>
      {fx.filter((e) => OVERLAY_FX.has(e.kind)).map((e, i) => (
        <Sequence key={i} from={Math.max(0, e.f)} durationInFrames={durOf(e) || 6} layout="none">
          <FlashFx durF={e.durF ?? 6} color={e.color} max={e.max} />
        </Sequence>
      ))}
    </>
  );
}

function FlashFx({ durF, color = "#fff", max = 0.55 }) {
  const f = useCurrentFrame();
  return <AbsoluteFill style={{ background: color, opacity: lerp(f, 0, 1, 0, max) * lerp(f, 1, durF, 1, 0), pointerEvents: "none" }} />;
}
