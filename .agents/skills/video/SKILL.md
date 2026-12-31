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

# Reels — formats, recipes, rules

A reel = a Remotion composition (1080×1920, the footage's own fps: 30 or 60) in `src/<client>/compositions/reel/<CLIP>/`,
footage in `public/<client>/clips/<CLIP>/` (gitignored, no backup), output in `out/<client>/reel/<CLIP>/`. `<CLIP>` = the date
(`20261017`, or `20261223-four` for another reel of that day).

- **Tools**: `tools/video/README.md` lists them all, `--help` has the details. Small and single-purpose, no pipelines.
- **Kit**: `src/kit/index.jsx` lists the Remotion parts, each file's header has a usage example.
- **Client**: read `public/<client>/briefs/` (profile, content-style) and `src/<client>/widgets/` before designing anything.
- `.venv` broken (moved repo, missing module)? `bash tools/video/setup_env.sh`.

This file holds what the tools don't say: which format, in what order, and the rules. One rule lives in ONE place: numbers in the
code that applies them, taste in §4. If two notes disagree, the user's latest instruction wins; fix the older one on the spot.

## 1. Pick the format

| User hands over | Format |
|---|---|
| Talking takes (with or without a script) | **Talking + cards**, the default: kit `makeTalkCardsReel` (§3) |
| Talking takes + "a picture for every line" | **Picture per line**: kit `makeImageBoard` (§3) |
| Someone else's clip to react to | **Reaction**: half and half (§3) |
| An app or a concept, no voice | **Silent app demo** (§3) |
| Trip/day footage + some talk | **Vlog** (§3) |
| Text/UI only, or a voice-over | **Pure JSX** (§3) |
| Footage + a song | **Montage** on the beat (§3) |
| "The year / everything so far" + one quiet shot | **Look-back cloud**: kit `ClipCloud` (§3) |
| "Like this reel" / a link that worked | `study_reel.py <link> --out <scratch>`, open its sheet, name the format above that fits, copy lengths, order and text placement (never clips or wording) |

Start from the format's kit piece, not from a copy of an old reel and not from a blank file. A named reference reel is
always studied BEFORE building.

## 2. Recipe: talking takes → reel

```bash
CLIENT=myclient; CLIP=20261017; C=public/$CLIENT/clips/$CLIP; SRC=src/$CLIENT/compositions/reel/$CLIP
```

1. **Footage in**: move the takes to `$C/raw/` (original names), copy the script to `$C/reel-scripts-$CLIP.txt`.
2. **Know what was said**: `transcribe.py $C/raw --out $C/transcripts.json` — once; everything below reads it.
   - *Script, many takes*: `select_takes.py --transcripts … --script … --takes $C/raw $C/raw/_rejected --out $C/keep.tsv`.
     Decide the `?` rows yourself and read how every kept take ENDS (a cut-off take isn't marked): the LAST complete take of a
     line wins, small wording drift is fine. Ask only when a line has no usable take; then
     `apply_takes.py $C/keep.tsv $C/raw` (rejects move to `_rejected/`, nothing is deleted). Report the mapping in a line or two.
   - *Free talk*: skip selection. Read the transcript and write keep.tsv rows `CODE<tab>take<tab>start-end`: ONE continuous
     passage per idea, starting and ending where the speaker really did, no main word repeated in neighbouring lines.
3. **Takes + subtitles**: `make_takes.py --transcripts … --keep … --media $C/raw --media-const $CLIENT/clips/$CLIP/media --out $SRC
   --order <codes as played>` (short takes: prep first and use `--media $C/media`). One run closes every pause, cuts coughs, held
   vowels and «εμ» in free talk, writes the subtitles and checks every cut: it must exit 0. Look at its `?` rows: `end` is fine only
   when the next take goes on from there. Read the subs against the script, put misspellings in `fixes.json`, re-run with
   `--fixes … --force-subs`. After an edit by hand: `check_cuts.py $SRC/takes.js --fix`.
4. **Free talk**: `find_flaws.py --takes $SRC/takes.js --transcripts … --sheet <dir>`, open the sheet: no look-down at the script and
   no restart may play. Mark what goes (`"fix": "cut"`, `"manual": true`), then `make_takes.py … --flaws $C/flaws.json`. A bad picture
   under good sound: cover it.
5. **Media**: `prep_media.py --keep-names --only $SRC/takes.js $C/raw $C/media` (HDR → SDR, only the played ranges; `--force` after
   the cut changes). Then `grade_footage.py` and open its sheet (cards also need its
   face positions). In a bright room it comes out too dark: keep its white balance and face, set `exposure: -0.12, shadows: 0.02`.
6. **Composition** (§3), then `register_composition.py`.
7. **Look**: `render_frames.py --comp <id> --out <dir> --sheet <frames…>` at frame 0, every card and every cut; open the sheet.
   `check_export.py <dir>` for text under the platforms' UI. `[TalkCards]` / `[BubbleFeed]` / `[camera]` warnings must be gone.
8. **Preview**: `check_studio.py <id> --fix`, then tell the user which id to open. Don't render.

**Script file**: one take per line, `<CODE>  <text>`; other lines (headings, `[visual: …]`) are ignored. Codes: `H` hooks, `I` intro,
`P<n>a`/`P<n>b` problem → solution, `T` trust, `C` call to action. ~20–30 s. Record top to bottom, retakes right after each other.
**Writing a brief**: decisions, never choices ("or", "your choice"); exact on-screen strings; per visual what must be visibly true when
paused; recording order apart from video order; takes ≤ 90 s. Always write alternative hooks and endings to record.

## 3. Formats

**Talking + cards** (`src/kit/talkcards.jsx`): give it codes, the hook's word, a list of cards and optional full-screen
`cutaways`. Layout, card timing, zoom limits and sounds are locked in it: don't override them per reel. Vary reels of the same day
with `moves` and with what the cards draw. A card adds something (a number, a name, steps, a drawing); one that repeats the spoken
words is left out. Where the voice explains a mechanism, draw it as a cutaway. Needs more freedom (a growing `board`, `spans`, own camera
keys)? `makeCutawayReel` underneath; its header documents them.

**Picture per line** (the @foolish.liam look): `makeImageBoard(items, { card })` as the `board` of `makeCutawayReel`; settings in stanimeros
20261223 (`SERIES_LOOK`, `SERIES_BOARD`). Pictures in one style: `gen_images.py` (OpenAI) or `fetch_images.py` (free licences).

**Reaction**: 4–5 recent clips of real people, 15–20 s each, strong pictures; the clip on one half with its own sound (`FitShot`),
the user on the other; reference stanimeros 20261219. Mac-camera footage is flipped to match iPhone takes.

**Silent app demo**: themed hook title, one camera that zooms into a still phone and back, UI rebuilt in JSX. Reference stanimeros
20261211-banking, 20261212-zara.

**Vlog**: `index_footage.py` (open the overview, `--label`) → in/out from `contact_sheet.py --scenes` and `cut_sheet.py` → `buildTimeline`
+ `ShotTrack` + `ShotSubtitles`, b-roll over voice where it is first mentioned. Plain cuts. `track_object.py` for a drone that is a dot,
`make_timelapse.py` for a long build. `check_cuts.py <jsx> --fix`.

**Pure JSX** (product, services, launch): scenes cut on the voice's word times. Voice: one recorded read (recipe §2 from step 2), or
`voiceover.py` (`--dry-run` first; client voice in `briefs/voice.json`). It must look like After Effects: titles letter by letter (`SplitText`), a
moving background (`backdrop.jsx`), hits, a locked-off camera, something new every 1.5 s. Rebuild the client's real UI from its source;
`capture_app.py` screenshots are reference only (a chat message uses the account's quota: ask first). Websites: `ScrollPage` columns,
not a phone scrolling up and down. Shot ideas: `.agents/skills/video-shotcraft/references/` if installed (ideas only). Several languages: one
scene set, timeline computed from each language's words (stanimeros 20261028).

**Montage**: `music_beats.py <song> --fps N --json` → shots N beats long, first hard cut on a drop, `beatPulse` for hits, kit `Music`.

**Look-back cloud**: `ClipCloud` (`src/kit/clipcloud.jsx`): a locked-off night shot small in the dark, ~40 clips hanging in 3D space, the camera
flying through them, the shot left alone. Clips: `ig_publish.py download` for the account's own posts → `tiles.tsv` → `make_tiles.py`. Spread the tiles' `z`
(0.35–1.5: foreground, middle, far); one distance looks like a flat collage being zoomed. No voice; the user adds music in the app. Reference stanimeros 20261231.

## 4. Rules

**Speech**
- The pause rule is in `tools/video/_takes.py`: pauses ≥ 0.3 s are closed to 0.2 s, 0.15 s before the first word, 0.3 s after the last.
  Tools import it; never type other numbers into a reel. `check_cuts.py --fix` only moves edges that clip a word.
- The transcript's word ends can be 0.1 s or more off: never set an edge from them. End only where the speaker stopped; `midEnd` inside a
  sentence only when the next take goes on from that second.
- Takes come from that day's session only. Never freeze a frame, not even at the end.

**Picture**
- Opens on the person talking, voice and face from frame 0; the hook makes the viewer ask something. (Except silent and pure JSX reels.)
- Footage always fills the frame: no bars, no rotation, no far zooms (≤ 1.2 on a face). A voice-over take's picture never shows.
- Two reels of the same day never share a move set.
- Client-facing copy: no "βαριέμαι" lines, no disclaimers.

**Text**
- Appears on the spoken word it illustrates (a word that is in the subtitles) and stays ≥ 0.5 s + 0.06 s per character, carrying over cuts.
- Never on the face. Outside the platforms' UI (`SAFE` in `layout.jsx`, zones in `check_export.py`).
- Font family names are global across clients: give each client its own (`loadLibraryFonts("acme-fonts", …)`).

**Sound**
- 2 sounds in the hook, then one same sound per real transition. Nothing else, never on the end card. Pick by meaning
  (`sounds.js`), loudness as `db` relative to the voice.
- No music, no posting: the user does both by hand in the apps. Only a montage or meme cut to a song carries that song.

**Versions**: one finished version per reel, plus the recorded alternative hooks/endings as a one-line switch at the top of the file.
A/B versions only when asked.

**Files and machine**
- Never delete footage. Rejects go to `raw/_rejected/`; `clean_old.py` only when the user asks.
- Don't render unless asked: `render.py --comp <id>`, then read every WARN and open the `.check.jpg`. `caption_reel.py` when asked.
- Trial reels only when asked: `make_variants.py` (prefer a different first line over a cosmetic change), then
  `ig_publish.py publish … --trial manual`. Show video + caption and get the user's OK before every `--yes`.
- `src/` is read-only so Studio can't write into it: `lock_sources.py unlock` → edit → `lock`. A reel suddenly late or blank: look
  for Studio's injected `from={…}` / `hidden`.
- Compositions go in the client's `Root.jsx`, never in the public `src/index.jsx`.
- Heavy tools queue themselves; run long ones in the background and wait for the notification, never a `pgrep` loop. Raw
  `npx remotion` / long ffmpeg: through `run_queued.py`.
- Every video `<Sequence>` gets `premountFor`: see the `remotion-smooth-playback` skill.

## 5. Grow the toolbox

Did something by hand that the next reel needs again? Make it a tool or a kit piece, and say so in the hand-over.

- **Where**: footage/audio/files → `tools/video/<verb>_<object>.py`; something drawn → `src/kit/`; a client's look → `src/<client>/widgets/`;
  one reel's visual stays in its folder until a second reel wants it. Shared assets → `public/library/`.
- **Extend before adding**: a flag on an existing tool beats a sibling. Shared logic: `_takes.py` (takes.js, pause rule), `_audio.py`,
  `_frames.py`, `_text.py`. Never parse takes.js or repeat a threshold elsewhere.
- **Tools**: Python only; the docstring is the `--help` (purpose, usage, how it decides); explicit paths; one `✓` line; non-zero exit on
  failure; safe to re-run; never touches footage; `import _venv` first; heavy ones call `_heavy.heavy()`; pictures as a labelled sheet.
- **Kit**: no client names, colors and fonts as props, fps from `useVideoConfig()`, a usage example in the header.
- **Done** = tested on real footage, identical stills for a refactor, README row and `index.jsx` line updated, superseded code and notes
  removed in the same change.
