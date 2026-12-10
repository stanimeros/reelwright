// Background motion for motion-graphics scenes — quiet layers that keep a locked-off
// shot alive without moving the camera. All deterministic (seeded), colors are props.
//
//   <GlowOrbs colors={["#aab49f", "#5f6b52"]} />           slow drifting blurred light blobs
//   <DotGrid color="rgba(0,0,0,0.12)" drift={[0, -0.6]} />  dot grid sliding slowly (px/frame)
//   <Dust count={60} color="#f1eee6" />                     floating specks rising, twinkling
//   <Burst at={46} x={540} y={820} color="#aab49f" />        particles exploding from a point on a hit
//   <FlowLines color="190,200,178" />                        flow-field trails (stanimeros.com hero canvas)
//   <Grain opacity={0.06} />                                 film grain over everything
//   <SweepWipe at={292} colors={[sage, ink]} />              skewed bands sweep over a hard cut
//
// `f` = the scene's frame (pass it, or leave it out to use useCurrentFrame()).
import { AbsoluteFill, random, useCurrentFrame } from "remotion";

const useF = (f) => {
  const cur = useCurrentFrame();
  return f ?? cur;
};

/** Big soft light blobs drifting on slow Lissajous paths. */
export function GlowOrbs({ f: fIn, colors = ["#ffffff"], count = 3, size = 900, opacity = 0.35, speed = 1, blur = 160, seed = "orbs", style }) {
  const f = useF(fIn);
  return (
    <AbsoluteFill style={{ overflow: "hidden", pointerEvents: "none", ...style }}>
      {Array.from({ length: count }, (_, i) => {
        const r = (k) => random(`${seed}-${i}-${k}`);
        const cx = 140 + r("x") * 800 + Math.sin(f * 0.012 * speed + r("p") * 6.28) * 220;
        const cy = 300 + r("y") * 1300 + Math.cos(f * 0.009 * speed + r("q") * 6.28) * 260;
        const s = size * (0.7 + r("s") * 0.6);
        return (
          <div key={i} style={{ position: "absolute", left: cx - s / 2, top: cy - s / 2, width: s, height: s, borderRadius: "50%",
            background: `radial-gradient(circle, ${colors[i % colors.length]} 0%, transparent 65%)`, opacity, filter: `blur(${blur}px)` }} />
        );
      })}
    </AbsoluteFill>
  );
}

/** Dot grid (or `lines`) sliding at `drift` px/frame; `fade` vignettes it toward the edges. */
export function DotGrid({ f: fIn, color = "rgba(255,255,255,0.12)", gap = 54, dot = 3, drift = [0, -0.6], lines = false, fade = true, style }) {
  const f = useF(fIn);
  const ox = ((f * drift[0]) % gap + gap) % gap, oy = ((f * drift[1]) % gap + gap) % gap;
  const img = lines
    ? `linear-gradient(${color} 1px, transparent 1px), linear-gradient(90deg, ${color} 1px, transparent 1px)`
    : `radial-gradient(circle, ${color} ${dot / 2}px, transparent ${dot / 2 + 0.5}px)`;
  const mask = fade ? "radial-gradient(ellipse 75% 60% at 50% 50%, #000 30%, transparent 100%)" : undefined;
  return (
    <AbsoluteFill style={{ pointerEvents: "none", backgroundImage: img, backgroundSize: `${gap}px ${gap}px`, backgroundPosition: `${ox}px ${oy}px`,
      WebkitMaskImage: mask, maskImage: mask, ...style }} />
  );
}

/** Floating specks: rise at `speed` px/frame with a sideways wobble, twinkle, wrap around. */
export function Dust({ f: fIn, count = 50, color = "#ffffff", size = [2, 6], speed = 1.2, opacity = 0.6, seed = "dust", style }) {
  const f = useF(fIn);
  return (
    <AbsoluteFill style={{ pointerEvents: "none", ...style }}>
      {Array.from({ length: count }, (_, i) => {
        const r = (k) => random(`${seed}-${i}-${k}`);
        const s = size[0] + r("s") * (size[1] - size[0]);
        const v = speed * (0.4 + r("v") * 0.9) * (s / size[1] + 0.3);
        const y = ((r("y") * 2100 - f * v) % 2100 + 2100) % 2100 - 90;
        const x = r("x") * 1080 + Math.sin(f * 0.04 + r("w") * 6.28) * 18;
        const tw = 0.45 + 0.55 * Math.abs(Math.sin(f * (0.05 + r("t") * 0.08) + r("o") * 6.28));
        return <div key={i} style={{ position: "absolute", left: x, top: y, width: s, height: s, borderRadius: "50%", background: color,
          opacity: opacity * tw, boxShadow: s > 4 ? `0 0 ${s * 2}px ${color}` : undefined }} />;
      })}
    </AbsoluteFill>
  );
}

/** Particle explosion from (x, y) at frame `at`: fast launch, drag, gravity, fade out over `durF`. */
export function Burst({ f: fIn, at = 0, x = 540, y = 960, count = 36, color = "#ffffff", colors, speed = 38, size = [5, 14], gravity = 0.5, durF = 34, ring = 0, seed = "burst", style }) {
  const f = useF(fIn);
  const t = f - at;
  if (t < 0 || t > durF) return null;
  const life = t / durF;
  return (
    <AbsoluteFill style={{ pointerEvents: "none", ...style }}>
      {Array.from({ length: count }, (_, i) => {
        const r = (k) => random(`${seed}-${i}-${k}`);
        const a = (i / count) * Math.PI * 2 + r("a") * 0.6;
        const v = speed * (0.45 + r("v") * 0.75);
        const d = v * (1 - Math.exp(-t / 7)) * 7; // drag: distance saturates
        const px = x + Math.cos(a) * (ring + d), py = y + Math.sin(a) * (ring + d) + gravity * t * t * 0.5;
        const s = (size[0] + r("s") * (size[1] - size[0])) * (1 - life * 0.7);
        const c = colors ? colors[i % colors.length] : color;
        return <div key={i} style={{ position: "absolute", left: px - s / 2, top: py - s / 2, width: s, height: s, borderRadius: r("q") > 0.6 ? 2 : "50%",
          background: c, opacity: Math.min(1, (1 - life) * 1.6), transform: `rotate(${r("r") * 360 + t * 12}deg)` }} />;
      })}
    </AbsoluteFill>
  );
}

// Flow-field trails (the stanimeros.com hero canvas, made deterministic): every particle
// lives `life` frames, is re-spawned at a seeded spot, and is integrated from its spawn
// through the same sin/cos field each frame, so any frame renders without history.
const flow = (x, y, t) => Math.sin(x * 0.0021 + t * 0.6 + Math.cos(y * 0.0013 - t * 0.3) * 2.1) * 1.7 + Math.cos(y * 0.0024 + x * 0.0007 + t * 0.4) * 1.1;
export function FlowLines({ f: fIn, count = 220, life = 70, trail = 16, step = 5, scale = 0.55, color = "190,200,178", opacity = 0.35, width = 1.6, seed = "flow", style }) {
  const f = useF(fIn);
  const paths = [];
  for (let i = 0; i < count; i++) {
    const off = Math.floor(random(`${seed}-o-${i}`) * life);
    const age = (f + off) % life, gen = Math.floor((f + off) / life);
    let x = random(`${seed}-x-${i}-${gen}`) * 1080, y = random(`${seed}-y-${i}-${gen}`) * 1920;
    const pts = [];
    for (let a = 0; a <= age; a++) {
      const t = (f - age + a) * 0.006;
      const ang = flow(x / scale, y / scale, t);
      x += Math.cos(ang) * step; y += Math.sin(ang) * step;
      if (a > age - trail) pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
    }
    const fade = Math.min(1, age / 10, (life - age) / 10);
    if (pts.length > 1) paths.push(<polyline key={i} points={pts.join(" ")} fill="none" stroke={`rgba(${color},${opacity * fade})`} strokeWidth={width} strokeLinecap="round" />);
  }
  return (
    <AbsoluteFill style={{ pointerEvents: "none", ...style }}>
      <svg width={1080} height={1920}>{paths}</svg>
    </AbsoluteFill>
  );
}

/** Film grain: SVG turbulence re-seeded every frame. */
export function Grain({ f: fIn, opacity = 0.07, freq = 0.9, blend = "overlay" }) {
  const f = useF(fIn);
  return (
    <AbsoluteFill style={{ pointerEvents: "none", opacity, mixBlendMode: blend }}>
      <svg width={1080} height={1920}>
        <filter id={`grain-${f}`}><feTurbulence type="fractalNoise" baseFrequency={freq} numOctaves={2} seed={f % 97} stitchTiles="stitch" /><feColorMatrix type="saturate" values="0" /></filter>
        <rect width="100%" height="100%" filter={`url(#grain-${f})`} />
      </svg>
    </AbsoluteFill>
  );
}

/** Transition over a hard cut at frame `at`: skewed color bands sweep across (fully covering at
 *  `at`), the cut happens underneath. colors = [lead band, …, last band ≈ next scene's bg]. */
export function SweepWipe({ f: fIn, at, durF = 14, colors = ["#aab49f", "#1a1b19"], dir = 1, gapF = 2 }) {
  const f = useF(fIn);
  const t0 = at - durF / 2;
  if (f < t0 - 1 || f > at + durF / 2 + gapF * colors.length) return null;
  return (
    <AbsoluteFill style={{ pointerEvents: "none", overflow: "hidden" }}>
      {colors.map((c, i) => {
        const p = Math.min(1, Math.max(0, (f - t0 - i * gapF) / durF));
        const e = p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2; // ease in-out cubic
        const x = (-1.9 + 3.8 * e) * dir; // band 1.6 screens wide: covers fully around e = 0.5
        return <div key={i} style={{ position: "absolute", top: -200, bottom: -200, left: "-30%", width: "160%", background: c,
          transform: `translateX(${x * 1080}px) skewX(-14deg)`, boxShadow: i === 0 ? "0 0 80px rgba(0,0,0,0.35)" : undefined }} />;
      })}
    </AbsoluteFill>
  );
}
