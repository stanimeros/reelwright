// Bubble feed — short text bubbles timed to spoken words, running through a
// whole talking reel like a reply thread: a new bubble pops in at the bottom,
// the one above stays, the oldest slides up and out. A bubble leaves only when
// TWO newer ones have arrived (or the reel ends), so a punchline said at the
// end of a take stays readable into the next take instead of vanishing with it.
//
//   const Feed = makeBubbleFeed({
//     codes: ["AA1", "AA2", "C3"],             // this reel's takes, in order
//     bubbles: [                                // all bubbles of all takes
//       { code: "AA1", word: "εφαρμογ", off: -3, kind: "strike", strikeWord: "σταματ", text: "μια εφαρμογή" },
//       { code: "AA1", word: "πρόβλημα", off: -3, kind: "hero", text: "ένα πρόβλημα που σταματά" },
//       { code: "AA2", word: "κοστίζει", kind: "hero", render: (f) => `= ${n(f)} ώρες` },  // f = frames since it appeared
//     ],
//     style: { font, accent },
//   });
//   makeCutawayReel({ ..., spans: [{ Component: Feed, from: "AA1", to: "C3" }] })
//
// A bubble appears `off` frames from its cue word (wordCues: prefix, accent-
// insensitive; `nth` = which occurrence). kind: "plain" (white, context) ·
// "strike" (grey, red line drawn through at `strikeWord`) · "hero" (accent,
// the punchline). One line per bubble ("\n" or <br /> for a deliberate second).
// Readability: every bubble must stay on screen >= readSeconds(text) (0.5 s +
// 0.06 s per character, min 1 s). makeCutawayReel calls the feed's check()
// once when the reel is built: a missing cue word or a bubble that leaves too
// early is console.warn'ed as "[BubbleFeed] …" — printed by
// `npx remotion compositions src/index.jsx` and every still / render. Fix
// those before handing over.
import { useCurrentFrame, useVideoConfig } from "remotion";
import { Sfx } from "./audio";
import { SPRINGS, lerp, sp } from "./motion";

export const FEED_STYLE = {
  font: "Arial, sans-serif",
  accent: "#FFD000",
  ink: "#111",
  grey: "#8a8a8a",
  red: "#E5402F",
  top: 290, // under IG/TikTok top UI (250 / 220)
  left: 140, // x 140–940: the right rail's 140 px mirrored → centered on 540
  width: 800,
  gap: 14,
  radius: 34,
  sizes: { plain: 44, strike: 44, hero: 50 },
  sfx: "library/sounds/universfield-bottle-opening-wine-cork-pop-352701.mp3",
  sfxDb: { plain: -20, strike: -20, hero: -16 }, // vs the voice (kit Sfx db)
};

export const readSeconds = (text) => Math.max(1, 0.5 + 0.06 * String(text).length);

const PAD_Y = 38; // 18 + 20 px vertical padding
const lineCount = (b) => (typeof b.text === "string" ? b.text.split("\n").length : b.lines ?? 1);

export function makeBubbleFeed({ codes, bubbles, style: styleIn = {} }) {
  const S = { ...FEED_STYLE, ...styleIn, sizes: { ...FEED_STYLE.sizes, ...styleIn.sizes } };
  const list = bubbles.filter((b) => codes.includes(b.code));
  // absolute (span-relative) frames; cue(code, word, nth, fallback) from makeCutawayReel spans
  const layout = (cue) =>
    list
      .map((b) => {
        const at = cue(b.code, b.word, b.nth ?? 0, -1);
        const strikeAt = b.strikeWord ? cue(b.code, b.strikeWord, b.strikeNth ?? 0, -1) : null;
        const kind = b.kind ?? "plain";
        const size = b.size ?? S.sizes[kind];
        return { ...b, kind, size, missing: at < 0 || strikeAt === -1, at: Math.max(0, at) + (b.off ?? 0), strikeAt: strikeAt == null ? null : strikeAt + (b.strikeOff ?? -2), h: Math.round(size * 1.15) * lineCount(b) + PAD_Y };
      })
      .sort((a, b) => a.at - b.at);

  function BubbleFeed({ cue }) {
    const f = useCurrentFrame();
    const { fps } = useVideoConfig();
    const items = layout(cue);

    return (
      <>
        {items.map((b, i) => {
          if (f < b.at) return null;
          const newer = items.filter((o, j) => j > i && o.at <= f).length;
          if (newer >= 2 && f > items[i + 2].at + 10) return null;
          const p = sp(f, fps, b.at, SPRINGS.pop);
          // slot 0 = newest (below the previous bubble), 1 = top, 2 = leaving
          const yNew = i > 0 ? items[i - 1].h + S.gap : 0;
          const up = newer >= 1 ? sp(f, fps, items[i + 1].at, SPRINGS.soft) : 0;
          const gone = newer >= 2 ? sp(f, fps, items[i + 2].at, SPRINGS.soft) : 0;
          const y = yNew * (1 - up) - gone * 40;
          const strike = b.strikeAt == null ? 0 : lerp(f, b.strikeAt, b.strikeAt + 7, 0, 1);
          const content = b.render ? b.render(f - b.at) : b.text;
          const bg = b.kind === "hero" ? S.accent : "#fff";
          return (
            <div key={i} style={{ position: "absolute", top: S.top + y, left: S.left, width: S.width, display: "flex", justifyContent: "center", opacity: Math.min(1, p * 1.6) * (1 - gone), transform: `translateY(${(1 - p) * 26}px) scale(${lerp(p, 0, 1, 0.86, 1)})` }}>
              <div style={{ position: "relative", background: bg, borderRadius: S.radius, padding: "18px 34px 20px", boxShadow: "0 18px 50px rgba(0,0,0,0.30)", fontFamily: S.font, fontWeight: 700, fontSize: b.size, lineHeight: 1.15, color: b.kind === "strike" ? S.grey : S.ink, textAlign: "center", whiteSpace: "pre", fontVariantNumeric: "tabular-nums" }}>
                {content}
                {b.kind === "strike" && <div style={{ position: "absolute", left: 26, right: 26, top: "50%", height: 7, borderRadius: 4, background: S.red, transformOrigin: "left", transform: `scaleX(${strike}) rotate(-3deg)` }} />}
              </div>
            </div>
          );
        })}
        {items.map((b, i) => <Sfx key={`s${i}`} src={S.sfx} at={b.at} db={S.sfxDb[b.kind]} />)}
      </>
    );
  }
  // → [problem strings]; also console.warn'ed (see header)
  BubbleFeed.check = ({ cue, durF, fps, name = "" }) => {
    const items = layout(cue);
    const problems = [];
    items.forEach((b, i) => {
      const label = typeof b.text === "string" ? b.text.replace("\n", " ") : b.label ?? b.word;
      if (b.missing) problems.push(`${b.code}: cue word "${b.word}${b.strikeWord ? `" / "${b.strikeWord}` : ""}" not in the subtitles — «${label}» is mistimed`);
      const shown = ((items[i + 2] ? items[i + 2].at : durF) - b.at) / fps;
      if (shown < readSeconds(label)) problems.push(`${b.code}: «${label}» on screen ${shown.toFixed(2)} s < ${readSeconds(label).toFixed(2)} s to read`);
    });
    problems.forEach((p) => console.warn(`[BubbleFeed] ${name} ${p}`));
    return problems;
  };
  return BubbleFeed;
}
