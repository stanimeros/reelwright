// ClipCloud — a "look back" shot in real 3D: one locked-off scene (the stage) sits far away in the dark, clips hang scattered in the
// space in front of it, tilted and floating; the camera flies in with a slight sway, near clips rush past out of focus, far ones
// grow out of the dark, and the stage is left alone, full frame. (Year recap, "everything that led here", a portfolio.)
//
//   <ClipCloud tiles={TILES} dir="c/clips/X/media/tiles" flySec={14.6} stage={<Shot shot={DESK} />}>{title}</ClipCloud>
//   TILES = [{ src: "bali", x: -390, y: -520, w: 180, z: 0.8, aspect: 9 / 16 }]
//     x, y   centre of the tile at frame 0, px from the centre of the frame      w  its width at frame 0, px
//     z      distance from the camera at frame 0; the flight is 1 long. 0.25–0.5 = foreground (big, soft, gone in seconds),
//            0.6–1 = middle, 1.1–1.6 = far (small, dim, still there near the end). SPREAD them: tiles at one distance look like a flat
//            collage being zoomed. Far tiles belong near the middle: they only drift out late
//     ry, rx, rz  tilt in degrees (default: a random one that faces the middle)     from  source second it starts at (default 0)
//   stageFrom  size of the stage at frame 0 (0.5 = half; it ends at exactly 1, so footage is never enlarged, tilted or moved)
//   sway / float / dust  camera sideways move px, hover amount (1 = normal), number of specks; 0 turns each off
//   children   drawn on the stage, behind the clips. useCloudCamera(flySec) → 0…1, cloudStageScale(c, stageFrom): for a title that grows with it
// Clips: tools/video/make_tiles.py (small, muted, long enough), then make_proxies.py <tiles dir> --width 240 for a smooth preview.
// [ClipCloud] warning = a tile still in the picture when the flight ends: bring it closer (z) or further from the middle.
import { useMemo } from "react";
import { AbsoluteFill, OffthreadVideo, Sequence, random, useCurrentFrame, useVideoConfig } from "remotion";
import { previewSrc } from "./media";

const LENS = 1150; // px: perspective of the tilted tiles (smaller = wider lens, stronger foreshortening)
const NEAR = 0.045; // a tile closer than this has passed the camera
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const smooth = (a, b, v) => { const t = clamp((v - a) / (b - a)); return t * t * (3 - 2 * t); };
const rnd = (seed, a, b) => a + (b - a) * random(seed);

// Half linear, half sine: starts moving at once, settles softly.
const fly = (u) => { const t = clamp(u); return 0.5 * t + 0.25 * (1 - Math.cos(Math.PI * t)); };
export const useCloudCamera = (flySec) => fly(useCurrentFrame() / (useVideoConfig().fps * flySec));
export const cloudStageScale = (c, stageFrom = 0.5) => stageFrom / (1 - c * (1 - stageFrom));

// Sideways camera drift, looking at the stage all the time (so the stage stays put and everything else shifts by its distance).
const camera = (t, flySec, sway) => {
  const c = fly(t / flySec), k = sway * (1 - smooth(0.75, 1, c));
  return { c, mx: k * Math.sin(t * 0.62 + 0.5), my: k * 0.55 * Math.sin(t * 0.47 + 2) };
};
const project = (o, cam, stageZ) => {
  const d = o.z - cam.c;
  const s = o.z / Math.max(d, NEAR);
  const par = 1 / Math.max(d, NEAR) - 1 / (stageZ - cam.c);
  return { d, s, x: o.x * s - cam.mx * par, y: o.y * s - cam.my * par };
};

function pose(o, t, cam, stageZ, float) {
  const p = project(o, cam, stageZ);
  const a = rnd(`${o.src}a`, 0, 6.28), w = rnd(`${o.src}w`, 0.7, 1.15);
  const hover = float * o.w * 0.07 * p.s;
  const pass = smooth(0.5, 0.1, p.d); // turns edge-on while it passes the camera
  const side = Math.sign(o.x) || 1;
  return {
    ...p,
    x: p.x + hover * Math.sin(t * w + a), y: p.y + hover * 1.3 * Math.sin(t * w * 0.8 + a * 2),
    ry: o.ry + float * 7 * Math.sin(t * w * 0.7 + a) - side * 22 * pass,
    rx: o.rx + float * 5 * Math.sin(t * w * 0.9 + a * 3),
    rz: o.rz + float * 2.2 * Math.sin(t * w * 0.6 + a * 1.7),
  };
}

const warned = new Set();
function prepare(tiles, W, H, flySec, stageZ, sway, float) {
  return tiles.map((t0) => {
    const r = (k, a, b) => rnd(`${t0.src}${k}`, a, b);
    const side = Math.sign(t0.x) || 1;
    const o = { aspect: 9 / 16, ry: -side * r("ry", 10, 34), rx: (Math.sign(t0.y) || 1) * r("rx", 2, 15), rz: r("rz", -6, 6), ...t0 };
    const h = o.w / o.aspect;
    let end = 0;
    for (let t = 0; t <= flySec + 0.05; t += 0.1) {
      const p = pose(o, t, camera(t, flySec, sway), stageZ, float);
      const m = 1.15; // room for the tilt and the soft edge
      if (p.d > NEAR && Math.abs(p.x) - (o.w * p.s * m) / 2 < W / 2 && Math.abs(p.y) - (h * p.s * m) / 2 < H / 2) end = t + 0.1;
    }
    if (end > flySec && !warned.has(o.src)) { warned.add(o.src); console.warn(`[ClipCloud] ${o.src} is still in the picture when the flight ends`); }
    return { ...o, h, end };
  }).sort((a, b) => b.z - a.z); // nearest on top
}

const focusBlur = (d) => 17 * smooth(0.58, 0.08, d) + 2.2 * smooth(1.05, 1.6, d); // px on screen
const light = (d) => 0.42 + 0.56 * smooth(1.65, 0.7, d) - 0.3 * smooth(0.3, 0.05, d);

// Plain video tags, not @remotion/media: with ~40 clips at once WebCodecs runs out of decoders (EncodingError), in Studio and in renders.
const Clip = ({ src, from }) => (
  <OffthreadVideo src={src} startFrom={from} muted style={{ width: "100%", height: "100%", display: "block", objectFit: "cover" }} />
);

function Tile({ o, dir, t, cam, stageZ, float, fps }) {
  const p = pose(o, t, cam, stageZ, float);
  if (p.d <= NEAR) return null;
  const w = o.w * p.s, h = o.h * p.s, b = focusBlur(p.d);
  const sheen = clamp(50 + p.ry * 1.6 + p.rx, 0, 100); // light sliding over the surface as it turns
  return (
    // sized in screen px and tilted at z = 0 under the shared lens: the same picture as a real 3D card, without scaling a small texture up
    <div style={{ position: "absolute", left: p.x - w / 2, top: p.y - h / 2, width: w, height: h, borderRadius: 7 * p.s, overflow: "hidden",
      transform: `rotateY(${p.ry}deg) rotateX(${p.rx}deg) rotateZ(${p.rz}deg)`, opacity: smooth(NEAR, 0.13, p.d),
      filter: `brightness(${light(p.d).toFixed(3)})${b > 0.25 ? ` blur(${b.toFixed(2)}px)` : ""}`, boxShadow: `0 ${10 * p.s}px ${26 * p.s}px rgba(0,0,0,0.6)` }}>
      <Clip src={previewSrc(`${dir}/${o.src}.mp4`)} from={Math.round((o.from ?? 0) * fps)} />
      <AbsoluteFill style={{ background: `linear-gradient(115deg, transparent ${sheen - 32}%, rgba(255,255,255,0.13) ${sheen}%, transparent ${sheen + 32}%)`,
        boxShadow: `inset 0 0 0 ${Math.max(1, 0.8 * p.s)}px rgba(255,255,255,0.10)`, borderRadius: 7 * p.s }} />
    </div>
  );
}

function Dust({ n, t, cam, stageZ, front }) {
  return Array.from({ length: n }, (_, i) => {
    const o = { x: rnd(`dx${i}`, -620, 620), y: rnd(`dy${i}`, -1050, 1050), z: rnd(`dz${i}`, 0.2, 1.9) };
    const p = project(o, cam, stageZ);
    if (p.d <= NEAR || (p.d < 0.45) !== front) return null;
    const r = (front ? 3 : 2.6) / Math.max(p.d, 0.12), a = 0.6 * smooth(NEAR, 0.2, p.d) * (0.55 + 0.45 * Math.sin(t * rnd(`dw${i}`, 0.6, 1.6) + i));
    return <div key={i} style={{ position: "absolute", left: p.x + 12 * p.s * Math.sin(t * 0.3 + i) - r, top: p.y - 9 * t * rnd(`dv${i}`, 0.2, 1) - r, width: 2 * r, height: 2 * r, borderRadius: "50%",
      background: `radial-gradient(circle, rgba(255,226,186,${a.toFixed(3)}) 0%, rgba(255,226,186,${(a * 0.5).toFixed(3)}) 45%, transparent 100%)` }} />;
  });
}

export function ClipCloud({ tiles, dir, stage, stageFrom = 0.5, flySec = 14.6, bg = "#000", feather = 24, sway = 42, float = 1, dust = 70, children }) {
  const { fps, width: W, height: H } = useVideoConfig();
  const t = useCurrentFrame() / fps;
  const stageZ = 1 / (1 - stageFrom);
  const ready = useMemo(() => prepare(tiles, W, H, flySec, stageZ, sway, float), [tiles, W, H, flySec, stageZ, sway, float]);
  const cam = camera(t, flySec, sway);
  const f = feather * Math.min(1, (1 - cam.c) * 1.6); // soft edges in the dark, gone when the stage fills the frame
  const mask = f > 0.05 ? ["to right", "to bottom"].map((d) => `linear-gradient(${d}, transparent, #000 ${f}%, #000 ${100 - f}%, transparent)`).join(", ") : undefined;
  const origin = { position: "absolute", left: W / 2, top: H / 2, width: 0, height: 0 };
  return (
    <AbsoluteFill style={{ background: bg, overflow: "hidden" }}>
      <AbsoluteFill style={{ transform: `scale(${cloudStageScale(cam.c, stageFrom)})`, maskImage: mask, WebkitMaskImage: mask, maskComposite: "intersect" }}>{stage}</AbsoluteFill>
      {children}
      <div style={origin}><Dust n={dust} t={t} cam={cam} stageZ={stageZ} front={false} /></div>
      <div style={{ ...origin, perspective: LENS, perspectiveOrigin: "0 0" }}>
        {ready.map((o) => (
          <Sequence key={o.src} name={o.src} durationInFrames={Math.max(1, Math.ceil(o.end * fps))} layout="none">
            <Tile o={o} dir={dir} t={t} cam={cam} stageZ={stageZ} float={float} fps={fps} />
          </Sequence>
        ))}
      </div>
      <div style={origin}><Dust n={dust} t={t} cam={cam} stageZ={stageZ} front /></div>
    </AbsoluteFill>
  );
}
