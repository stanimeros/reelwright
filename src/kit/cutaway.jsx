// Cutaway reel engine — full-screen "talk → animation → talk" (first used by
// stanimeros 20261019). A reel is a list of script codes; every code is one
// talking take (takes.js from make_takes.py). Codes with a visual in VISUALS
// become cutaways: the take's audio keeps playing as voice-over while the
// full-screen animation replaces the picture. Subtitles run through both, at
// the same height, so the cut never jumps.
//
//   makeCutawayReel({ codes: ["AH1", "AP1", "AS1", "AR1", "C5"], hook: "{3 ώρες} κάθε Κυριακή",
//                     TAKES, MEDIA, SUBS, VISUALS, OVERLAYS,
//                     look: { accent: "#FFD000", titleFont: ARIMA, subFont: GOOGLE_SANS, filter: "…" } })
//   → { Component, durationInFrames }
//
// Visuals get ({ durF, cue }): cue("word") = frame of that spoken word inside
// the cutaway (wordCues), so animation beats land on the voice.
// Back-to-back cutaways don't re-enter: the next one starts in place. look.cutawayIn: "cut" = no slide at all
// (plain cuts, e.g. a vlog where the user wants no transitions).
// OVERLAYS[code] ({ durF, cue }) draws over a TALKING take, footage stays visible.
// name: label for build-time warnings (default: the codes).
// spans: [{ Component, from, to }] — one graphic pinned over a run of codes
//   (from/to = codes in this reel, e.g. a question card from the question
//   through the hook take); gets
//   ({ durF, cue, at }) where cue(code, word) → frame inside the span and
//   at(code) → the frame that code starts.
// board: { Component, from, to, half?: [codes], seamY = 900, shift = 470, rampF = 9, seam = true } — ONE visual
//   that keeps growing through a run of codes (an explainer diagram under a voice-over), instead of
//   a new cutaway per code. It is opaque: those takes play audio-only, except the `half` codes, where
//   the board shrinks to the top (y 0–seamY, yellow seam) and the talking take shows below it,
//   shifted down by `shift` so the face sits in the bottom half; their subtitles move under the seam.
//   The board grows back over the last rampF frames of a half take, so a voice-over take's
//   picture never shows (a half take that ends the board just cuts). Gets
//   ({ durF, cue, at, split, seamY }) — cue/at as for spans, split(frame) → 0 full … 1 half, so
//   the drawing can re-flow into the top half. seam: false = no yellow line (pictures right on the
//   footage). zoom: the footage's scale while split (with shift: the face lower and closer, frame still full —
//   (zoom − 1) · 960 ≥ shift). clear: true = no board background or clip — the Component draws floating things
//   over the whole footage (makeImageBoard card mode). A picture per line on top (kit makeImageBoard): every code in `half`. Users: stanimeros
//   20261027, 20261223.
// grades: GRADE from tools/video/grade_footage.py (grade.js) — per-take color
//   correction (kit GradeFilters), replaces look.filter on graded takes; + look.vignette.
// camera: { punch, keys, fx } — kit TalkCamera on the talking footage, timed to words:
//   keys: [{ code, word, nth?, off?, s, ease? }]  zoom on the face (faces from grades[code].face)
//   fx:   [{ code, word, nth?, off?, kind, …, sfx?, db? }]  kinds in kit fx.jsx (moves, WebGL
//         looks, flash, sound-only), each with its sound on the same frame (whoosh-type
//         SFX: hook only); sfxFrom = seconds into the file (land a swell's peak on the word).
//   word omitted → the take's first frame. A cue word not in the subtitles is console.warn'ed.
// Voice-over takes play audio-only (kit Shot audioOnly): their picture is never shown.
// No freeze frame at the end: a 3-frame fade inside the take's trailing pad.
// No music: the user adds it in the apps.
// fps: the takes' frame rate (takes.js FPS from make_takes.py — prep_media.py keeps the original's,
//   e.g. 60). Frame counts written by hand — camera ease/off/durF, look.fadeF, board.rampF — are in
//   30 fps frames and scaled to fps here, so a reel looks the same at 30 or 60. Returns fps too:
//   register with fps={r.fps}.
import { AbsoluteFill, Sequence, useCurrentFrame } from "remotion";
import { AccentText } from "./text";
import { FadeOut } from "./layout";
import { SPRINGS, lerp, sp } from "./motion";
import { ShotSubtitles, mergeChunks, wordCues } from "./subtitles";
import { ShotTrack } from "./media";
import { buildTimeline, groupShots } from "./timeline";
import { GradeFilters, Vignette, gradeFilter } from "./grade";
import { FxOverlays, TalkCamera, durOf } from "./fx";
import { Sfx } from "./audio";
import { warnRepeatedSfx } from "./sounds";

export const CUTAWAY_LOOK = {
  accent: "#FFD000",
  titleFont: "Georgia, serif",
  subFont: "Arial, sans-serif",
  filter: "brightness(0.94) contrast(1.05) saturate(1.1)",
  talkSpeed: 1.06,
  fadeF: 3, // ≈ the 0.08 s pad make_takes leaves after the voice decays
  // chest height on the talking shots; bottom 520 clears IG (380) and TikTok (480) UI
  subPos: { bottom: 520 },
  // subPosOf: { CODE: position } = another place for one take (e.g. on the seam of a half-and-half visual)
  subSize: 54,
  cutawayBg: "#0b0b0b", // = the visuals' background edge color
  // subPill: subtitle background (kit SUB_STYLE.pill) — set a solid one when the board/visuals are light
  // subStyle: any other kit SUB_STYLE keys (color, weight, shadow, pill: null = no pill) — vary the subtitle look per reel
};

// x 140–940: the right rail's 140 px mirrored, so the title is centered on 540
function HookTitle({ text, durF, fps, look }) {
  const f = useCurrentFrame();
  const K = fps / 30;
  const p = sp(f, fps, 3 * K, SPRINGS.soft);
  const out = lerp(f, durF - 6 * K, durF, 1, 0);
  return (
    <div style={{ position: "absolute", top: 300, left: 140, right: 140, textAlign: "center", opacity: p * out, transform: `translateY(${(1 - p) * -40}px)` }}>
      <span style={{ fontFamily: look.titleFont, fontWeight: 700, fontSize: 92, lineHeight: 1.1, color: "#fff", textShadow: "0 4px 30px rgba(0,0,0,0.7)" }}>
        <AccentText text={text} accent={look.accent} />
      </span>
    </div>
  );
}

// A voice-over take is read off-camera, so its picture must never show: an
// opaque backdrop covers it from the cutaway's first frame, only the visual on
// top slides up (~8 frames).
function CutawayIn({ enter = true, fps, bg, children }) {
  const f = useCurrentFrame();
  if (!enter) return <AbsoluteFill style={{ background: bg }}>{children}</AbsoluteFill>;
  const p = sp(f + 2, fps, 0, { damping: 22, stiffness: 220 }); // +2: content already visible on the cut frame
  return (
    <AbsoluteFill style={{ background: bg }}>
      <AbsoluteFill style={{ transform: `translateY(${(1 - p) * 140}px)`, opacity: Math.min(1, p * 2) }}>{children}</AbsoluteFill>
    </AbsoluteFill>
  );
}

export function makeCutawayReel({ name, codes, hook, TAKES, MEDIA, SUBS, VISUALS = {}, OVERLAYS = {}, spans = [], board, grades, camera, look: lookIn = {}, fps = 30 }) {
  const look = { ...CUTAWAY_LOOK, ...lookIn };
  const K = fps / 30; // hand-written frame counts are 30 fps frames
  const fadeF = Math.round(look.fadeF * K);
  // look.subMerge {maxWords, maxChars, maxGap}: caption-sized chunks (kit mergeChunks) — display only, cues keep SUBS
  const SHOWN = look.subMerge ? Object.fromEntries(Object.entries(SUBS).map(([k, v]) => [k, mergeChunks(v, look.subMerge)])) : SUBS;
  const subStyle = { font: look.subFont, accent: look.accent, size: look.subSize, ...(look.subPill && { pill: look.subPill }), ...look.subStyle };
  const boardCodes = board ? codes.slice(codes.indexOf(board.from), codes.indexOf(board.to) + 1) : [];
  if (board && (!codes.includes(board.from) || !codes.includes(board.to) || !boardCodes.length)) throw new Error(`board ${board.from}→${board.to}: code not in this reel`);
  const halfCodes = new Set((board?.half ?? []).filter((c) => boardCodes.includes(c)));
  const list = codes.map((code) => {
    const take = TAKES[code];
    if (!take) throw new Error(`No take for ${code}`);
    const covered = Boolean(VISUALS[code]) || (boardCodes.includes(code) && !halfCodes.has(code));
    return { ...take, code, filter: grades?.[code] ? gradeFilter(code) : look.filter, audioOnly: covered };
  });
  const { shots, total } = buildTimeline(list, { fps, speed: look.talkSpeed });
  // a take split by pause cuts (takes.js `cuts`) is several shots: its
  // cutaway stays one Sequence over all of them, cues mapped through the cuts
  const groups = groupShots(shots, (s) => s.code);
  // look.cutawayIn: "slide" (default — the visual slides up over an opaque backdrop) or "cut" (plain hard cut)
  const cutaways = groups.map((g, i) => ({ ...g, enter: look.cutawayIn !== "cut" && !VISUALS[groups[i - 1]?.key] })).filter((g) => VISUALS[g.key]);
  const overlays = groups.filter((g) => OVERLAYS[g.key] && !VISUALS[g.key]);
  const groupOf = (code) => groups.find((g) => g.key === code);
  groups.forEach((g) => g.parts.forEach((s) => (s.takeStartF = g.startF)));
  // camera keys / fx → absolute frames on their spoken word
  const label = name ?? codes.join("·");
  const absCue = (it, what) => {
    const g = groupOf(it.code);
    if (!g) throw new Error(`${what} ${it.code}: code not in this reel`);
    const f = it.word ? wordCues(SUBS[it.code], g.parts, fps)(it.word, it.nth ?? 0, -1) : 0;
    if (f < 0) console.warn(`[camera] ${label} ${it.code}: cue word "${it.word}" not in the subtitles — ${what} at the take's start`);
    return g.startF + Math.max(0, f) + Math.round((it.off ?? 0) * K);
  };
  const camKeys = (camera?.keys ?? []).map((k) => ({ ...k, f: absCue(k, "zoom"), ease: Math.round((k.ease ?? 8) * K) }));
  const camFx = (camera?.fx ?? []).map((e) => ({ ...e, f: absCue(e, e.kind), durF: Math.round(durOf(e) * K) }));
  warnRepeatedSfx(camFx.filter((e) => e.sfx), label);
  const faces = Object.fromEntries(Object.entries(grades ?? {}).filter(([, g]) => g.face).map(([c, g]) => [c, g.face]));
  const pinned = spans.map(({ Component, from, to }) => {
    const a = groupOf(from);
    const b = groupOf(to);
    if (!a || !b) throw new Error(`span ${from}→${to}: code not in this reel`);
    const startF = a.startF;
    const at = (code) => (groupOf(code)?.startF ?? startF) - startF;
    const cue = (code, word, nth = 0, fallback = 0) => {
      const g = groupOf(code);
      return g ? at(code) + wordCues(SUBS[code], g.parts, fps)(word, nth, fallback - at(code)) : fallback;
    };
    return { Component, startF, durF: b.startF + b.durF - startF, at, cue };
  });
  const brd = board && makeBoard({ ...board, rampF: Math.round((board.rampF ?? 9) * K) }, groups.filter((g) => boardCodes.includes(g.key)), halfCodes, groupOf, SUBS, fps);
  // spans may self-check once at build time (e.g. makeBubbleFeed: cue words, reading time)
  pinned.forEach((s) => s.Component.check?.({ cue: s.cue, at: s.at, durF: s.durF, fps, name: name ?? codes.join("·") }));

  function CutawayReel() {
    const first = shots[0];
    const hookF = shots.filter((s) => s.code === first.code).reduce((n, s) => n + s.durF, 0);
    const footage = camera ? (
      <TalkCamera shots={shots} keys={camKeys} fx={camFx} faces={faces} punch={camera.punch ?? 1}>
        <ShotTrack shots={shots} dir={MEDIA} />
      </TalkCamera>
    ) : (
      <ShotTrack shots={shots} dir={MEDIA} />
    );
    return (
      <AbsoluteFill style={{ background: "#000" }}>
        {grades && <GradeFilters grades={grades} />}
        {brd ? <FootageShift splitAt={brd.splitAt} shift={brd.shift} zoom={brd.zoom}>{footage}</FootageShift> : footage}
        {look.vignette > 0 && <Vignette strength={look.vignette} />}
        <FxOverlays fx={camFx} />
        {camFx.filter((e) => e.sfx).map((e, i) => <Sfx key={`fx-${i}`} src={e.sfx} at={e.f} from={e.sfxFrom ?? 0} db={e.db} />)}
        {cutaways.map((g) => {
          const V = VISUALS[g.key];
          const cue = wordCues(SUBS[g.key], g.parts, fps);
          return (
            <Sequence key={g.startF} from={g.startF} durationInFrames={g.durF} premountFor={fps}>
              <CutawayIn enter={g.enter} fps={fps} bg={look.cutawayBg}>
                <V durF={g.durF} cue={cue} />
              </CutawayIn>
            </Sequence>
          );
        })}
        {overlays.map((g) => {
          const O = OVERLAYS[g.key];
          return (
            <Sequence key={`ov-${g.startF}`} from={g.startF} durationInFrames={g.durF}>
              <O durF={g.durF} cue={wordCues(SUBS[g.key], g.parts, fps)} />
            </Sequence>
          );
        })}
        {pinned.map((s, i) => (
          <Sequence key={`span-${i}`} from={s.startF} durationInFrames={s.durF}>
            <s.Component durF={s.durF} cue={s.cue} at={s.at} />
          </Sequence>
        ))}
        {brd && (
          <Sequence from={brd.startF} durationInFrames={brd.durF}>
            <BoardFrame brd={brd} bg={look.cutawayBg} accent={look.accent} />
          </Sequence>
        )}
        {shots.map((s) => (
          <Sequence key={`sub-${s.startF}`} from={s.startF} durationInFrames={s.durF} layout="none">
            {halfCodes.has(s.code) ? (
              <SeamSubtitles brd={brd} startF={s.startF}>
                {(position) => <ShotSubtitles chunks={SHOWN[s.code]} shot={s} style={subStyle} position={position} />}
              </SeamSubtitles>
            ) : (
              <ShotSubtitles chunks={SHOWN[s.code]} shot={s} style={subStyle} position={look.subPosOf?.[s.code] ?? look.subPos} />
            )}
          </Sequence>
        ))}
        {hook && !VISUALS[first.code] && (
          <Sequence from={0} durationInFrames={hookF}>
            <HookTitle text={hook} durF={hookF} fps={fps} look={look} />
          </Sequence>
        )}
        <FadeOut total={total} durF={fadeF} />
      </AbsoluteFill>
    );
  }
  return { Component: CutawayReel, durationInFrames: Math.max(1, total), fps };
}

// ── board (see the header) ────────────────────────────────────────────────
const smooth = (t) => t * t * (3 - 2 * t);
function makeBoard({ Component, half = [], seamY = 900, shift = 470, zoom = 1, clear = false, rampF = 9, seam = true }, groups, halfCodes, groupOf, SUBS, fps) {
  const startF = groups[0].startF;
  const endF = groups.at(-1).startF + groups.at(-1).durF;
  // contiguous half takes → one range; no grow-back when the range ends the board (it just cuts)
  const ranges = [];
  for (const g of groups) {
    if (!halfCodes.has(g.key)) continue;
    const r = ranges.at(-1);
    if (r && r.b === g.startF) r.b = g.startF + g.durF;
    else ranges.push({ a: g.startF, b: g.startF + g.durF });
  }
  const splitAt = (f) =>
    ranges.reduce((m, { a, b }) => {
      if (f < a || f >= b) return m;
      const up = a === startF ? 1 : Math.min(1, (f - a) / rampF);
      const down = b === endF ? 1 : Math.min(1, (b - 1 - f) / rampF);
      return Math.max(m, smooth(Math.max(0, Math.min(up, down))));
    }, 0);
  const at = (code) => (groupOf(code)?.startF ?? startF) - startF;
  const cue = (code, word, nth = 0, fallback = 0) => {
    const g = groupOf(code);
    return g ? at(code) + wordCues(SUBS[code], g.parts, fps)(word, nth, fallback - at(code)) : fallback;
  };
  return { Component, startF, durF: endF - startF, splitAt, seamY, shift, zoom, clear, seam, at, cue };
}

function FootageShift({ splitAt, shift, zoom = 1, children }) {
  const f = useCurrentFrame();
  const s = splitAt(f);
  if (!s) return children;
  // zoom > 1 keeps the frame full while the face moves down (needs (zoom - 1) · 960 ≥ shift, else the top shows black)
  return <AbsoluteFill style={{ transform: `translateY(${s * shift}px) scale(${1 + s * (zoom - 1)})` }}>{children}</AbsoluteFill>;
}

// half takes: subtitles ride just under the seam while the board shrinks / grows
function SeamSubtitles({ brd, startF, children }) {
  const f = useCurrentFrame();
  const s = brd.splitAt(startF + f);
  return children({ top: lerp(s, 0, 1, 1920, brd.seamY) + 28 });
}

function BoardFrame({ brd, bg, accent }) {
  const f = useCurrentFrame();
  const s = brd.splitAt(brd.startF + f);
  const h = lerp(s, 0, 1, 1920, brd.seamY);
  const split = (lf) => brd.splitAt(brd.startF + lf);
  return (
    <AbsoluteFill>
      <AbsoluteFill style={{ background: brd.clear ? undefined : bg, clipPath: s && !brd.clear ? `inset(0 0 ${1920 - h}px 0)` : undefined }}>
        <brd.Component durF={brd.durF} cue={brd.cue} at={brd.at} split={split} seamY={brd.seamY} />
      </AbsoluteFill>
      {s > 0 && brd.seam && <div style={{ position: "absolute", left: 0, right: 0, top: h - 3, height: 6, background: accent, opacity: s }} />}
    </AbsoluteFill>
  );
}
