// Locked format "talking + cards": you talk to camera, cards explain, optional full-screen cutaways. The layout, timing and
// sounds are fixed here; a reel only brings its takes and its content. Built on makeCutawayReel.
//
//   const R = makeTalkCardsReel({
//     name: "20261228", codes: ["H1", "A1", "A2", "C1"], TAKES, MEDIA, SUBS, fps: FPS, grades: GRADE,
//     look: REEL_LOOK, theme: { font, ink, paper, accent, muted },   // the client's (widgets/)
//     hook: { word: "ρομποτ", text: "Τι δουλειά {να του δώσω;}", icon: HelpCircle },  // word = the hook's punch
//     cards: [
//       { code: "A1", word: "τρια", text: "3 servos, {3 κινήσεις}", icon: Cog },              // one line → pill above the head
//       { code: "A2", word: "email", title: "Πώς δουλεύει", steps: [                         // steps → card on the chest,
//           { word: "email", label: "Email", icon: Mail },                                   //   each lights up on its word
//           { code: "A3", word: "drive", label: "Drive", icon: Folder } ] },                 //   (also in a later take)
//       { code: "C1", word: "γραψτε", render: ({ from, cue }) => <MyDrawing />, place: "chest" }, // anything drawn
//     ],
//     cutaways: { B1: BuildTimelapse },   // full-screen visual, the take's voice runs under it: gets ({ durF, cue })
//     moves: "punch" | "drift" | "snap",  // the camera's move set: another one for each reel of the same day
//   });
//   → { Component, durationInFrames, fps }
//
// Locked (user's rules): opens on a talking take, face from frame 0 · one-line pills above the head (top 262), bigger cards on
// the chest (bottom 600) over subtitles at bottom 490, or above the head when the face sits low in the frame (from grade.js, so
// pass `grades`) · a card stays until the next card, a cutaway or the end, also across cuts; `until: "C1"` = it leaves when that
// take starts (the talk has moved on) · plain cuts · 2 sounds in the hook, then one same swish per cutaway · zooms ≤ 1.14, no rotation · talkSpeed 1.04.
// Keep steps / drawn cards ≤ 210 px tall. {braces} in a text = the accent color. `word: null` = from the take's first frame.
// Self-check when the reel is built (printed by `npx remotion compositions`, stills and renders as "[TalkCards] …"):
// cue words that aren't in the subtitles, cards that leave before they can be read, pills too long for one line.
import { useCurrentFrame, useVideoConfig } from "remotion";
import { Sfx } from "./audio";
import { makeCutawayReel } from "./cutaway";
import { readSeconds } from "./feed";
import { AccentText, HeldCard, stepOn } from "./text";
import { lerp } from "./motion";

const TOP = 262;
const CHEST = 600;
const LOW_FACE = 845; // face center (composition y) below which a chest card would touch the chin; there is room above the hair then
const PILL_CHARS = 32; // what fits on one line at 44 px beside the icon, 140 px clear on each side

export const CARD_THEME = { font: "Arial, sans-serif", ink: "#1a1b19", paper: "#f1eee6", accent: "#FFD000", muted: "#a5a59c" };

// hook: whoosh on frame 0 + thud on its word; the rest is camera only
const MOVES = {
  punch: (hook, word) => ({ punch: 1.06, keys: [{ code: hook, word, s: 1.14, ease: 0 }], fx: [{ code: hook, kind: "zoomIn", amt: 0.1, blur: 8 }] }),
  drift: (hook, word) => ({ punch: 1, keys: [{ code: hook, word, s: 1.1, ease: 30 }], fx: [{ code: hook, kind: "zoomOut", amt: 0.1 }] }),
  snap: (hook, word) => ({ punch: 1, keys: [{ code: hook, word, s: 1.14, ease: 0 }], fx: [{ code: hook, kind: "zoomIn", amt: 0.08, blur: 6 }, { code: hook, word, kind: "bounce", amp: 0.04 }] }),
};

const glass = (T) => ({
  background: `linear-gradient(180deg, ${T.ink}e8, ${T.ink}f2)`, border: `1px solid ${T.paper}24`, boxShadow: "0 28px 70px rgba(0,0,0,0.38)",
  fontFamily: T.font, color: T.paper,
});

function Badge({ icon: Icon, T, on = 1, size = 62 }) {
  return (
    <div style={{ width: size, height: size, borderRadius: size / 2, flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center", background: on > 0.5 ? T.accent : `${T.paper}16` }}>
      {Icon && <Icon size={size * 0.52} color={on > 0.5 ? T.ink : T.muted} strokeWidth={2.2} />}
    </div>
  );
}

function PillCard({ text, icon, T }) {
  return (
    <div style={{ ...glass(T), display: "flex", alignItems: "center", gap: 20, padding: icon ? "14px 36px 14px 14px" : "18px 36px", borderRadius: 999, whiteSpace: "nowrap", fontSize: 44, fontWeight: 500, lineHeight: 1.15 }}>
      {icon && <Badge icon={icon} T={T} />}
      <span><AccentText text={text} accent={T.accent} /></span>
    </div>
  );
}

function StepsCard({ title, steps, T }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <div style={{ ...glass(T), borderRadius: 32, padding: "18px 26px 20px" }}>
      {title && <div style={{ fontSize: 30, color: T.muted, textAlign: "center", marginBottom: 12 }}>{title}</div>}
      <div style={{ display: "flex", justifyContent: "center", gap: 18 }}>
        {steps.map((s, i) => {
          const on = stepOn(f, fps, s.at);
          return (
            <div key={i} style={{ width: Math.min(200, 760 / steps.length), display: "flex", flexDirection: "column", alignItems: "center", gap: 10, opacity: lerp(on, 0, 1, 0.45, 1) }}>
              <Badge icon={s.icon} T={T} on={on} />
              <span style={{ fontSize: 30, fontWeight: 500, textAlign: "center", lineHeight: 1.15, color: on > 0.5 ? T.paper : T.muted }}>{s.label}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

const plain = (s) => String(s ?? "").replace(/[{}]/g, "");

export function makeTalkCardsReel({ name, codes, hook = {}, cards = [], cutaways = {}, theme = {}, look = {}, moves = "punch", grades, ...reel }) {
  const T = { ...CARD_THEME, ...theme };
  const first = codes[0];
  if (cutaways[first]) throw new Error(`${name}: ${first} opens the reel, so it must be a talking take (voice + face from frame 0), not a cutaway`);
  if (!MOVES[moves]) throw new Error(`${name}: moves "${moves}" — use ${Object.keys(MOVES).join(" / ")}`);
  const all = [...(hook.text ? [{ code: first, word: null, text: hook.text, icon: hook.icon }] : []), ...cards].filter((c) => codes.includes(c.code));
  const hidden = all.find((c) => cutaways[c.code]);
  if (hidden) throw new Error(`${name}: a card starts in ${hidden.code}, which is a full-screen cutaway — draw it inside the cutaway`);

  const placeOf = (c) => c.place ?? (c.text || grades?.[c.code]?.face?.[1] > LOW_FACE ? "top" : "chest");

  // frames in the reel: each card from its word to the next card / cutaway / end
  const layout = (cue, at, durF) => {
    const frame = (c, code = c.code) => (c.word == null ? at(code) : cue(code, c.word, c.nth ?? 0, -1));
    const list = all.map((c) => ({ ...c, from: frame(c), steps: c.steps?.map((s) => ({ ...s, at: frame(s, s.code ?? c.code) })) }));
    const shown = list.filter((c) => c.from >= 0).sort((a, b) => a.from - b.from);
    const covers = codes.filter((c) => cutaways[c]).map((c) => at(c));
    shown.forEach((c, i) => { c.to = Math.min(shown[i + 1]?.from ?? durF, durF, c.until && codes.includes(c.until) ? at(c.until) : durF, ...covers.filter((x) => x > c.from)); });
    return { shown, missing: list.filter((c) => c.from < 0) };
  };

  function Cards({ cue, at, durF }) {
    const { fps } = useVideoConfig();
    const covers = codes.filter((c, i) => cutaways[c] && !cutaways[codes[i - 1]]);
    return (
      <>
        {layout(cue, at, durF).shown.map((c, i) => (
          <HeldCard key={i} from={c.from === 0 ? -fps : c.from} to={c.to} {...(placeOf(c) === "top" ? { top: TOP } : { bottom: CHEST })}>
            {c.render ? c.render({ from: c.from, cue }) : c.steps ? <StepsCard title={c.title} steps={c.steps} T={T} /> : <PillCard text={c.text} icon={c.icon} T={T} />}
          </HeldCard>
        ))}
        {covers.map((c) => <Sfx key={c} src="swish" at={at(c)} db={-15} />)}
      </>
    );
  }
  Cards.check = ({ cue, at, durF, fps }) => {
    const { shown, missing } = layout(cue, at, durF);
    const say = (c, msg) => console.warn(`[TalkCards] ${name} ${c.code} «${plain(c.text ?? c.title ?? c.word)}»: ${msg}`);
    if (!grades) console.warn(`[TalkCards] ${name}: no grades, so big cards can't avoid a low face: run grade_footage.py and pass GRADE`);
    missing.forEach((c) => say(c, `cue word "${c.word}" is not in the subtitles, the card never shows`));
    for (const c of shown) {
      const need = readSeconds(plain(c.text ?? [c.title, ...(c.steps ?? []).map((s) => s.label)].filter(Boolean).join(" ")));
      if ((c.to - c.from) / fps < need) say(c, `on screen ${((c.to - c.from) / fps).toFixed(1)} s, needs ${need.toFixed(1)} s to read`);
      if (c.text && plain(c.text).length > PILL_CHARS) say(c, `${plain(c.text).length} characters, a pill fits ${PILL_CHARS}`);
      if (c.until && !codes.includes(c.until)) say(c, `until "${c.until}" is not in this reel`);
      for (const s of c.steps ?? []) {
        if (s.at < 0) say(c, `step word "${s.word}" is not in the subtitles`);
        else if (s.at >= c.to) say(c, `step "${s.label}" lights up after the card has left`);
      }
    }
  };

  const camera = MOVES[moves](first, hook.word);
  camera.fx[0] = { ...camera.fx[0], sfx: "whoosh", db: -9 };
  if (hook.word) camera.fx.push({ code: first, word: hook.word, kind: "sound", sfx: "thud", db: -9 });
  else camera.keys = [];
  return makeCutawayReel({
    ...reel, name, codes, grades, camera, VISUALS: cutaways,
    spans: [{ Component: Cards, from: first, to: codes.at(-1) }],
    look: { ...look, talkSpeed: 1.04, subPos: { bottom: 490 }, cutawayIn: "cut" },
  });
}
