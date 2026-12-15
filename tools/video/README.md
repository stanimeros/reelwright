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
| `index_footage.py` | catalogue a whole folder (video + photos): duration, orientation, speech %, big-face %, motion, scene changes, per-file strip + overview pages; labels you assign are kept | `<dir> [--transcribe] [--hotwords]` · `<dir> --label <file> "beach, sunset"` |
| `cut_sheet.py` | every cut candidate (the pauses, or `--cuts` you give) as a row: frames before/OUT/IN/after, words either side, voice envelope with the cut shaded, jump score | `<media> [--words transcripts.json\|subs.json] [--cuts "2.4-3.1,7.5"] [--min 0.6]` |
| `render_frames.py` | stills of a composition at given frames (layout check) | `--comp <id> --out <dir> <frames…>` · `--sheet` (one labeled grid JPG) · `--dry-run` |
| `check_studio.py <comp-id>…` | play compositions in the running Studio (headless Chrome) and report preview-only crashes/console errors — after a Remotion upgrade or a kit change |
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
| `make_takes.py` | `takes.js` (audio-measured `from`/`to` per code) + `subs/<CODE>.json` + `subs/index.js`; a keep.tsv row may carry a `<start>-<end>` range to take one line out of a continuous voice-over read; pauses ≥ 0.5 s inside a take become `cuts: [[a, b]]` (jump-cut, `buildTimeline` plays the parts back to back); `--flaws` applies find_flaws.py's cuts (held-vowel trims go to `trims: [[a, b]]`) and rewrites those subs; subtitles are transcribed from each take's own audio (cached `slices.json`) and chunked as phrases; hesitations («εεε») never open/close a take nor show in subtitles | `--transcripts --keep --media --out <src comp dir> [--fixes fixes.json] [--flaws flaws.json] [--cut-pauses 0.5] [--cut-pad 0.1] [--retime] [--force-subs]` |
| `find_flaws.py` | bad moments inside the kept takes: hesitations, restarts (first attempt cut, last kept), held sounds («εεε», «ααα», drawn vowels — from the sound, `_audio.held_runs`), noise (throat-clears), untranscribed sounds → `fix: cut`; `"manual": true` entries survive a re-scan; drawn-out words, low-confidence words, face out of frame, blur, jolts → `fix: review`; sheet = frames + voice envelope per flaw | `--takes takes.js --transcripts transcripts.json [--out flaws.json] [--sheet dir] [--pad 0.2]` · `<media> --transcripts … [--from --to]` |
| `check_cuts.py` | verify every cut against the real voice (starts, ends, pause cuts in takes.js, frame rounding + speed); `--fix` moves bad ones; a take that starts on sound at 0 s can't be fixed — it says so (listen, drop it if the word is cut); `midEnd: true` on a take = deliberate cut inside a sentence (reported, not fixed); a pause cut ending inside speech is an error; `--breathe 0.3` first moves every edge outward through true quiet (a pause between lines, no transition needed); `--listen` hears the start/end of every played part (CTC ear, ~10 s per reel) and compares with the subtitles — a clipped last word or a fragment fails; `trims` (cuts inside a held vowel) are reported, never moved | `<takes.js\|ReelVideo*.jsx> [--fix] [--all] [--breathe 0.3]` — run after ANY cut edit, must exit 0 |

## Prepare media

| tool | does | use |
|---|---|---|
| `capture_app.py` | real phone-sized (393×852 @3x → 1179×2556) screenshots of a web app, logged in: `login` (visible browser, persistent profile in gitignored `.auth/<host>/`; leave it open and the other commands attach to it, for session-only logins), `inspect` (screenshot + visible text + clickable elements), `shot` (`--full --reveal` scrolls the page first so scroll-triggered sections show, `--tile N` slices it for kit `ScrollPage`, `--dismiss <sel>` clicks a cookie banner), `run` a JSON step list (goto/click/type/press/wait_for/wait_gone/wait_idle/scroll/shot/mark; every goto waits for the route to load). `--video` = low-res timing reference only | `login <url>` · `inspect <url> --out` · `shot <url>… --out [--full --reveal --tile 4000]` · `run steps.json --out [--video]` |
| `prep_media.py` | HDR→SDR (avconvert), 1080w / the original's fps (`--fps source`, default; 60 stays 60) / GOP ½ s / faststart, photos capped 2560 px — mandatory for iPhone footage before Remotion | `[--keep-names] [--fps source\|N] <src_dir> <media_dir>` (default names `NN_` by recording order) |
| `sfx_levels.py` | measure every library sound's loudest moment (peak momentary LUFS) → `src/kit/sfx_levels.js`, so kit `<Sfx db={-9}>` places an effect in dB relative to the voice (the files differ by ~26 dB; a raw volume can't be compared). Re-run after adding sounds. `--audition` = one level-matched mp3 of the library (start time of each printed) to compare sounds by ear | `[--dir public/library/sounds] [--js src/kit/sfx_levels.js]` · `--audition <mp3> [--match gen-,edit-reel-] [--db -12]` |
| `make_sfx.py` | synthesize the CC0 accent set (ding, success, fanfare, buzzer, alert, undo, tick, swoop-up, pop, swish, thock, thud, subdrop, shimmer, rise) → `public/library/sounds/gen-*.mp3`, same files every run (ported from artemisln/edit-reel, MIT). Pick sounds by meaning from kit `sounds.js` | `[--out dir] [--only ding,tick] [--list]` |
| `grade_footage.py` | color-correct talking takes: per take face exposure (OpenCV face), backlight, clipped highlights, color cast → one grade each so all takes match (shadow lift first, capped exposure, highlight knee, gray-world WB, the client's contrast/sat); writes `grade.js` (+ face center per take for zooms) and a before/after sheet that matches Remotion exactly (same curve as kit `grade.jsx`) | `--takes <comp dir>/takes.js --js <comp dir>/grade.js [--face 0.35] [--contrast 0.18] [--sat 1.1] [--sheet]` |
| `normalize_audio.py` | two-pass loudnorm, video copied: source takes −20 LUFS (default) or an export −14 LUFS / −1.5 dBTP | `<file> [--lufs -14] [--tp -1.5] [--no-backup]` |
| `voiceover.py` | AI voice-over (ElevenLabs Eleven v4, Greek/English; tags like `[excited]`, `...` pauses): `voices` that speak el/en (account + `--library`, preview mp3s), `pick` = the client's voice per language (`public/<client>/briefs/voice.json`), `tts` = script check first (digits, acronyms, single letters, «ό,τι», URLs, symbols, broken tags stop the run before anything is sent), then one clip per script line + `vo.json` measured from/to + `--js vo.js` for the composition + word-timed `subs/<CODE>.json` (from ElevenLabs character timing, no Whisper); `--speed` via atempo, `--format` mp3 128/192 or wav. Key: `ELEVENLABS_API_KEY` in `.env`, never printed | `voices --lang el [--library] [--previews dir]` · `pick --client c --lang el <id> [--add owner]` · `tts --client c --lang el --script lines.txt --out public/c/clips/CLIP/vo --subs src/…/subs [--dry-run]` |

## Assemble (Remotion)

Compositions are built from the shared kit in **`src/kit/`** — `buildTimeline`
/ `groupShots` (shots → frames, same math as `check_cuts.py`), `ShotTrack` /
`Shot` (video + photo with Ken Burns, premounted, buffer-aware; `audioOnly` for voice-over takes under a visual),
`ShotSubtitles` (word-highlighted, synced through trims and speed), `wordCues` / `srcFrame` (frame of a spoken word inside a shot or pause-cut parts — sync visuals to the voice), `splitCuts` (a take's `cuts` → parts; `buildTimeline` does it for you),
`AccentText` / `PopIn` / `Typewriter` / `CountUp` / `BlurWords` (blur-slide word reveal, `*accent*` in a second font), `SplitText` (letter-by-letter animators: rise, scatter, flip, pop, decode, type) / `rgbSplit`, `GlowOrbs` / `DotGrid` / `Dust` / `Burst` / `FlowLines` / `Grain` / `SweepWipe` (backdrop.jsx — background motion, hit particles, film grain, band-sweep transition), `Phone` / `ScrollPage` / `scrollAt` (phone mockup + full-page site screenshot scrolled with brake stops — website reels), `Sfx` (a catalogue name — `<Sfx src="ding">`, kit `sounds.js` `SOUNDS` by meaning — or a path) / `Music` (fade, duck,
`noMusic`) / `VoiceTrack` (audio-only VO takes from takes.js placed at frames), `Split` / `FadeOut` / `Flash` / `BlurPatch` (feathered blur over a notification/face, or a graduated band), `REEL` / `SAFE` zones, `beatPulse` /
`nearestBeat` (with `music_beats.py`), `makeCutawayReel` (full-screen talking reel engine: takes + cutaway visuals + overlays,
`spans` = one graphic pinned over a run of takes; client look via `look`), `GradeFilters` / `Vignette` (per-take color grade from `grade_footage.py`), `TalkCamera` / `FxOverlays` (face zooms timed to words, punch-in at jump cuts, hook fx: camera moves (zoom-in, pull-back, shake, whip, bounce) + Remotion's WebGL `@remotion/effects` on the footage (light leak, zoom blur, chromatic aberration, shine, glow), flash, sound-only swells with `sfxFrom` — `makeCutawayReel({ grades, camera })`), `CommentCard` (IG-style
"reply to comment" sticker), `makeBubbleFeed` (word-timed text bubbles running through a talking reel like a reply thread;
checks every cue word exists and every bubble stays readable — `[BubbleFeed]` warnings in `npx remotion compositions`), `HeldCard` / `CardSequence` / `stepOn` (talking-reel graphics as compact cards on the chest just above the subtitles, each held until the next takes over — also across cuts in a `span` — with steps lighting up on their words; `makeWordPops` = quick one-word pops). Client look (fonts, logo, colors) stays
in `src/<client>/widgets/`.

| tool | does | use |
|---|---|---|
| `register_composition.py` | add a `<Composition>` to `src/<client>/Root.jsx` (the client's own registry, created if missing; `src/index.jsx` collects every client's `Root.jsx`, no duplicates) | `--client --id --export --import` |
| `cc0_music.py` | grow the shared CC0 / public-domain music library `public/library/music/` from Wikimedia Commons (license re-checked; files named `<style>__<energy>__<bpm>bpm__<artist-title>.mp3`; `index.md`/`index.json` with sources). For baked beds (`render.py --both`, `add_music.py`) and montage songs (kit `Music`) | `search "chill hip hop" [--artist]` · `get "<File:…>"` · `library [--artist …]` |

## Finish / export

| tool | does | use |
|---|---|---|
| `lock_sources.py` | make `src/` read-only so Remotion Studio can't save timeline/canvas drags into the code (it once wrote `from={82} hidden` into a reel); agents `unlock`, edit, `lock` | `lock\|unlock\|status [paths…]` (default `src/`) |
| `render.py` | mp4 render (only when the user asks); then normalizes loudness to −14 LUFS and runs `check_export.py` — read its WARNs. `--both` = the standard export into `out/<client>/reel/<name>/`: `<name>.mp4` (no music, for Instagram) + `<name>_tiktok.mp4` (CC0 bed baked in by `add_music.py`, 22 LU under the voice; track = `--music`, else the client's default in `public/library/music/defaults.json`). Ads (Meta): `--music <track>` alone bakes the bed into `<name>.mp4` (18 LU under). Compositions never carry the bed | `--comp <id> [--both] [--music <library file\|default>] [--music-start drop\|<s>] [--music-under N] [--preview] [--platform meta] [--no-loudnorm] [--no-check] [--dry-run]` |
| `add_music.py` | bake a library track into any finished mp4: gained to N LU under the voice, ducked while speaking, faded, −14 LUFS, video copied (no re-render); prints the track's license | `<video.mp4> --track <library file> [--start 0\|drop] [--under 18] [--duck 6] [--out]` |

## Publish (Instagram, TikTok)

| tool | does | use |
|---|---|---|
| `ig_publish.py` | Instagram API (Facebook Login): search Instagram's API-cleared music (`audio`, `--get N` downloads it to listen), local `preview` mix, `publish` a LOCAL mp4 (resumable upload) with caption, Instagram audio + volumes, trial reel (`--trial manual\|auto`), feed on/off — only with `--yes`; `stats` of everything it published; `whoami` checks token scopes / accounts / daily quota. Token: `META_ACCESS_TOKEN` (+ `IG_USER_ID`) in env / repo `.env` / `$META_ENV_FILE` | `whoami` · `audio "chill" [--get 2]` · `preview <mp4> --audio-id ID` · `publish <mp4> --caption-file c.txt [--audio-id ID --audio-volume 15] [--trial manual] --yes` · `stats` |
| `tiktok_publish.py` | TikTok Content Posting API: `direct` posts the reel folder's `_tiktok.mp4` with `caption.txt` (needs TikTok's app audit when the TikTok account is public — an unaudited app can only post to private accounts; until then use `draft`), `draft` sends it to the TikTok inbox (video drafts take no caption — `--copy-caption`). OAuth once: `login` opens the browser and catches the local 127.0.0.1 redirect (TikTok's desktop PKCE = hex SHA-256), tokens in `.auth/tiktok.json`, auto-refresh | `login` · `whoami` · `direct <reel folder> [--privacy auto] --yes` · `draft <reel folder> [--copy-caption] --yes` · `status <id>` |
| `publish_ui.py` | local publishing app (http://127.0.0.1:8765): reel list from `out/` with preview, caption editor + “Generate” (agent), Instagram (account, trial/regular, music ≤ 8) or TikTok (creator info, privacy, comment/duet/stitch, commercial disclosure, Music Usage consent; direct or draft) → runs the CLI tools. Also the TikTok OAuth redirect target | `tools/video/publish_ui.py [--port 8765]` |
| `caption_reel.py` | post caption by the agent CLI (`claude -p`) from the reel's own subtitles (version codes → `subs/*.json`), in the style of the account's real recent reel captions (`--ig`, skips posts made by these tools) | `<reel folder> --ig <account> [--note …] [--write]` |

Music per reel (only to fill the silence, ≤ level 8): Instagram = `<name>.mp4` + Instagram's track attached by `ig_publish.py`; TikTok = `<name>_tiktok.mp4` (quiet CC0 bed baked in). Never attach Instagram audio to a file that already has a bed.

## Shared helpers (not run directly)

`_venv.py` (re-exec under venv) · `_text.py` (filler words, whisper filler prompt, `norm`) · `_align.py` (forced alignment of words to the sound — Greek wav2vec2 CTC; `hear()` = the fast ear for `check_cuts --listen`) · `_audio.py`
(decode, envelope, onset/decay detection, cut padding) · `_frames.py` (probe,
frame grab, scene changes, motion, labeled grids with Greek text) · `_ocr.py`
(Apple Vision text boxes via pyobjc for `check_export.py`) ·
`_paths.py` (`ROOT`, the repo root) · `_llm.py` (`claude -p` with Cursor fallback, for `caption_reel.py`).

## Cut safety (why check_cuts exists)

Whisper word ends land 0.1-0.5 s before the voice stops, and threshold-based
"silence" starts while the last syllable is still decaying. All cut decisions
use `_audio.py`: speech end = level back within 12 dB of the noise floor
(not "10 dB below the last word"), onsets include soft σ/φ/θ, cuts keep
0.08 s of air, and `check_cuts.py` simulates the composition's frame rounding
and playback speed, requiring ≥ 60 ms clearance on every boundary.
