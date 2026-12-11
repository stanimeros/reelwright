// Text animation primitives. "{word}" in a string = accent color.
import { useCurrentFrame, useVideoConfig } from "remotion";
import { lerp, sp, SPRINGS } from "./motion";

export function AccentText({ text, accent = "#FFD000", color = "#fff" }) {
  return text.split(/(\{[^}]+\})/g).map((part, i) => {
    const acc = part.startsWith("{");
    return (
      <span key={i} style={{ color: acc ? accent : color }}>
        {acc ? part.slice(1, -1) : part}
      </span>
    );
  });
}

// Spring entrance: fade + scale (pop) or slide (slide: px from below).
export function PopIn({ at = 0, from = 0.6, slide = 0, config = SPRINGS.pop, style, children }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (frame < at) return null;
  const p = sp(frame, fps, at, config);
  return (
    <div style={{ opacity: Math.min(1, p * 1.5), transform: `translateY(${(1 - p) * slide}px) scale(${lerp(p, 0, 1, from, 1)})`, ...style }}>
      {children}
    </div>
  );
}

// Types `text` out from frame `at` at `cps` characters per second.
export function Typewriter({ text, at = 0, cps = 28, caret = true, style }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const n = Math.max(0, Math.floor(((frame - at) / fps) * cps));
  const shown = text.slice(0, n);
  const blink = caret && Math.floor(frame / (fps / 2)) % 2 === 0;
  return (
    <span style={style}>
      {shown}
      {caret && n < text.length + cps && <span style={{ opacity: blink ? 1 : 0 }}>|</span>}
    </span>
  );
}

// Animated number from `from` to `to` over [at, at + durF].
export function CountUp({ from = 0, to, at = 0, durF = 30, format = (v) => Math.round(v).toLocaleString("el-GR") }) {
  const frame = useCurrentFrame();
  return <>{format(lerp(frame, at, at + durF, from, to))}</>;
}

// Blur-slide (shotcraft typography/blur-slide): words float up out of focus — y, blur and
// opacity share ONE eased progress per word, words start `gap` frames apart. `out` = frame
// the line leaves the same way (reversed, upwards, all words together). Parts in *stars*
// get `accentStyle` (e.g. an italic serif), so one line can mix fonts like a site headline.
//   <BlurWords at={10} out={90} text="Το νέο μας *site*" style={{ fontSize: 120 }} accentStyle={{ fontFamily: SERIF, fontStyle: "italic" }} />
const EASE_OUT_QUINT = (t) => 1 - Math.pow(1 - t, 5);
export function BlurWords({ text, at = 0, out, gap = 4, durF = 22, dy = 0.38, blur = 18, outF = 14, style, accentStyle, align = "center" }) {
  const frame = useCurrentFrame();
  const words = [];
  text.split(/(\*[^*]+\*)/g).forEach((part) => {
    const acc = part.startsWith("*");
    (acc ? part.slice(1, -1) : part).split(/\s+/).filter(Boolean).forEach((w) => words.push({ w, acc }));
  });
  const leave = out == null ? 0 : EASE_OUT_QUINT(Math.min(1, Math.max(0, (frame - out) / outF)));
  if (leave >= 1) return null;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", justifyContent: align === "center" ? "center" : "flex-start", alignItems: "baseline", columnGap: "0.26em", ...style }}>
      {words.map(({ w, acc }, i) => {
        const p = EASE_OUT_QUINT(Math.min(1, Math.max(0, (frame - at - i * gap) / durF))) * (1 - leave);
        const y = frame >= (out ?? Infinity) ? -leave * dy * 0.6 : (1 - p) * dy;
        return (
          <span key={i} style={{ display: "inline-block", opacity: p, transform: `translateY(${y}em)`,
            filter: p > 0.999 ? undefined : `blur(${(1 - p) * blur}px)`, ...(acc ? accentStyle : null) }}>{w}</span>
        );
      })}
    </div>
  );
}

// Letter-by-letter (After Effects text animators). One eased progress per character,
// characters start `stagger` frames apart in `order` ("start" | "center" | "end" | "random").
// Modes: rise (up out of a line mask, slight tilt) · scatter (fly in from random offsets,
// spin + blur) · flip (rotateX 3D flip) · pop (scale 0 → overshoot) · decode (random glyphs
// settle into the letter) · type (appear with a block caret). `f` = scene frame (optional).
// "*part*" gets `accentStyle`; "\n" breaks lines; words never break inside.
//   <SplitText f={f} at={4} mode="rise" text={"Ιστοσελίδες &\n*landing pages*"} style={{ fontSize: 64 }} accentStyle={SERIF} />
const GLYPHS = "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩABCDEFGHKMNPRSTUVWXYZ0123456789#%&*+<>/";
const EASE_BACK = (t) => { const c = 1.7; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); };
const hash = (i, k) => { const x = Math.sin(i * 127.1 + k * 311.7) * 43758.5453; return x - Math.floor(x); };
export function SplitText({ f: fIn, text, at = 0, mode = "rise", stagger = 2, durF = 14, order = "start", out, outF = 10, style, charStyle, accentStyle, align = "center", lineHeight = 1.05, amount = 1 }) {
  const cur = useCurrentFrame();
  const f = fIn ?? cur;
  const lines = String(text).split("\n").map((line) => {
    const words = [];
    line.split(/(\*[^*]+\*)/g).forEach((part) => {
      const acc = part.startsWith("*");
      (acc ? part.slice(1, -1) : part).split(/(\s+)/).filter((w) => w.length).forEach((w) => words.push({ w, acc, space: /^\s+$/.test(w) }));
    });
    return words;
  });
  const n = lines.flat().reduce((a, w) => a + (w.space ? 0 : w.w.length), 0);
  const rank = (i) => order === "center" ? Math.abs(i - (n - 1) / 2) : order === "end" ? n - 1 - i : order === "random" ? Math.floor(hash(i, 9) * n) : i;
  const leave = out == null ? 0 : Math.min(1, Math.max(0, (f - out) / outF));
  if (leave >= 1) return null;
  let ci = 0;
  const char = (ch, acc) => {
    const i = ci++;
    const t = Math.min(1, Math.max(0, (f - at - rank(i) * stagger) / durF));
    const e = 1 - Math.pow(1 - t, 4);
    const base = { display: "inline-block", whiteSpace: "pre", ...charStyle, ...(acc ? accentStyle : null) };
    let st, shown = ch;
    if (mode === "rise") st = { transform: `translateY(${(1 - EASE_BACK(t)) * 105 * amount}%) rotate(${(1 - e) * 8 * amount}deg)`, opacity: t > 0 ? 1 : 0 };
    else if (mode === "scatter") {
      const dx = (hash(i, 1) - 0.5) * 900 * amount, dy = (hash(i, 2) - 0.5) * 700 * amount, r = (hash(i, 3) - 0.5) * 220 * amount;
      st = { transform: `translate(${(1 - e) * dx}px, ${(1 - e) * dy}px) rotate(${(1 - e) * r}deg) scale(${1 + (1 - e) * 1.4 * amount})`, opacity: e, filter: e > 0.995 ? undefined : `blur(${(1 - e) * 16}px)` };
    } else if (mode === "flip") st = { transform: `perspective(800px) rotateX(${(1 - EASE_BACK(t)) * -95}deg)`, transformOrigin: "50% 100%", opacity: Math.min(1, t * 3) };
    else if (mode === "pop") st = { transform: `scale(${EASE_BACK(t)})`, opacity: t > 0 ? 1 : 0, filter: e > 0.995 ? undefined : `blur(${(1 - e) * 8}px)` };
    else if (mode === "decode") {
      st = { opacity: t > 0 ? 1 : 0 };
      if (t > 0 && t < 1 && ch.trim()) shown = GLYPHS[Math.floor(hash(i, Math.floor(f / 2)) * GLYPHS.length)];
    } else if (mode === "type") st = { opacity: t > 0 ? 1 : 0 };
    if (leave > 0) st = { ...st, opacity: (st.opacity ?? 1) * (1 - leave), transform: `${st.transform ?? ""} translateY(${-leave * 40}%)`, filter: `blur(${leave * 10}px)` };
    const clip = mode === "rise" ? { overflow: "hidden", display: "inline-block", verticalAlign: "bottom", paddingBottom: "0.08em", marginBottom: "-0.08em" } : null;
    return clip ? <span key={i} style={clip}><span style={{ ...base, ...st }}>{shown}</span></span> : <span key={i} style={{ ...base, ...st }}>{shown}</span>;
  };
  return (
    <div style={{ textAlign: align, lineHeight, ...style }}>
      {lines.map((words, li) => (
        <div key={li}>
          {words.map((w, wi) => w.space ? <span key={wi} style={{ whiteSpace: "pre" }}>{" "}</span>
            : <span key={wi} style={{ display: "inline-block", whiteSpace: "nowrap" }}>{Array.from(w.w).map((ch) => char(ch, w.acc))}</span>)}
        </div>
      ))}
    </div>
  );
}

/** Red/cyan channel split as a text-shadow (chromatic aberration on a hit); amt in px. */
export const rgbSplit = (amt) => (amt > 0.3 ? `${amt}px 0 rgba(255,70,70,0.75), ${-amt}px 0 rgba(60,220,255,0.75)` : "none");

// ── Quick word pops above the head ─────────────────────────────────────────────
// Quick pops on their spoken word, one at a time (top band, or `bottom`-anchored). Since 2026-12-11 the
// user prefers HeldCard / CardSequence below for talking reels: pops above the head covered the forehead
// and flashed by too fast. Keep pops for single short labels that really are quick.
//
//   const Pops = makeWordPops([
//     { word: "email", content: <Pill icon={Mail}>Email</Pill>, text: "Email" },
//     { word: "drive", nth: 0, content: …, hold: 1.4 },   // hold (s) overrides the reading time
//   ]);
//   OVERLAYS = { A2: Pops }   // a makeCutawayReel overlay: gets ({ durF, cue })
//
// Each item shows from cue(word) − lead until max(readSeconds(text), minHold) later, cut short 3 frames
// before the next item lands (one pop at a time), and never past the take's end. `top` = y of the
// band's top edge (default 280: just under the platforms' top UI), centered horizontally.
export function makeWordPops(items, { top = 280, bottom, minHold = 1.1, lead = 3 } = {}) {
  function WordPops({ durF, cue }) {
    const frame = useCurrentFrame();
    const { fps } = useVideoConfig();
    const K = fps / 30;
    const starts = items.map((it) => cue(it.word, it.nth ?? 0, -1) - Math.round((it.lead ?? lead) * K));
    return items.map((it, i) => {
      if (starts[i] < 0 - lead * K) return null; // word not in this take
      const at = Math.max(0, starts[i]);
      const read = it.hold ?? Math.max(minHold, it.text ? 0.5 + 0.06 * String(it.text).length : minHold);
      const nextAt = starts.slice(i + 1).find((s) => s >= 0);
      const end = Math.min(at + Math.round(read * fps), nextAt != null ? nextAt - Math.round(3 * K) : Infinity, durF);
      if (frame < at || frame >= end) return null;
      const p = sp(frame, fps, at, SPRINGS.pop);
      const out = lerp(frame, end - 5 * K, end, 0, 1);
      return (
        <div key={i} style={{ position: "absolute", ...(bottom != null ? { bottom } : { top }), left: 140, right: 140, display: "flex", justifyContent: "center",
          opacity: Math.min(1, p * 1.6) * (1 - out), transform: `translateY(${(1 - p) * -40 - out * 30}px) scale(${lerp(p, 0, 1, 0.85, 1)})` }}>
          {it.content}
        </div>
      );
    });
  }
  return WordPops;
}

// ── Held cards: graphics that stay readable ────────────────────────────────────
// User's rule (2026-12-11): a graphic must stay long enough to be seen — no one-second flashes — and
// must not cover the face: cards sit on the chest just above the subtitles (default bottom 600 with the
// cutaway subtitles at bottom 490) and stay up from their word to the end of the take (or of a span),
// with steps INSIDE the card lighting up on their words instead of a new pop per word.
//
//   <HeldCard from={cue("email")} to={durF}>            // springs in at `from`, fades out before `to`
//     <MyStepCard steps={[{ at: cue("email"), label: "Email" }, …]} />
//   </HeldCard>
//   const on = stepOn(frame, fps, step.at);              // 0 → 1 spring once the step's word is said
export function HeldCard({ from = 0, to, bottom = 600, top, side = 70, outF = 5, children }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const K = fps / 30;
  if (frame < from || (to != null && frame >= to)) return null;
  const p = sp(frame, fps, from, SPRINGS.pop);
  const out = to != null ? lerp(frame, to - outF * K, to, 0, 1) : 0;
  return (
    <div style={{ position: "absolute", ...(top != null ? { top } : { bottom }), left: side, right: side, display: "flex", justifyContent: "center",
      opacity: Math.min(1, p * 1.6) * (1 - out), transform: `translateY(${(1 - p) * 40 + out * 20}px) scale(${lerp(p, 0, 1, 0.9, 1)})` }}>
      {children}
    </div>
  );
}

/** 0 → 1 (spring) once frame passes `at`; 0 before. For steps that light up inside a held card. */
export const stepOn = (frame, fps, at) => (at == null || frame < at ? 0 : sp(frame, fps, at, SPRINGS.pop));

/** Held cards one after another: each stays from its `from` until the next card's `from` (or `end`), so a card
 *  that lights up on a take's last word carries over the cut instead of flashing. Cards with from < 0 are skipped.
 *  Per card `top` (e.g. 255: a one-line pill above the head, where it fits) or `bottom` overrides the chest default.
 *    <CardSequence end={durF} cards={[{ from: cue("A2", "email"), content: <Flow/> }, { from: cue("A5", "χρονο"), content: … }]} /> */
export function CardSequence({ cards, end, bottom = 600, side = 70 }) {
  const list = cards.filter((c) => c.from >= 0).sort((a, b) => a.from - b.from);
  return list.map((c, i) => (
    <HeldCard key={i} from={c.from} to={i + 1 < list.length ? list[i + 1].from : end} top={c.top} bottom={c.bottom ?? bottom} side={side}>{c.content}</HeldCard>
  ));
}
