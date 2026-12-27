// Sound catalogue: pick a sound effect by MEANING, not by file. <Sfx src="ding" />,
// an fx item { sfx: "thud" } and makeBubbleFeed's sfx all accept these names
// (a "library/…" path still works, so older reels are unchanged).
//
// Rules (video skill §4): accent sounds never repeat inside one reel (makeCutawayReel
// warns "[Sfx] repeated"); whoosh / swell / riser only in the hook; few and quiet:
// 2 in the hook + one same sound per real transition. Levels in dB vs the voice: `db` below
// is a good start, kit <Sfx db> overrides. `src` = files in order of preference: the first one
// installed is used (licensed packs first, the CC0 gen-*/kenney-* fallback last).
// `ads` describes the FIRST file; with only the CC0 set installed every name is ads-safe.
//
// Files live in public/library/sounds/ (gitignored):
//   gen-*        synthesized by tools/video/make_sfx.py — CC0, rebuild any time
//   edit-reel-*  from github.com/artemisln/edit-reel audios/trimmed_* — source not
//                documented upstream: organic reels only, never ads, never committed. Re-fetch:
//                for n in whoosh cash fah click bubble_pop riser; do curl -sLo public/library/sounds/edit-reel-${n//_/-}.mp3 \
//                  https://raw.githubusercontent.com/artemisln/edit-reel/main/plugins/edit-reel/skills/edit-reel/audios/trimmed_$n.mp3; done
//   kenney-ui-*  Kenney UI Audio, CC0 (kenney-ui-LICENSE.txt)
//   <author>-<name>-<id>  Pixabay Content License: fine in videos and ads, never redistribute
// Compare them by ear: tools/video/sfx_levels.py --audition out/library/sounds_audition.mp3
// After adding a file: tools/video/sfx_levels.py.
import { getStaticFiles } from "remotion";
import { SFX_LUFS } from "./sfx_levels.js";

const L = (f) => `library/sounds/${f}`;

export const SOUNDS = {
  // hook only — transitions / reveals
  whoosh: { src: [L("edit-reel-whoosh.mp3"), L("dragon-studio-simple-whoosh-382724.mp3"), L("gen-swish.mp3")], db: -9, ads: false },
  "whoosh-big": { src: [L("dragon-studio-dramatic-whoosh-swing-487667.mp3"), L("gen-swish.mp3")], db: -9, ads: true },
  "whoosh-impact": { src: [L("chrysalyn-a-cinematic-transition-impact-whoosh-sound-punchy-and-deep-drum-528465.mp3"), L("gen-thud.mp3")], db: -9, ads: true },
  riser: { src: [L("edit-reel-riser.mp3"), L("u_1pruylktlg-riser-7-130957.mp3"), L("soundreality-riser-hole-391174.mp3"), L("gen-rise.mp3")], db: -12, ads: false },
  rise: { src: [L("gen-rise.mp3")], db: -12, ads: true, note: "starts ~1.4 s before the word" },
  swell: { src: [L("floraphonic-reverse-cymbal-swell-3-185071.mp3"), L("gen-rise.mp3")], db: -9, ads: true, note: "use sfxFrom to land its peak on the word" },
  // soft accents under a word
  pop: { src: [L("edit-reel-bubble-pop.mp3"), L("gen-pop.mp3"), L("universfield-bottle-opening-wine-cork-pop-352701.mp3")], db: -16, ads: false },
  "pop-soft": { src: [L("gen-pop.mp3")], db: -16, ads: true },
  thock: { src: [L("gen-thock.mp3")], db: -16, ads: true },
  swish: { src: [L("gen-swish.mp3")], db: -14, ads: true, note: "soft transition, not a hook whoosh" },
  click: { src: [L("edit-reel-click.mp3"), L("universfield-computer-mouse-click-352734.mp3"), L("kenney-ui-click-003.mp3")], db: -16, ads: false, note: "tool / app mention" },
  typing: { src: [L("mr_qualityz-keyboard-sound-200501.mp3"), L("kenney-ui-click-003.mp3")], db: -18, ads: true, note: "long recording: use from + durF" },
  // weight on a big statement or number
  thud: { src: [L("gen-thud.mp3")], db: -10, ads: true },
  subdrop: { src: [L("gen-subdrop.mp3")], db: -10, ads: true },
  impact: { src: [L("synth-sub-impact.mp3"), L("gen-subdrop.mp3")], db: -7, ads: false, note: "origin not recorded — for ads use thud / subdrop" },
  // money
  cash: { src: [L("edit-reel-cash.mp3"), L("gen-ding.mp3")], db: -12, ads: false },
  // new / "look at this"
  shimmer: { src: [L("gen-shimmer.mp3")], db: -14, ads: true },
  // right / done / win
  ding: { src: [L("gen-ding.mp3")], db: -14, ads: true },
  success: { src: [L("gen-success.mp3")], db: -14, ads: true },
  fanfare: { src: [L("gen-fanfare.mp3")], db: -14, ads: true },
  confirm: { src: [L("kenney-ui-confirmation-002.mp3")], db: -14, ads: true },
  // wrong / warning / mistake
  buzzer: { src: [L("gen-buzzer.mp3")], db: -14, ads: true },
  alert: { src: [L("gen-alert.mp3")], db: -14, ads: true },
  undo: { src: [L("gen-undo.mp3")], db: -14, ads: true },
  glitch: { src: [L("kenney-ui-glitch-004.mp3")], db: -14, ads: true },
  fah: { src: [L("edit-reel-fah.mp3"), L("gen-buzzer.mp3")], db: -12, ads: false, note: "comedic emphasis — never on serious reels" },
  // time / growth
  tick: { src: [L("gen-tick.mp3")], db: -16, ads: true, note: "countdown, deadline" },
  "swoop-up": { src: [L("gen-swoop-up.mp3")], db: -14, ads: true, note: "growth, level up" },
};

// is this public/ file present? (Remotion's file list; outside Remotion: measured in sfx_levels.js)
let FILES;
function installed(f) {
  if (FILES === undefined) {
    try {
      FILES = new Set(getStaticFiles().map((x) => x.name));
    } catch {
      FILES = null;
    }
    if (FILES && FILES.size === 0) FILES = null;
  }
  return FILES ? FILES.has(f) : SFX_LUFS[f] != null;
}

// "ding" → "library/sounds/gen-ding.mp3": the first file of the entry that is installed,
// so a checkout with only the CC0 set still has every name.
// A path is returned unchanged.
export function soundSrc(nameOrPath) {
  if (!nameOrPath || nameOrPath.includes("/")) return nameOrPath;
  const s = SOUNDS[nameOrPath];
  if (!s) {
    console.warn(`[Sfx] unknown sound "${nameOrPath}" — names: ${Object.keys(SOUNDS).join(", ")}`);
    return null;
  }
  const src = s.src.find(installed);
  if (!src) console.warn(`[Sfx] "${nameOrPath}": none of its files installed — tools/video/make_sfx.py, then sfx_levels.py`);
  return src ?? null;
}

// default dB for a catalogue name (undefined for paths)
export const soundDb = (nameOrPath) => SOUNDS[nameOrPath]?.db;

// [{ sfx|src, … }] → console.warn for every sound file used more than once
// (accent sounds should never repeat inside one reel).
export function warnRepeatedSfx(items, label = "") {
  const seen = new Map();
  for (const it of items) {
    const src = soundSrc(it.sfx ?? it.src);
    if (src) seen.set(src, (seen.get(src) ?? 0) + 1);
  }
  for (const [src, n] of seen) if (n > 1) console.warn(`[Sfx] repeated ${label}: ${src.split("/").pop()} ×${n} — use a different sound per accent`);
}
