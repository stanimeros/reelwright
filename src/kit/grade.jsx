// Grade: per-take color correction from tools/video/grade_footage.py (grade.js)
// as SVG filters, plus a vignette. The curve here mirrors grade_footage.py
// exactly (its sheet shows what Remotion renders) — change both together.
//
//   import { GRADE } from "./grade";              // written by grade_footage.py
//   <GradeFilters grades={GRADE} />               // once, anywhere in the composition
//   <OffthreadVideo style={{ filter: gradeFilter("CH1") }} … />
//   <Vignette strength={0.35} />                  // over the footage, under text
// makeCutawayReel({ grades: GRADE }) does all of this per take.
//
// Grade params: exposure (stops), shadows (lift), knee (highlight roll-off
// start), contrast (S-curve amount), sat, r/g/b (white-balance gains).

const TABLE_N = 33;

// one channel of the curve at sRGB value x (0–1) — see grade_footage.py
export function gradeCurve(x, p, gain = 1) {
  let v = x * gain * 2 ** (p.exposure ?? 0) + (p.shadows ?? 0) * 2.25 * x * (1 - x) ** 2;
  const k = p.knee ?? 0.75;
  if (v > k) v = k + (1 - k) * Math.tanh((v - k) / (1 - k));
  v = Math.min(1, Math.max(0, v));
  v += (p.contrast ?? 0) * (v * v * (3 - 2 * v) - v);
  return Math.min(1, Math.max(0, v));
}

const table = (p, gain) => Array.from({ length: TABLE_N }, (_, i) => gradeCurve(i / (TABLE_N - 1), p, gain).toFixed(4)).join(" ");
const safeId = (key) => `grade-${String(key).replace(/[^\w-]/g, "_")}`;

export const gradeFilter = (key) => `url(#${safeId(key)})`;

// Hidden <svg> with one <filter> per graded take.
export function GradeFilters({ grades }) {
  return (
    <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden>
      <defs>
        {Object.entries(grades ?? {}).map(([key, p]) => (
          <filter key={key} id={safeId(key)} colorInterpolationFilters="sRGB" x="0" y="0" width="100%" height="100%">
            <feComponentTransfer>
              <feFuncR type="table" tableValues={table(p, p.r ?? 1)} />
              <feFuncG type="table" tableValues={table(p, p.g ?? 1)} />
              <feFuncB type="table" tableValues={table(p, p.b ?? 1)} />
            </feComponentTransfer>
            <feColorMatrix type="saturate" values={String(p.sat ?? 1)} />
          </filter>
        ))}
      </defs>
    </svg>
  );
}

// Darkened corners: pulls the eye to the face and lets white graphics pop.
export function Vignette({ strength = 0.35, inner = 0.55 }) {
  return <div style={{ position: "absolute", inset: 0, pointerEvents: "none", background: `radial-gradient(ellipse 75% 60% at 50% 45%, transparent ${inner * 100}%, rgba(0,0,0,${strength}) 100%)` }} />;
}
