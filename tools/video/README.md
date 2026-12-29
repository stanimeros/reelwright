# tools/video — the agent's video toolbox

Small, general, single-purpose CLI tools grouped by what they let you do:
**see, listen, map, cut, prepare, assemble, finish**. No pipelines: pick the
tools the reel needs (the `video` skill has recipes per format). Every tool
has `--help`, takes explicit paths, exits non-zero on failure, and is safe to
re-run. Python tools re-exec themselves under the project venv (`.venv`), so
`tools/video/x.py` works from any shell.

Setup once (or after moving the repo): `bash tools/video/setup_env.sh`
(uv venv + `requirements.txt` incl. pyobjc Vision for OCR; needs ffmpeg, avconvert on macOS, claude CLI).
It is the only shell script here — every tool is Python.

Visual tools write JPG sheets — **open them with Read and look**; the numbers
alone don't show a blink, a bad frame or text off-screen.

## See (look at footage / renders without playing them)

| tool | does | use |
|---|---|---|
| `contact_sheet.py` | labeled thumbnail grid of one video: evenly spaced, every N s, at given times, + a frame after each scene change | `<video> [--count 12 \| --interval 2 \| --at 1.5,3] [--scenes] [--from --to] [--out]` |
| `track_object.py` | the path of one small moving object (drone, ball, pet) in locked-off footage → JSON for kit `TrackShot`, which zooms in and follows it | `<video> --from --to --start X,Y --out track.json [--ignore x0,y0,x1,y1] [--sheet]` |
| `study_reel.py` | takes a reel that worked apart (link via yt-dlp, or a file): hook, cuts and shot lengths, speech pace, face placement, on-screen texts with their times + a sheet with one frame per shot, to copy its structure | `<link\|file> --out <dir> [--lang el] [--no-speech]` |
| `index_footage.py` | catalogue a whole folder (video + photos): duration, orientation, speech %, big-face %, motion, scene changes, per-file strip + overview pages; labels you assign are kept | `<dir> [--transcribe] [--hotwords]` · `<dir> --label <file> "beach, sunset"` |
| `cut_sheet.py` | every cut candidate (the pauses, or `--cuts` you give) as a row: frames before/OUT/IN/after, words either side, voice envelope with the cut shaded, jump score | `<media> [--words transcripts.json\|subs.json] [--cuts "2.4-3.1,7.5"] [--min 0.6]` |
| `render_frames.py` | stills of a composition at given frames (layout check) | `--comp <id> --out <dir> <frames…>` · `--sheet` (one labeled grid JPG) · `--entry` (a file that registers only your reel); one bundle for all frames, so ask for them in one call |
| `check_studio.py <id>… [--fix] [--full]` | fast check that the Studio preview plays (~15 s per reel): errors, stalls, frames shown per second, footage without a light copy, black footage inside a take (says so when it could not check). `--fix` makes the light copies first; `--full` plays the whole reel in real time |
| `make_proxies.py <media dir or file>…` | light 540 px copies in `media/_preview/`, played only by the Studio preview (kit `previewSrc`); renders and stills use the originals |
| `check_export.py` | pre-publish QA: text inside IG/TikTok/Meta UI zones (Apple Vision text boxes) + side edges, loudness (−14 LUFS target) / true peak / clipping / dead air, black & frozen frames, format. Prints WARN lines + a sheet of flagged frames. `render.py` runs it after every render; on stills it checks layout before rendering | `<mp4> [--platform ig\|tiktok\|meta\|all] [--strict]` · `<still.png\|dir>` |

## Listen (speech, pauses, music)

| tool | does | use |
|---|---|---|
| `transcribe.py` | faster-whisper, ffmpeg decode, hallucination flags, onset-snapped first word. `--fast` = small model text-only identification (~1 s/take); default = large-v3 with word timestamps (subtitles); `--hotwords` for brand names; silence ≥ 1 s skipped by VAD (long b-roll clips cost only their talk), `--no-vad` to decode all; deep pass writes hesitations out («εεε», filler prompt, `--no-fillers` = off) and keeps word confidence `p`; Greek words are force-aligned to the sound (`s0/e0` = whisper's, `a` = score), `--align-only` re-aligns existing transcripts | `<dir\|files> --out transcripts.json [--backend auto\|mlx\|cpu] [--model large-v3]` (batch, resumable; fast entries upgrade in place; Apple GPU via mlx-whisper, deep pass = large-v3-turbo) · `<media> --subs-out subs.json` (3-word chunks) |
| `find_pauses.py` | padded dead-air ranges between words (safe jump cuts) | `<media> [--min 0.6] [--pad 0.08] [--json]` |
| `music_beats.py` | tempo, beat grid, bars, energy sections, drops, loudest 15 s — for cutting/animating on the music | `<audio> [--from --to] [--fps 30] [--json] [--plot]` |

## Map (which file is what)

| tool | does | use |
|---|---|---|
| `select_takes.py` | match takes to script lines (or cluster without a script); keep the last complete take per line; flags low-confidence picks; rejects takes whose recording started late (sound at 0 s AND the transcript shows the first word lost/mangled — `_audio.clipped_start`), marks other sound-at-0 s starts `~` (listen) | `--transcripts --script --takes raw raw/_rejected --out keep.tsv` → + `takes_review.tsv` |
| `apply_takes.py` | rename kept takes `<CODE>_<name>`, move the rest to `_rejected/` (never deletes) | `<keep.tsv> <takes_dir> [--dry-run]` |

## Cut (in/out points that never clip a word)

| tool | does | use |
|---|---|---|
| `make_takes.py` | `takes.js` (audio-measured `from`/`to` per code) + `subs/<CODE>.json` + `subs/index.js`; a keep.tsv row may carry a `<start>-<end>` range to take one line out of a continuous voice-over read; pauses inside a take are closed by the one pause rule (`_takes.py`) as `cuts` / `trims` (`buildTimeline` plays the parts back to back); `--flaws` applies find_flaws.py's cuts (held-vowel trims go to `trims: [[a, b]]`) and rewrites those subs; subtitles are transcribed from each take's own audio (cached `slices.json`) and chunked as phrases; hesitations («εεε») never open/close a take nor show in subtitles | `--transcripts --keep --media --out <src comp dir> [--fixes fixes.json] [--flaws flaws.json] [--retime] [--force-subs]` |
| `find_flaws.py` | bad moments inside the kept takes: look-downs (eyes off the lens reading the script — head tilt: face box lower and smaller than the reel's usual eye-line; eyes-only glance: the eye area differs from the take's usual lens look; suggested `cut`), hesitations, restarts (first attempt cut, last kept), held sounds («εεε», «ααα», drawn vowels — from the sound, `_audio.held_runs`), noise (throat-clears), untranscribed sounds → `fix: cut`; `"manual": true` entries survive a re-scan; drawn-out words, low-confidence words, face out of frame, blur, jolts → `fix: review`; sheet = frames + voice envelope per flaw | `--takes takes.js --transcripts transcripts.json [--out flaws.json] [--sheet dir] [--pad 0.2]` · `<media> --transcripts … [--from --to]` |
| `check_cuts.py` | verify every cut against the real voice (starts, ends, pause cuts in takes.js, frame rounding + speed); `--fix` moves bad ones; a take that starts on sound at 0 s can't be fixed — it says so (listen, drop it if the word is cut); `midEnd: true` on a take = deliberate cut inside a sentence (reported, not fixed); a pause cut ending inside speech is an error; it never reopens a closed pause; with an aligned transcript it hears the start/end of every played part (CTC ear, ~10 s per reel) and compares with the subtitles — a clipped last word or a fragment fails; `trims` (cuts inside a held vowel) are reported, never moved | `<takes.js\|ReelVideo*.jsx> [--fix] [--all]` — run after ANY cut edit, must exit 0 |
| `check_flow.py <takes.js> --transcripts … [--order CODES]` | does the talk still flow: takes that stop inside a phrase, no air after the last word, pauses left open, trims that drop words. Reports only |

## Prepare media

| tool | does | use |
|---|---|---|
| `capture_app.py` | real phone-sized (393×852 @3x → 1179×2556) screenshots of a web app, logged in: `login` (visible browser, persistent profile in gitignored `.auth/<host>/`; leave it open and the other commands attach to it, for session-only logins), `inspect` (screenshot + visible text + clickable elements), `shot` (`--full --reveal` scrolls the page first so scroll-triggered sections show, `--tile N` slices it for kit `ScrollPage`, `--dismiss <sel>` clicks a cookie banner), `run` a JSON step list (goto/click/type/press/wait_for/wait_gone/wait_idle/scroll/shot/mark; every goto waits for the route to load). `--video` = low-res timing reference only | `login <url>` · `inspect <url> --out` · `shot <url>… --out [--full --reveal --tile 4000]` · `run steps.json --out [--video]` |
| `gen_images.py` | a reel's pictures generated with the OpenAI Images API in ONE shared style (`prompts.json`: `style` + per-name `prompt`/`aspect`), saved small (900 px JPG) + `generated.json` record + `generated_sheet.jpg`; idempotent, `--only x --force` re-rolls one, `--dry-run` shows the prompts. Key: `OPENAI_API_KEY` (env or `.env`) |
| `fetch_images.py` | freely licensed photos from Wikimedia Commons for a picture-per-line reel: `search` (PD / CC0 / CC BY / CC BY-SA only, candidates + numbered sheet to choose by eye; backs off on Commons "too busy" / HTTP 429), `pick` (copies one, records title/author/licence in `credits.json`), `credits` (caption-ready credit block) | `search <name> "<english query>" --dir <clip>/images` · `pick <name> <k> --dir …` · `credits --dir …` |
| `prep_media.py` | HDR→SDR (avconvert), 1080w / the original's fps (`--fps source`, default; 60 stays 60) / GOP ½ s / faststart, photos capped 2560 px — mandatory for iPhone footage before Remotion | `[--keep-names] [--fps source\|N] <src_dir> <media_dir>` (default names `NN_` by recording order) |
| `make_timelapse.py` | squeeze long footage (one or many clips, e.g. 90 min of building something) into one short timelapse at constant speed (keyframe-only decode: 90 min of 1080p60 HEVC ≈ 2 min), HLG kept for prep_media; + a time map (output frame → file, source time, wall clock) for a clock overlay and a sheet | `<clips…> --out <dir>/build.mov [--duration 20] [--trim NAME=a-b] [--cut NAME=a-b] [--map] [--sheet]` → `prep_media.py <dir> <media>` |
| `sfx_levels.py` | measure every library sound's loudest moment (peak momentary LUFS) → `src/kit/sfx_levels.js`, so kit `<Sfx db={-9}>` places an effect in dB relative to the voice (the files differ by ~26 dB; a raw volume can't be compared). Re-run after adding sounds. `--audition` = one level-matched mp3 of the library (start time of each printed) to compare sounds by ear | `[--dir public/library/sounds] [--js src/kit/sfx_levels.js]` · `--audition <mp3> [--match gen-,edit-reel-] [--db -12]` |
| `make_sfx.py` | synthesize the CC0 accent set (ding, success, fanfare, buzzer, alert, undo, tick, swoop-up, pop, swish, thock, thud, subdrop, shimmer, rise) → `public/library/sounds/gen-*.mp3`, same files every run (ported from artemisln/edit-reel, MIT). Pick sounds by meaning from kit `sounds.js` | `[--out dir] [--only ding,tick] [--list]` |
| `grade_footage.py` | color-correct talking takes: per take face exposure (OpenCV face), backlight, clipped highlights, color cast → one grade each so all takes match (shadow lift first, capped exposure, highlight knee, gray-world WB, the client's contrast/sat); writes `grade.js` (+ face center per take for zooms) and a before/after sheet that matches Remotion exactly (same curve as kit `grade.jsx`) | `--takes <comp dir>/takes.js --js <comp dir>/grade.js [--face 0.35] [--contrast 0.18] [--sat 1.1] [--sheet]` |
| `normalize_audio.py` | two-pass loudnorm, video copied: source takes −20 LUFS (default) or an export −14 LUFS / −1.5 dBTP | `<file> [--lufs -14] [--tp -1.5] [--no-backup]` |
| `voiceover.py` | AI voice-over (ElevenLabs Eleven v4, Greek/English; tags like `[excited]`, `...` pauses): `voices` that speak el/en (account + `--library`, preview mp3s), `pick` = the client's voice per language (`public/<client>/briefs/voice.json`), `tts` = script check first (digits, acronyms, single letters, «ό,τι», URLs, symbols, broken tags stop the run before anything is sent), then one clip per script line + `vo.json` measured from/to + `--js vo.js` for the composition + word-timed `subs/<CODE>.json` (from ElevenLabs character timing, no Whisper); `--speed` via atempo, `--format` mp3 128/192 or wav. Key: `ELEVENLABS_API_KEY` in `.env`, never printed | `voices --lang el [--library] [--previews dir]` · `pick --client c --lang el <id> [--add owner]` · `tts --client c --lang el --script lines.txt --out public/c/clips/CLIP/vo --subs src/…/subs [--dry-run]` |

## Assemble (Remotion)

Compositions are built from the shared kit in **`src/kit/`** — `buildTimeline`
/ `groupShots` (shots → frames, same math as `check_cuts.py`), `ShotTrack` /
`Shot` (video + photo with Ken Burns, premounted, buffer-aware; `audioOnly` for voice-over takes under a visual), `makeImageBoard` (a picture per line — photo / muted clip / JSX — cut in on its spoken word with a slow push-in; the `board` of `makeCutawayReel` with every code in `half` and `seam: false` = pictures on top, subtitles at the seam, face below; `card: { enter }` = a small floating picture card over full-frame footage, board `clear` + `zoom`/`shift` — the @foolish.liam look), `FitShot` (someone else's clip shown whole — contain, optional `crop` of one region — e.g. the viral clip in a reaction reel's top half),
`ShotSubtitles` (word-highlighted, synced through trims and speed), `wordCues` / `srcFrame` (frame of a spoken word inside a shot or pause-cut parts — sync visuals to the voice), `splitCuts` (a take's `cuts` → parts; `buildTimeline` does it for you),
`AccentText` / `PopIn` / `CountUp` / `BlurWords` (blur-slide word reveal, `*accent*` in a second font), `SplitText` (letter-by-letter animators: rise, scatter, flip, pop, decode, type) / `rgbSplit`, `GlowOrbs` / `DotGrid` / `Dust` / `Burst` / `FlowLines` / `Grain` / `SweepWipe` (backdrop.jsx — background motion, hit particles, film grain, band-sweep transition), `TrackShot` (zoom that follows a small object, path from `track_object.py`), `Phone` / `ScrollPage` / `scrollAt` (phone mockup + full-page site screenshot scrolled with brake stops — website reels), `StoreBadge` (App Store / Google Play button, text as props — app CTAs), `Sfx` (a catalogue name — `<Sfx src="ding">`, kit `sounds.js` `SOUNDS` by meaning — or a path) / `Music` (fade, duck,
`noMusic`) / `VoiceTrack` (audio-only VO takes from takes.js placed at frames), `Split` / `FadeOut` / `BlurPatch` (feathered blur over a notification/face, or a graduated band), `REEL` / `SAFE` zones, `beatPulse` /
`nearestBeat` (with `music_beats.py`), `makeTalkCardsReel` (the locked "talking + cards" format: takes + a list of cards), `makeCutawayReel` (full-screen talking reel engine: takes + cutaway visuals + overlays,
`spans` = one graphic pinned over a run of takes; client look via `look`), `GradeFilters` / `Vignette` (per-take color grade from `grade_footage.py`), `TalkCamera` / `FxOverlays` (face zooms timed to words, punch-in at jump cuts, hook fx: camera moves (zoom-in, pull-back, shake, whip, bounce) + Remotion's WebGL `@remotion/effects` on the footage (light leak, zoom blur, chromatic aberration, shine, glow), flash, sound-only swells with `sfxFrom` — `makeCutawayReel({ grades, camera })`), `CommentCard` (IG-style
"reply to comment" sticker), `makeBubbleFeed` (word-timed text bubbles running through a talking reel like a reply thread;
checks every cue word exists and every bubble stays readable — `[BubbleFeed]` warnings in `npx remotion compositions`), `HeldCard` / `CardSequence` / `stepOn` (talking-reel graphics as compact cards on the chest just above the subtitles, each held until the next takes over — also across cuts in a `span` — with steps lighting up on their words). Client look (fonts, logo, colors) stays
in `src/<client>/widgets/`.

| tool | does | use |
|---|---|---|
| `register_composition.py` | add a `<Composition>` to `src/<client>/Root.jsx` (the client's own registry, created if missing; `src/index.jsx` collects every client's `Root.jsx`, no duplicates) | `--client --id --export --import` |

## Finish / export

| tool | does | use |
|---|---|---|
| `lock_sources.py` | make `src/` read-only so Remotion Studio can't save timeline/canvas drags into the code (it once wrote `from={82} hidden` into a reel); agents `unlock`, edit, `lock` | `lock\|unlock\|status [paths…]` (default `src/`) |
| `render.py` | mp4 render (only when the user asks) into `out/<client>/reel/<name>/<name>.mp4` — exactly what the composition plays (no music unless the composition has it, e.g. a montage's song; in-app music and posting are done by hand); then normalizes loudness to −14 LUFS (skipped for silent reels) and runs `check_export.py` — read its WARNs | `--comp <id> [--preview] [--scale f] [--props json] [--platform ig\|tiktok\|meta\|all] [--no-loudnorm] [--no-check] [--dry-run]` |

## Caption

| tool | does | use |
|---|---|---|
| `caption_reel.py` | post caption by the agent CLI (`claude -p`) from the reel's own subtitles (version codes → `subs/*.json`), in the style of the client's other `caption.txt` files + briefs; you paste it when you post | `<reel folder> [--note …] [--write]` |
| `make_variants.py` | versions of a finished reel to test as trial reels: small zoom, light, speed, later start (another first line) → `variants/` next to it | `<reel.mp4> [--only fast,bright,close,warm] [--custom "hook2:start=2.4,speed=1.05"] [--dry-run]` |
| `ig_publish.py` | Instagram API: post a reel or a trial reel (staged on `$IG_STAGING_BUCKET`), stats of what it posted. Prints only, unless `--yes` | `whoami` · `--ig <account> publish <reel.mp4> --trial manual\|auto [--yes]` · `stats` · `top` (all the account's reels ranked, also hand-posted) |

## Housekeeping

| tool | does | use |
|---|---|---|
| `clean_old.py` | delete footage (`public/<client>/clips/<name>`) and renders (`out/<client>/<kind>/<name>`) of reels older than N days, always keeping the last K projects; folders with the same date prefix are one project. Code, briefs, screens and `public/library` stay, so old looks remain reusable. Run every few months | `[--days 60] [--keep 10] [--yes]` (dry run without `--yes`) |

## One heavy job at a time (automatic)

Tools that load a speech model, encode or start Chrome (`transcribe`, `make_takes`, `find_flaws`, `check_cuts`, `prep_media`,
`grade_footage`, `index_footage`, `make_timelapse`, `track_object`, `render`, `render_frames`, `check_studio`, `check_export`) wait for each
other through `_heavy.py` and run at low priority, whoever starts them. Any other heavy command: `run_queued.py <command…>`.
A new heavy tool calls `_heavy.heavy()` right after `parse_args()`.

## Shared helpers (not run directly)

`_venv.py` (re-exec under venv) · `_heavy.py` (the one-at-a-time queue) · `_text.py` (filler words, whisper filler prompt, `norm`) · `_align.py` (forced alignment of words to the sound — Greek wav2vec2 CTC; `hear()` = the fast ear of `check_cuts.py`) · `_takes.py` (takes.js parser, the pause rule, composition id → folder) · `_audio.py`
(decode, envelope, onset/decay detection, cut padding) · `_frames.py` (probe,
frame grab, scene changes, motion, labeled grids with Greek text) · `_ocr.py`
(Apple Vision text boxes via pyobjc for `check_export.py`) ·
`_paths.py` (`ROOT`, the repo root) · `_llm.py` (`claude -p` with Cursor fallback, for `caption_reel.py`).

## Cut safety (why check_cuts exists)

Whisper word ends land 0.1-0.5 s before the voice stops, and threshold-based
"silence" starts while the last syllable is still decaying. All cut decisions
use `_audio.py`: speech end = level back within 12 dB of the noise floor
(not "10 dB below the last word"), onsets include soft σ/φ/θ, the
air a cut keeps is set in `_takes.py`, and `check_cuts.py` simulates the composition's frame rounding
and playback speed, requiring ≥ 60 ms clearance on every boundary.
