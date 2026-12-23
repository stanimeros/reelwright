// Word-highlighted subtitles from transcribe.py / make_takes.py chunks:
//   [{ start, end, text, words: [{ word, start, end }] }]  (source seconds)
//
// <ShotSubtitles chunks={SUBS[code]} shot={shot} /> inside a shot's Sequence
// maps the composition frame back to source time (from + frame/fps * speed),
// so subtitles stay in sync through trims and speed changes.
import { Fragment } from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { srcTime } from "./motion";
import { srcFrame } from "./timeline";

export const SUB_STYLE = {
  font: "'Google Sans', sans-serif",
  size: 50,
  weight: 700,
  color: "#fff",
  accent: "#FFD000",
  pill: "rgba(0,0,0,0.45)",
  hold: 0.4, // keep the last chunk this long (s) after its last word
  shadow: "0 2px 16px rgba(0,0,0,0.85)", // words' text-shadow (null on a light pill); the active word glows in accent
  highlight: true, // false = no active-word color/glow (plain caption, e.g. the @foolish.liam look)
  width: null, // max text width in px (null = the frame minus 60 px a side) — narrower = the 2-line caption block
  balance: false, // true = lines of even length (no one-word last line) — plain text flow with CSS text-wrap: balance
};

// Joins short chunks into caption-sized ones (the @foolish.liam look: one phrase over ≤ 2 lines) — a chunk
// is extended while it stays ≤ maxWords / maxChars, the previous one doesn't end a sentence (. ; ? ! ·) and
// the pause between them is < maxGap s. Words and times are kept, only the grouping changes.
export function mergeChunks(chunks, { maxWords = 7, maxChars = 40, maxGap = 0.6 } = {}) {
  const out = [];
  for (const c of chunks ?? []) {
    const last = out.at(-1);
    const text = (ws) => ws.map((w) => w.word).join(" ");
    const ends = last && /[.;;?!·…]$/.test(last.words.at(-1).word);
    if (last && !ends && c.start - last.end < maxGap && last.words.length + c.words.length <= maxWords && text([...last.words, ...c.words]).length <= maxChars) {
      out[out.length - 1] = { ...last, end: c.end, words: [...last.words, ...c.words], text: text([...last.words, ...c.words]) };
    } else out.push({ ...c });
  }
  return out;
}

export function activeChunk(chunks, t, hold = SUB_STYLE.hold) {
  return (chunks ?? []).filter((c) => t >= c.start && t < c.end + hold).at(-1);
}

export function Subtitles({ chunks, t, style = {}, position = { bottom: 400 } }) {
  const S = { ...SUB_STYLE, ...style };
  const sub = activeChunk(chunks, t, S.hold);
  if (!sub) return null;
  let active = sub.words.findIndex((w) => t >= w.start && t < w.end);
  if (active < 0) active = sub.words.filter((w) => t >= w.start).length - 1;
  return (
    <div style={{ position: "absolute", left: 0, right: 0, display: "flex", justifyContent: "center", padding: "0 60px", ...position }}>
      <div
        style={{
          maxWidth: S.width ?? undefined,
          fontFamily: S.font,
          fontSize: S.size,
          fontWeight: S.weight,
          textAlign: "center",
          background: S.pill ?? "transparent",
          borderRadius: 16,
          padding: S.pill ? "10px 28px" : 0,
          lineHeight: 1.3,
          ...(S.balance ? { display: "block", textWrap: "balance" } : { display: "flex", flexWrap: "wrap", justifyContent: "center", gap: "0 10px" }),
        }}
      >
        {sub.words.map((w, i) => (
          <Fragment key={i}>
            {S.balance && i > 0 && " "}
            <span
              style={{
                color: S.highlight && i === active ? S.accent : S.color,
                textShadow: S.shadow == null ? undefined : S.highlight && i === active ? `0 0 24px ${S.accent}88` : S.shadow,
              }}
            >
              {w.word}
            </span>
          </Fragment>
        ))}
      </div>
    </div>
  );
}

// Frame (relative to the shot's start) where a spoken word begins, so visuals
// over a take can land on the word instead of on a guessed fraction:
//   const cue = wordCues(SUBS[code], shot, fps);  cue("βενζίνη") → 212, cue("μία", 1) → 2nd «μία»
// `shot` may also be the parts of a pause-cut take (groupShots(...).parts) —
// times are mapped through the cuts. Match is accent/case-insensitive on the
// word's start (prefix); `fallback` is returned when the word isn't there.
const norm = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
export function wordCues(chunks, shot, fps) {
  const parts = Array.isArray(shot) ? shot : [shot];
  const words = (chunks ?? []).flatMap((c) => c.words);
  return (word, nth = 0, fallback = 0) => {
    const q = norm(word);
    const hit = words.filter((w) => norm(w.word).startsWith(q))[nth];
    return hit ? srcFrame(parts, hit.start, fps) : fallback;
  };
}

export function ShotSubtitles({ chunks, shot, style, position }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return <Subtitles chunks={chunks} t={srcTime(frame, fps, shot.from, shot.speed)} style={style} position={position} />;
}
