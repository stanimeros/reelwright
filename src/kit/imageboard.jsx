// ImageBoard — "a picture per line" over a talking reel: one image (or muted clip, or drawn
// scene) at a time in a box, each cut in on its spoken word and slowly pushed in (Ken Burns),
// no frame, no text. Made as the `board` of kit makeCutawayReel with every code in `half`
// (pictures in the top, face below, subtitles at the seam), first used by stanimeros 20261223
// («Κι αν το AI…;» series, @foolish.liam-style layout).
//
//   const Board = makeImageBoard([
//     { code: "H1", src: "socrates.jpg", pos: "50% 25%" },            // from the take's first frame
//     { code: "B4", word: "γραφη", src: "library.jpg" },               // on the spoken word
//     { code: "B9", word: "drone", video: "drone.mov", from: 0.5 },   // muted clip (source seconds)
//     { code: "B9", word: "συστηματα", render: () => <Flow /> },      // any JSX, drawn in the box
//   ], { dir: "stanimeros/clips/20261223/images" });
//   makeCutawayReel({ …, board: { Component: Board, from: "H1", to: "B10", half: [...all codes], seam: false } })
//
// item: code (+ word, nth) = where it starts (cue word as in the subtitles, accents/case ignored);
//   it lasts until the next item starts. src (photo) | video (+ from) | render (component).
//   fit "cover" (default) | "contain" (a phone screenshot, a diagram — on `bg`), pos = CSS
//   object-position (where the crop keeps; default center), push = [from, to] scale (default
//   [1, 1.08] over the item's time — slow, calm), filter = CSS filter.
//   bg = this item's background (contain). move / transition override the board's for one item.
// options: dir (staticFile folder for src/video), bg (#000), box height = the board's seamY (top half),
//   look of the series' reels, varied per reel (user: same format, each reel a bit different):
//   move        "in" (default: push-in 1 → 1.08) | "out" (pull-out 1.14 → 1) | "pan" (scaled 1.12, drifts
//               sideways, direction alternating per item) — over the item's whole time, linear = calm
//   transition  "fade" (default: cross-fade) | "cut" (hard cut on the word) | "blur" (comes in from a
//               blur + fade, like a lens focusing)
//   fadeF       30 fps frames of the fade / blur (default 5)
//
// card mode (the @foolish.liam look, user's reference 2026-12-23): `card: { top, height, maxW, radius, enter }` —
//   the footage stays full frame (board zoom/shift put the face lower and closer, `clear: true`), each picture is a
//   small rounded card floating in the box y top … top+height, sized to its `aspect` (w/h; default card.aspect, else 4/3 — a portrait
//   picture = a narrow card), centered; the subtitles sit right under the box (board seamY = top + height + ~10).
//   The old card vanishes on the cut, the new one comes in with `enter`:
//     "pop" (default: springs up from 0.72 in ~4 frames — the reference) | "rise" (fades in, slides up 40 px) |
//     "focus" (fades in from a blur)
//   A line with no picture: an item with `none: true` (the card just goes away, the caption stays).
import { AbsoluteFill, Img, OffthreadVideo, Sequence, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { lerp } from "./motion";

function Card({ it, card, dir, first }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (it.none) return null;
  const { top = 220, height = 600, maxW = 860, radius = 14, enter = "pop", shadow = "0 12px 40px rgba(0,0,0,0.35)" } = card;
  const aspect = it.aspect ?? card.aspect ?? 4 / 3;
  const w = Math.min(maxW, height * aspect);
  const h = w / aspect;
  const k = first ? 1 : (30 / fps);
  let scale = 1, y = 0, opacity = 1, blur = 0;
  if (!first) {
    if (enter === "pop") scale = 0.72 + 0.28 * spring({ frame: f, fps, config: { damping: 18, stiffness: 260, mass: 0.6 } });
    else if (enter === "rise") {
      const p = Math.min(1, (f * k + 1) / 7);
      opacity = p; y = (1 - p) * (1 - p) * 40;
    } else if (enter === "focus") {
      const p = Math.min(1, (f * k + 1) / 9);
      opacity = p; blur = (1 - p) * 18;
    }
  }
  const path = (src) => staticFile(dir ? `${dir}/${src}` : src);
  const style = { width: "100%", height: "100%", objectFit: it.fit ?? "cover", objectPosition: it.pos ?? "50% 50%", filter: it.filter };
  return (
    <div style={{ position: "absolute", left: (1080 - w) / 2, top: top + height - h, width: w, height: h, borderRadius: radius, overflow: "hidden",
                  boxShadow: shadow, opacity, transform: `translateY(${y}px) scale(${scale})`, transformOrigin: "50% 60%",
                  filter: blur ? `blur(${blur}px)` : undefined, background: it.bg ?? "#111" }}>
      {it.src && <Img src={path(it.src)} pauseWhenLoading style={style} />}
      {it.video && <OffthreadVideo src={path(it.video)} startFrom={Math.round((it.from ?? 0) * fps)} muted pauseWhenBuffering style={style} />}
      {it.render && <it.render />}
    </div>
  );
}

function Item({ it, idx, durF, dir, bg, fadeF, move, transition }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = Math.min(1, f / Math.max(1, durF));
  const mv = it.move ?? move;
  const tr = it.transition ?? transition;
  let z, x = 0;
  if (it.push) z = lerp(t, 0, 1, it.push[0], it.push[1]);
  else if (mv === "out") z = lerp(t, 0, 1, 1.14, 1);
  else if (mv === "pan") {
    z = 1.12;
    x = lerp(t, 0, 1, -4, 4) * (idx % 2 ? -1 : 1); // % of the width, inside the 12 % of overscan
  } else z = lerp(t, 0, 1, 1, 1.08);
  const p = tr === "cut" || fadeF <= 0 ? 1 : Math.min(1, (f + 1) / fadeF);
  const blur = tr === "blur" ? (1 - p) * 16 : 0;
  const transform = `translateX(${x}%) scale(${z})`;
  const style = { width: "100%", height: "100%", objectFit: it.fit ?? "cover", objectPosition: it.pos ?? "50% 50%", filter: it.filter, transform };
  const path = (src) => staticFile(dir ? `${dir}/${src}` : src);
  return (
    <AbsoluteFill style={{ background: it.bg ?? bg, overflow: "hidden", opacity: p, filter: blur ? `blur(${blur}px)` : undefined }}>
      {it.src && <Img src={path(it.src)} pauseWhenLoading style={style} />}
      {it.video && <OffthreadVideo src={path(it.video)} startFrom={Math.round((it.from ?? 0) * fps)} muted pauseWhenBuffering style={style} />}
      {it.render && (
        <AbsoluteFill style={{ transform }}>
          <it.render durF={durF} />
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
}

export function makeImageBoard(items, { dir, bg = "#000", fadeF = 5, move = "in", transition = "fade", card } = {}) {
  function ImageBoard({ durF, cue, at, seamY = 900 }) {
    const { fps } = useVideoConfig();
    const starts = items.map((it) => (it.word ? cue(it.code, it.word, it.nth ?? 0, -1) : at(it.code)));
    starts.forEach((s, i) => {
      if (s < 0) console.warn(`[ImageBoard] ${items[i].code}: cue word "${items[i].word}" not in the subtitles — at the take's start`);
    });
    const fixed = starts.map((s, i) => (s < 0 ? at(items[i].code) : s));
    const fade = Math.round(fadeF * (fps / 30));
    if (card) {
      return (
        <AbsoluteFill>
          {items.map((it, i) => {
            const from = fixed[i];
            const to = i + 1 < items.length ? fixed[i + 1] : durF;
            if (to <= from) return null;
            return (
              <Sequence key={i} from={from} durationInFrames={to - from} premountFor={fps} style={{ zIndex: i }}>
                <Card it={it} card={card} dir={dir} first={i === 0} />
              </Sequence>
            );
          })}
        </AbsoluteFill>
      );
    }
    return (
      <AbsoluteFill style={{ height: seamY, background: bg, overflow: "hidden" }}>
        {items.map((it, i) => {
          const from = fixed[i];
          const to = i + 1 < items.length ? fixed[i + 1] : durF;
          if (to <= from) return null;
          // runs `fade` frames past its end so the next item cross-fades in over it, not over black
          const len = Math.min(durF - from, to - from + (transition === "cut" ? 0 : fade));
          return (
            // default layout (not "none"): Remotion hides a premounted Sequence through its own wrapper —
            // without it the next picture shows on top before its word
            <Sequence key={i} from={from} durationInFrames={len} premountFor={fps} style={{ height: seamY, zIndex: i }}>
              <Item it={it} idx={i} durF={len} dir={dir} bg={bg} fadeF={i === 0 ? 0 : fade} move={move} transition={transition} />
            </Sequence>
          );
        })}
      </AbsoluteFill>
    );
  }
  return ImageBoard;
}
