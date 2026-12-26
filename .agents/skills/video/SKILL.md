---
name: video
description: >-
  How to make short-form vertical reels (1080x1920, 30 or 60fps = the footage's, Instagram/TikTok/Meta ads)
  in this repo with Remotion and the small tools in tools/video/. Use for ANY reel,
  video, clip, footage, takes, script lines, transcription, subtitles/captions, jump
  cuts, trims, music/SFX, hook text, split-screen ads, vlogs, Remotion compositions,
  composition registration (src/<client>/Root.jsx), Studio previews, stills or renders in this repo, and
  whenever the user drops new recordings (e.g. from ~/Downloads) to turn into a reel —
  and when adding or changing anything in tools/video/ or src/kit/.
---

# Reels — toolbox + recipes

Every reel is a Remotion composition (1080×1920, at the footage's frame rate — 30, or 60 when
the original is 60; user's rule 2026-12-07: keep the original's fps) under
`src/<client>/compositions/reel/<CLIP>/`, footage under
`public/<client>/clips/<CLIP>/` (gitignored, not backed up by git), output
`out/<client>/reel/<CLIP>/` (one folder per reel/combo: `<name>.mp4` from `render.py`,
`caption.txt`, check sheets). `<CLIP>` is the date only (`20261017`).
Build it from the single-purpose tools in `tools/video/` (full table:
`tools/video/README.md`; every tool has `--help`) and the Remotion kit in
`src/kit/`. There are no pipelines — compose the tools the idea needs, in any
order, for any format. Python tools re-exec under `.venv` themselves; if the
venv is broken (moved repo, missing module) run `bash tools/video/setup_env.sh` first.

## 0. The toolbox — reach for these instead of improvising

| I need to… | Tool |
|---|---|
| **see** a video without playing it | `contact_sheet.py <video> [--scenes] [--at …]` → read the JPG |
| **see** a whole folder of footage, sort it | `index_footage.py <dir>` → read `_index/overview_p*.jpg`, then `--label <file> "…"` |
| **see** where a jump cut is clean | `cut_sheet.py <media> --words <transcripts/subs>` (pauses) or `--cuts "a-b,t"` |
| **follow** a small moving thing (drone, ball) that is a dot in the frame | `track_object.py <video> --from --to --start X,Y --out … --sheet …` (still camera only; open the sheet) → kit `<TrackShot path={…} zoom={[[0, 1.3], [16, 2]]} />` |
| **see** my composition | `render_frames.py --comp <id> --out <dir> --sheet <frames…>` (→ one labeled `sheet.jpg`) / `npx remotion still` |
| **hear** what is said (identify takes) | `transcribe.py --fast <dir> --out transcripts.json` (~1 s/take) |
| **hear** exact words for subtitles | `transcribe.py <files> --out …` (deep, word timestamps) or `--subs-out` |
| **hear** pauses / dead air | `find_pauses.py <media>` |
| **hear** the music: tempo, beats, drop | `music_beats.py <audio> --fps 30 --json beats.json` |
| **map** takes to a script, keep the last good one | `select_takes.py` → user review → `apply_takes.py` |
| **cut** without clipping a syllable | `make_takes.py` (audio-measured in/out) + `check_cuts.py --fix` (always) |
| **keep the flow** of free talk (cuts inside a sentence, cuts glued to the last word, pauses left open) | `check_flow.py <takes.js> --transcripts … --order <codes>`: a take ends where the speaker really stopped (complete thought, pause ≥ 0.35 s), ~0.3 s of air after it, every quiet ≥ 0.3 s inside a take trimmed to ~0.15 s, no main word repeated in neighbouring lines. `midEnd` inside a phrase only when the next take goes on from that second |
| **remove bad moments** in long/free-talk footage (εεε, restarts, «λοιπόν» openers, stray sounds; drawn-out words, LOOK-DOWNS at the script, face out of frame, blur, jolts to review — a look-down must never play: trim it when it's in the air between lines, else pick another pass) | `find_flaws.py --takes takes.js --transcripts … --sheet <dir>` → open the sheet, judge the `review` rows → `make_takes.py … --flaws flaws.json` → `check_cuts.py --fix` → `check_cuts.py --listen` (the ear: every played edge must sound right; a fail can also be a transcript error — look before moving a cut). Prefer ONE continuous passage per idea over stitched pieces; leave air at every cut: `check_cuts.py --fix` gives every edge ~0.3 s (≈0.4–0.6 s between lines, through true quiet only) and then moves clipped boundaries. Vlogs: plain cuts, no punch/shine/slide (`look.cutawayIn: "cut"`, `punch: 1`) |
| **add a voice-over** to a pure JSX reel | record one continuous read → `transcribe.py` → keep.tsv rows `CODE\ttake\tstart-end` → `make_takes.py` → `check_cuts.py` → `VoiceTrack` + time scenes to word starts |
| **generate an AI voice-over** (no recording) | `voiceover.py voices --lang el\|en` → `pick` (per client) → write the script for the ear (numbers/acronyms in words, `[excited]` tags, commas only for breaths — see `--help`) → `tts --script … --out … --subs … --js vo.js` (`--dry-run` first: character cost) → `VoiceTrack` + scenes sized from `vo.js`; the user listens and asks for line changes. Choosing a voice: speak 2–3 real lines of the script with each candidate into `clips/<CLIP>/voice-previews/<Name>.mp3` and let the user listen (library voices work by id without `--add`). "Sounds like a TV ad" → a *conversational* library voice + `stability` 0.3–0.35, no `[excited]`, no `…` inside a question (it breaks the question's intonation) — save the client's `stability` in voice.json. After re-speaking, re-time every scene: line lengths change |
| **show a picture per spoken line** (the @foolish.liam reference: me full frame, a small rounded picture card in the top third, plain 2-line caption under it) | pictures: generated (`gflow_generate_image`, one consistent style — old-master painting / vintage b&w archival photo, small is fine) or `fetch_images.py`; kit `makeImageBoard(items, { card: { enter } })` as a `board` with every code in `half` + `clear: true, seam: false, seamY: 832, shift ≈ 300, zoom ≈ 1.32` + `look.subMerge` / `subStyle { highlight: false, balance: true, width: 820 }` — stanimeros 20261223 `SERIES_LOOK` / `SERIES_BOARD` |
| **speed up** a long build/session into a few seconds ("very fast video of me making it") | `make_timelapse.py <clips…> --out <clip>/timelapse/build.mov --duration 7` → `prep_media.py --keep-names <clip>/timelapse <clip>/media` → a cutaway VISUAL that plays it at `frames/durF` under a VO take; the `build.json` wall times drive a clock pill |
| **prep** iPhone/HDR footage for Remotion | `prep_media.py` |
| **color-correct** talking footage (backlit face, takes that don't match) | `grade_footage.py --takes <comp>/takes.js --js <comp>/grade.js` → open the sheet → `makeCutawayReel({ grades: GRADE })` |
| **pick a sound effect** | by MEANING from the kit catalogue `src/kit/sounds.js`: `<Sfx src="ding" />`, fx item `sfx: "thud"` (its default `db` applies). Names: whoosh / whoosh-big / whoosh-impact / riser / rise / swell (hook only) · pop / pop-soft / thock / swish / click / typing (soft accents) · thud / subdrop / impact (weight, numbers) · cash · shimmer (new, "look") · ding / success / fanfare / confirm (right, done) · buzzer / alert / undo / glitch (wrong, warning) · fah (comedy only) · tick (deadline) · swoop-up (growth). Ads: only entries with `ads: true`. To compare by ear: `sfx_levels.py --audition <mp3> [--match …]`. Synthesized CC0 set: `make_sfx.py` |
| **set a sound effect's loudness** | kit `<Sfx db={-9}>` / fx item `db` = dB relative to the voice (hook whoosh −9, impact −7, swell −9, pops −16…−20); never a raw `volume` (library files differ by ~26 dB) — new library sound → `sfx_levels.py` (short UI blips: pad to ≥ 0.8 s with `apad` first or it can't measure them). Prefer catalogue names; a raw path only for a file not in the catalogue |
| **zoom / punch-in / hook fx** on talking footage | `makeCutawayReel({ camera: { punch, keys, fx } })` (kit `TalkCamera`, `fx.jsx`): zooms centered on the face on spoken words, fx with their SFX on the same frame |
| **hide** a notification / face / logo / bystanders in footage | kit `<BlurPatch x y w h />` (feathered, no visible rectangle) or `band="top"` (graduated blur, reads as depth of field) — instead of a tighter crop |
| **capture** a web app (logged-in screenshots for a product reel) | `capture_app.py login/inspect/shot/run` → `public/<client>/screens/` |
| **show a website** (launch / redesign reel) | `capture_app.py shot <url> --full --reveal --tile 4000 --dismiss "text=Αποδοχή"` → kit `ScrollPage` tiles. User liked: ONE shot of the real site as 3 counter-scrolling columns on a tilted wall; disliked: a phone mockup scrolling up and down (dizzying), the site's screenshots as the hook. Everything else = graphics |
| **motion-graphics reel** (services / launch, voice-over, no footage) | Scenes cut on VO word times (`subs/V*.json`), every title letter by letter (kit `SplitText`: rise / scatter / flip / pop / decode / type), background motion (kit `backdrop.jsx`: `FlowLines`, `GlowOrbs`, `DotGrid`, `Dust`, `Burst` on hits, `Grain` over all), `SweepWipe` over hard cuts, `rgbSplit` + shake + flash on slams, a story in graphics (idea spark → phone wireframe → browser that renders). Camera stays locked off. Rebuild the client's real UI from its source in its own fonts and colors (`src/<client>/widgets/`). Sounds: few and quiet, only where something lands. **Several languages** = one scene set + per language: VO (`voiceover.py --lang en --out …/vo-en --subs …/subs-en --js vo_en.js`), the word index each beat lands on, the copy (site locales) and a capture of that language's site; the timeline is computed from the word times, one composition per language (`…-en`) |
| **motion-graphics shot ideas** (opening, camera, transitions, typography, outro) | `video-shotcraft` (installed in `.agents/skills/video-shotcraft/`, deliberately NOT linked as a skill — its own pipeline would compete with this one): read `references/shots/<group>/<card>.md` + tuned demo TSX in `demos/` — take the motion grammar, rebuild on the kit in the client's look; its own pipeline/modes/publish/music are not used here (this skill's rules win) |
| **assemble** shots, subtitles, text, SFX, music, layout | `src/kit/` (`buildTimeline`, `ShotTrack`, `ShotSubtitles`, `PopIn`, `AccentText`, `Sfx`, `Music`, `Split`, `beatPulse` …) |
| **check** the Studio preview plays smoothly (before every hand-over) | `check_studio.py <comp-id>… --fix` (fast: ~15 s per reel; makes the light preview copies with `make_proxies.py`, then reports errors, stalls, fps, black footage). `--full` only to hunt a stall: it plays in real time. Re-run after `prep_media.py`: an outdated copy is ignored and the heavy original plays |
| **check** layout before rendering | stills → `check_export.py <dir of stills>` (text in IG/TikTok/Meta UI zones) |
| **export** (only when asked) | `render.py --comp <id>` → `<name>.mp4`, exactly what the composition plays (posting and in-app music: the user, by hand) |
| **write a caption** | `caption_reel.py <reel folder> [--write]` |
| **register** a composition | `register_composition.py` |

Missing a capability, or did something by hand that a future reel will need
again? Grow the toolbox — **section 5**. Don't bury one-off logic in a session.

## 1. Pick the format

| User hands over | Format | Recipe |
|---|---|---|
| A script + many takes, one per script line (several attempts each) | **B. Scripted multi-take reel** — split-screen or cutaway | Recipe B below |
| One (or a few) raw talking takes, no script, "make a reel of this" | **A. Talking clip** = recipe B without a script | Recipe A |
| Trip/day footage: b-roll + some talking + voice-over | **C. Hand-built vlog** — `CHAPTERS` list | Recipe C |
| No footage — screenshots, text, product UI | **D. Pure JSX reel** | Recipe D |
| Footage (no/little talking) + a song, "make an edit" | **E. Music montage** — cuts and hits on the beat | Recipe E |

Unsure → ask. Mixed formats are normal — combine the recipes' tools (e.g.
script takes from B + b-roll mapped with `index_footage.py` + music cut with
`music_beats.py`), all assembled with `src/kit/`.

## 2. Recipe B — scripted multi-take reel (main workflow)

```bash
CLIENT=myclient; CLIP=20261017; C=public/$CLIENT/clips/$CLIP; SRC=src/$CLIENT/compositions/reel/$CLIP
```

1. **Footage in.** `mkdir -p $C/raw` and **move** the takes from `~/Downloads`
   (or wherever) into `$C/raw/`; copy the script txt into `$C/` too
   (e.g. `$C/reel-scripts-$CLIP.txt`). Keep original names (`IMG_9660.MOV`).
2. **Identify — fast pass** (background job; ~1 s per take: 76 takes ≈ 85 s;
   resumable). Small model, text only — enough to match takes to lines:
   `tools/video/transcribe.py --fast --hotwords "yourbrand.com" $C/raw --out $C/transcripts.json`
   (`--hotwords`: the client's brand/Latin names from the script, few words only.)
3. **Select takes:**
   `tools/video/select_takes.py --transcripts $C/transcripts.json --script $C/reel-scripts-$CLIP.txt --takes $C/raw $C/raw/_rejected --out $C/keep.tsv`
   → `keep.tsv` (CODE → take) + `takes_review.tsv` (every take with status/score/text).
4. **Review gate — stop and show the user.** List the `?` (low-confidence)
   rows, lines with no take, and any surprising pick (the latest take was
   rejected as incomplete). Edit `keep.tsv` with their answers. Never skip this.
   Clipped starts ("tap record and talk" — the capture began after the voice):
   `select_takes.py` rejects a take only when it starts on sound AND the
   transcript shows the first word lost or mangled (`!` if no clean take is
   left: say which lines need re-recording); `~` = starts on sound but the word
   looks intact (fine; listen if unsure). Audio alone over-flags — don't reject
   on it (2026-10-20: 11 sound-at-0 s takes, only 3 really clipped).
5. **Apply:** `tools/video/apply_takes.py $C/keep.tsv $C/raw` (`--dry-run`
   first if unsure). Renames keepers `<CODE>_IMG_xxxx.MOV`, moves the rest to
   `raw/_rejected/` — nothing is ever deleted; re-run after editing keep.tsv.
6. **Deep pass + prep media — keepers only, both in the background at once**
   (CPU whisper vs avconvert, they don't fight; ~7 s per take for the deep pass):
   `tools/video/transcribe.py --hotwords "yourbrand.com" $C/raw --out $C/transcripts.json`
   — large-v3 + word timestamps; `$C/raw` no longer holds the rejects, and the
   keepers' fast entries are upgraded in place (make_takes.py needs the words).
   `tools/video/prep_media.py --keep-names $C/raw $C/media` (HDR→SDR,
   1080w/short GOP, the original's fps — mandatory for iPhone footage). `make_takes.py` then
   writes that rate into takes.js as `FPS`: pass it on (`makeCutawayReel({ fps: FPS })`, register
   with `fps={r.fps}`); `check_cuts.py` reads it by itself. Frame counts you write by hand
   (camera ease/off/durF, overlay delays) are 30 fps frames — the cutaway engine scales its own;
   in overlays scale yours with `fps / 30`.
   Never deep-transcribe or prep the rejects: that's what made the 76-take
   session slow (~10 min of large-v3 + HDR conversion of 45 unused takes).
7. **Takes + subtitles:**
   `tools/video/make_takes.py --transcripts $C/transcripts.json --keep $C/keep.tsv --media $C/media --out $SRC [--fixes $C/fixes.json]`
   → `$SRC/takes.js` (audio-measured `from`/`to` per code; pauses ≥ 0.5 s inside a take
   become `cuts: [[a, b]]` jump cuts — two lines read in one take play without dead air;
   `cuts: []` keeps every pause), `$SRC/subs/<CODE>.json`,
   `$SRC/subs/index.js`. `fixes.json` corrects Whisper misspellings
   (`{"wrong": "right"}` or `{"*": {...}, "P2a": {...}}`; a key/value with
   spaces merges/splits words, e.g. `"yourbrand .com": "yourbrand.com"`).
   Read the subs against the script and add fixes, then re-run with
   `--force-subs`. Re-runs keep hand-tuned from/to/pos/zoom unless `--retime`.
   Fast order for long footage (10 min ≈ 4–5 min of machine time, 2026-12-15): `transcribe.py` on the RAW
   folder (GPU turbo + forced alignment) → `make_takes.py --media <clip>/raw --media-const stanimeros/clips/<CLIP>/media`
   (subtitles: all takes in one large-v3 run) → `find_flaws.py` → `check_cuts.py --fix` / `--listen` →
   `prep_media.py --keep-names --only <takes.js> <raw> <media>` (only the played ranges get picture; re-run
   with --force after the cut changes). Full prep of everything costs ~1.5× the footage's length — avoid it.
   Free talk (vlog, unscripted, long takes): run `find_flaws.py` on the takes.js, look at its sheet, and
   re-run make_takes with `--flaws flaws.json` (hesitations, restarts, stray sounds cut; review rows decided
   by eye/ear — cover a bad picture with b-roll, a drawn-out word by choosing another passage).
8. **Composition** — reuse the split-screen engine (below) or write a new one.
9. **Cut check:** `tools/video/check_cuts.py $SRC/takes.js --fix`, then run it
   again without `--fix` — it must exit 0. Repeat after every from/to/speed edit.
10. **Register:** `tools/video/register_composition.py --client $CLIENT --id $CLIENT-reel-$CLIP --export ReelVideo_$CLIP --import ./$CLIENT/compositions/reel/$CLIP/ReelVideo_$CLIP`
    (needs `ReelVideo_<CLIP>_DURATION` exported; skip if the client's
    `Root.jsx` already maps over a combos object).
11. **Self-check layout** with stills (`tools/video/render_frames.py --comp <id> --out <scratch dir> 15 90 300`
    or `npx remotion still`) and look at them — then tell the user which
    compositions to preview in Studio (`npm start`). Don't render.

### Script file format

A script file looks like this (`$C/reel-scripts-$CLIP.txt`):

```
H1  Your website loses customers every night.
H2  Nobody answers your messages after 9 pm?
I1  I build websites and automations for small businesses.
P1a Customers ask the same five questions every day.
P1b A chatbot answers them in seconds, in your tone.
C1  Send me a message and I'll show you how.
```

One take per line: `<CODE>  <text>`; everything else (headings, `[visual: …]`,
`[label: …]`, combo lists) is ignored by `select_takes.py`.
Codes: `H` hooks (0–3 s), `I` intro / what I sell, `P<n>a`/`P<n>b`
problem → solution pairs (two takes, one visual), `T` trust (max one per reel),
`C` CTA. A reel = combo like `H1 · I1 · P1 · P2 · P3 · C1`, ~20–30 s.
Record top to bottom, retakes right after each other — the last complete take wins.

### Engines

- **Split-screen** (visual top, talking take bottom): kit `Split` + `ShotTrack` + `ShotSubtitles` (not yet a kit engine — when you build one, add it to `src/kit/`).
- **Full-screen talking / cutaway** (talk → animation over the voice → talk, or all on camera with
  keyword pops): kit `makeCutawayReel` (`src/kit/cutaway.jsx`) — `VISUALS` (full-screen cutaways),
  `OVERLAYS` (graphics over a talking take), `spans` (one graphic pinned over several takes, e.g. a
  question card through the hook), `look` (client's
  `REEL_LOOK` from the client's widgets, e.g. `src/<client>/widgets/Brand.jsx`). Reply-to-a-comment
  reels: kit `CommentCard` + keyword pops.
  Explainer diagram (one picture that keeps growing under a voice-over, never a new slide per
  step): `board: { Component, from, to, half: [codes] }` — opaque over those takes (audio-only), the
  `half` codes put it in the top half with the face below (yellow seam, subtitles under it); the
  Component gets `split(frame)` to re-fit its drawing into the top.
  Editing layer (any talking reel on this engine): `grades` (grade_footage.py → grade.js, per-take
  color match + `look.vignette`) and `camera` — `punch` (≈1.08 on every 2nd shot, so jump cuts read as
  camera changes), `keys` (zoom on the face on a word: gentle pushes 1.1–1.2 in the body, a snap 1.3 on
  the hook's punchline), `fx` (hook only: light `zoomIn` + whoosh on frame 0 — frame 0 must still show
  the face — `shake` + `rgb` + `flash` + impact on the punchline word; silent `whip`/`leak` out of the
  hook). Look at stills of frame 0 and every fx frame.
  **Vary the style per reel (user's rule, 2026-10-26):** reels of the same day/feed must not share
  one preset — pick a different move set each time: punch-ins + snap/shake/rgb + impact
  (20261020 `-v4-excel-fx`) vs slow drifts in/out + `zoomOut` intro + a `sound`
  swell peaking on the punchline (`sfxFrom`) + `bounce`/pull-out (`-v5-small-fx`). Kinds (kit `fx.jsx` header has params): camera moves zoomIn, zoomOut,
  shake, whip, bounce; WebGL looks from Remotion's own `@remotion/effects` on the footage (inside
  TalkCamera the kit Shot renders `@remotion/media` <Video>, which takes `effects`): leak (keep
  `amt` ≤ 0.16 — 0.5 floods the whole frame orange), rgb (chromatic aberration), zblur, shine (light
  sweep), glow (bloom); flash; sound. `tvSignalOff` is TV colour bars, not a glitch — not used.
  ~70 more shaders are in `node_modules/@remotion/effects` (index: its package.json exports). **No rotations** (user's rule) — never rotate the footage.

Both take `takes.js` + `subs/` from `make_takes.py` and a map per script code.
Next split-screen reel: move that engine into `src/kit/` and import it, don't copy the folder.

**A/B versions (user's rule):** every brief has alternative hooks / endings / CTAs, and every reel
folder exports several `VERSIONS` that each change ONE thing (`-v1a-…` base, `-v1b-…-hook`, `-v1c-…-cta`).
Takes are only ever from that day's recording session (mic, voice, light, clothes must match) —
never mix in an earlier day's take. **Every version opens on a talking take** (voice + face from
frame 0) — the hook grabs attention with the person; cards/text go over that footage, never a
silent intro card or animation first.

**Writing a brief / shot list** (from artemisln/edit-reel `shot-list`): write the decision, never a
choice — no "or", "either", "your choice"; every typed string in a copy-paste block, every setting with
its value and a one-clause why. Every line that needs a visual gets a **must be visibly true** check
someone could verify by pausing ("prompt text visible, not empty"; VO says "it changes instantly" →
before AND after both on camera). Recording order is listed separately from video order (a "result
first" hook is filmed last). Each take ≤ 90 s, never film dead time (stop during a 2-minute wait),
2 s held on every end state. Name the one fragile beat and what to do if it reads weak.

## 3. Other recipes

**A. Talking clip** (one or a few talking takes, no script): recipe B
steps 1, 6, 7, 9–11 — `transcribe.py` (deep) → `prep_media.py --keep-names` →
a `keep.tsv` you write by hand (`T1\t<take stem>` per take, in order; a
`<start>-<end>` range takes part of a take) → `make_takes.py` (pauses become
jump cuts) → read the subs, add `fixes.json` → a composition from `src/kit/`
(`buildTimeline` + `ShotTrack` + `ShotSubtitles` + `AccentText` hook) or the
cutaway engine → `check_cuts.py --fix` → register → stills.
Hook text: written from the whole transcript, ≤ 6 words, `{accent}` word; it must
not contradict what is said on screen at that moment (tease, don't spoil).

**C. Hand-built vlog**: `prep_media.py <src_dir> $C/media`
(numbers `NN_` by recording order) → `index_footage.py $C/media --transcribe`
and read the overview pages (talking vs b-roll vs photos, what each shows) →
label what you'll use → pick in/out points with `contact_sheet.py --scenes`,
`cut_sheet.py` and `find_pauses.py`, write `CHAPTERS` of b-roll `{src,from,to}`, talking
`{src,from,to,subs}` (subs from `transcribe.py <media> --subs-out …`) and image
`{img,dur,zoom,pan}` shots; voice-over takes as talking shots with audio over
b-roll. `check_cuts.py <ReelVideo jsx> --fix` (add `--all` for b-roll with
audio), `register_composition.py`.

New vlogs: assemble with `src/kit/` (`buildTimeline` + `ShotTrack` +
`ShotSubtitles` + `Music`) instead of copying a 380-line composition.

**E. Music montage**: `index_footage.py` (map + label) → `music_beats.py <song>
--fps 30 --json beats.json` (start the track at a `drops`/`loudest` time) →
pick shots with `contact_sheet.py --scenes` (prefer moments with motion) →
give each shot a length of N beats (`beat_frames` differences) so every cut
lands on a beat, the hook/first hard cut on a drop → `buildTimeline` with
`durF` per shot + `beatPulse` for punches/zooms on downbeats + `Music
startAt` → stills. Talking parts inside a montage still go through `check_cuts.py`.

**D. Pure JSX reel** (product/app promo): capture the real app first with
`capture_app.py` — read the app's routes from its source if available (don't
click around guessing), `login` once (user logs in; keep the browser open if
the login doesn't survive a restart), `inspect` a route to find selectors,
then `shot` routes / `run` a steps file (typing a question, waiting for the
answer with `wait_for`/`wait_gone` on the app's loading indicator, scrolling
inner panes). The captures are REFERENCE: rebuild the app UI as an animated
look-alike in `src/<client>/widgets/` (user prefers it over raw screenshots —
crisper, and typing/answers/sliders can animate; icons from `lucide-react`), with the real content. Mind side
effects (sending a chat uses the account's message quota; ask first). Then write the composition from `src/kit/` (text, motion,
audio, layout) plus the client's `widgets/Brand.jsx` pieces, export `<Name>_DURATION`,
`register_composition.py`, stills for a layout check. See the
`remotion-best-practices` skill for Remotion APIs.

When the user asks for a render: `tools/video/render.py --comp <id>` → `out/<client>/reel/<name>/<name>.mp4`,
exactly what the composition plays. Write the post's `caption.txt` into the same folder
(`caption_reel.py <folder> --write`) when asked. `--preview` = quick half-res check.
No music is added by the tools: the user posts by hand and adds music in the apps. A composition
carries a song only when the song *is* the edit (recipe E montage, a meme remake on its beat — kit `Music`).

## 4. Rules

- **Run `check_cuts.py` after any cut/trim/gap/speed edit** and get exit 0.
  Whisper word ends land 0.1–0.5 s early and the old check never caught a
  clipped final syllable — the user's recurring complaint.
- **Last take of each line wins; review `select_takes` output with the user
  before `apply_takes`; never delete footage.** `public/*/clips` is gitignored,
  so a deleted take is gone for good. Rejects go to `raw/_rejected/`.
- **Don't render unless asked** — the user previews in Studio. Stills
  (`npx remotion still`, `render_frames.py`) for your own layout checks are fine; look at them.
- **Music: none by default.** Reels are exported without music; the user posts them by hand and adds
  music in Instagram/TikTok. Only a montage / meme whose cuts follow a song bakes that song in (kit
  `Music`), and only when the user hands it over or asks for it. Never post or upload anything.
- **iPhone footage is HLG/Dolby Vision HDR** → always `prep_media.py` before
  Remotion uses it (else washed-out colors and black flashes at cuts). Every
  `<Sequence>` of video gets `premountFor`, media gets `pauseWhenBuffering` —
  see the `remotion-smooth-playback` skill.
- **Look before you decide**: in/out points, shot choice and layout are
  decided from sheets/stills you actually opened (`contact_sheet`, `cut_sheet`,
  `index_footage`, `render_frames`), not from timestamps alone.
- **Heavy tools queue themselves** (`_heavy.py`: one at a time on the machine, low priority), so several agents can
  start them freely; "queue: waiting for …" is normal, don't kill or restart it. Raw `npx remotion …` / long
  ffmpeg / a session script that loads a model: through `tools/video/run_queued.py <command…>`.
- **Long jobs (transcribe, prep_media, render) run in the background** and you
  wait for the harness's task-done notification. Never write `while pgrep -f <name>`
  wait loops — the pattern matches the waiting shell itself and never exits.
- **Sound effects: few, quiet, never the same file twice** for accents in one reel (makeCutawayReel
  warns `[Sfx] repeated`; a bubble feed's one UI pop per bubble is the exception). 4–5 accents max,
  each on a word or a real cut; whoosh/swell/riser only in the hook.
- **On-screen text must be timed and readable**: every text/visual appears on the
  spoken word it illustrates (cue a word that is really in the subtitles — «5», not
  «πέντε») and stays up ≥ 0.5 s + 0.06 s per character (min 1 s). Text that lands at
  the end of a take must carry over the cut (kit `makeBubbleFeed` does both and warns:
  run `npx remotion compositions src/index.jsx | grep BubbleFeed` → must print nothing).
- **Platform UI covers parts of the frame** (IG Reels top 250 / bottom 380 / right
  rail 140 px; TikTok top 220 / bottom 480 / right 140; Meta Reels ads top 269 /
  bottom 672 / sides 65 — ads are the tightest) — keep titles,
  labels, subtitles, CTAs out (`SAFE` in `src/kit/layout.jsx`; exact zones in
  `check_export.py`). Check stills with `check_export.py` before rendering.
- **Every export is checked**: `render.py` normalizes to −14 LUFS and runs
  `check_export.py`. Read every WARN, open the `.check.jpg` sheet, fix what is
  yours (overlay text in a zone, dead air, black/frozen frames) and tell the
  user about the rest (e.g. a sign in the footage) — never hand over an export
  with unexplained warnings.
- **`src/` is locked read-only** (`tools/video/lock_sources.py`) so Remotion Studio can't save drags into
  the code. Run `tools/video/lock_sources.py unlock` before editing and `lock` when you hand over. If a
  reel suddenly starts late / is blank, look for Studio-injected props (`from={…}`, `hidden`) in its JSX.
- **Font family names are global** across all clients (every `Root.jsx` loads together in Studio):
  give a client's fonts its own family name (`loadLibraryFonts("acme-fonts", [["Acme Inter", …]])`),
  never a plain shared name like "Google Sans" — two clients declaring one family with different
  files makes text metrics depend on load order.
- New compositions go in the client's `src/<client>/Root.jsx` (collected by `src/index.jsx`; never
  register client reels in `src/index.jsx` itself — it is public) — use
  `register_composition.py`, don't hand-insert duplicates.

## 5. Grow the toolbox (every reel leaves it better)

Each new video should make the next one faster. While working and before you
hand over, ask: *what did I write inline, repeat, or work around that the
next agent will need again?* Turn that into a tool or kit piece — general,
small, consistent — and tell the user what you added.

**Where it goes**
- Processing footage/audio/files (Python only, runs outside Remotion) →
  `tools/video/<verb>_<object>.py` (`find_pauses`, `cut_sheet`, `music_beats`).
  New tools are always Python; the only shell script is `setup_env.sh`.
- Something compositions draw or animate → `src/kit/<area>.jsx`
  (timeline, media, subtitles, text, audio, layout, motion) and export it
  from `src/kit/index.jsx`.
- A client's look (colors, cards, which fonts/logo it uses) → `src/<client>/widgets/`,
  never in the kit. The asset files themselves (music, sounds, logos, fonts) live in
  the shared `public/library/` — add new ones there, not in a client folder.
- A reel-specific visual stays in its composition folder until a second reel
  wants it; then generalize it into the kit.

**Before adding: extend, don't duplicate.** Check `tools/video/README.md` and
`src/kit/index.jsx`. If a tool almost does it, add a flag/mode (e.g.
`transcribe.py --fast`, `contact_sheet.py --scenes`) instead of a sibling tool.
Shared logic goes in the helpers (`_audio.py` sound/speech, `_frames.py`
picture/sheets), never copy-pasted.

**General, not this-video:** no hard-coded client, clip, file name, language or
duration — take them as arguments/props with sensible defaults (`--lang el`,
`fps` from `useVideoConfig()`). If it only makes sense for one reel, it isn't a tool.

**Tool contract (CLI)** — every tool:
- module docstring = its `--help`: one-line purpose, usage
  line, inputs, outputs, how it decides (thresholds and why);
- explicit paths in, explicit outputs (`--out`, `--json`); prints a one-line
  `✓ …` summary; exits non-zero on failure; safe to re-run (resumable/idempotent);
- never deletes or overwrites footage (moves to `_rejected/`, dry-run first);
- Python only (no new shell/Swift/etc.; `setup_env.sh`, the venv bootstrap, is
  the one shell script); a tool with third-party deps does `import _venv` first
  (re-exec under `.venv`, deps in `requirements.txt`), stdlib-only tools may skip it;
  all args are flags/positionals (never env vars); executable with a `#!/usr/bin/env python3` shebang, invoked as
  `tools/video/x.py …`; works from any cwd (repo files via `_paths.ROOT`, never the cwd);
- visual output = a labeled JPG sheet (via `_frames.py`) the agent opens with Read;
- fast by default (decode low-res, batch, one pass); heavy mode behind a flag.

**Kit contract (Remotion)** — every component: client-agnostic props with
defaults (colors/fonts passed in), `fps` from `useVideoConfig()`, media with
`premountFor` + `pauseWhenBuffering`/`pauseWhenLoading`, frame math through
`timeline.js`/`motion.js` (must agree with `check_cuts.py`), a header comment
with a usage example.

**Done means**
1. tested on real footage/compositions (sheets opened, stills
   compared; a refactor of an existing reel must render identical stills);
2. `tools/video/README.md` row in the right capability section (or the kit
   list there and in `src/kit/index.jsx`), and a row in this skill's §0 table
   if it's a new "I need to…";
3. a recipe here updated if it changes how a format is made;
4. named in your hand-over message ("added `x.py` — does y").

Keep it clean: no pipelines that chain tools (recipes in this skill do that),
no dead tools — when a tool is superseded, remove it and update the docs in
the same change.

## Client look and captions

Brand (colors, fonts, filter), music taste and caption style per client:
`public/<client>/briefs/content-style.md` (+ `profile.md`); components in
`src/<client>/widgets/`. `caption_reel.py` reads the briefs.
