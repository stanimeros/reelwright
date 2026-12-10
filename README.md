# reelwright

**Point an AI agent at your raw footage. Get a finished Instagram / TikTok reel back.**

reelwright is a toolbox and a set of Remotion building blocks that let a coding agent (Claude
Code, Cursor, …) edit short-form vertical video the way a human editor would: find the best take
of every line, cut without clipping a syllable, add word-timed subtitles, zooms, graphics and
sound effects, check the export against each platform's UI, and publish.

You film. The agent edits. You preview in Remotion Studio and say "render it".

```
~/Downloads/IMG_*.MOV ──► agent + tools/video ──► src/<client>/…/ReelVideo_<date>.jsx ──► Studio preview ──► render.py
                           (transcribe, pick takes,     (Remotion composition built               (your notes)      <name>.mp4 + _tiktok.mp4
                            cut, grade, subtitles)        from src/kit)
```

## Why it's different

- **Tools, not a pipeline.** ~30 small CLI tools (`see / listen / map / cut / prepare / assemble /
  finish / publish`), each with `--help`. The agent composes what the reel needs: a talking clip,
  a scripted multi-take reel, a vlog, a pure motion-graphics promo or a music montage.
- **Cuts that never clip a word.** Cut points come from the measured voice envelope, not Whisper
  timestamps (which end 0.1–0.5 s early). `check_cuts.py` simulates the composition's frame
  rounding and refuses any boundary closer than 60 ms to speech.
- **Remotion, not ffmpeg filters.** Everything visual is a React component you can preview,
  tweak and re-time in Studio: subtitles, `SplitText` letter animations, face-centered zooms,
  WebGL looks (`@remotion/effects`), cutaway graphics, comment cards, phone mockups.
- **Checked before you post.** `check_export.py` finds text under Instagram / TikTok / Meta UI
  (Apple Vision OCR), loudness and true-peak problems, dead air, black or frozen frames.
- **Sounds by meaning.** `<Sfx src="ding" />`, `"thud"`, `"swoop-up"` — a CC0 set is generated
  from code, levels are measured in dB relative to the voice, and repeated accents are flagged.
- **Any language.** Built and used daily in Greek and English (faster-whisper large-v3,
  brand-name hotwords, ElevenLabs voice-overs).

## Quick start

Requirements: macOS (Linux works except Apple Vision OCR and HDR conversion), Node 20+, Python
3.12 with [uv](https://docs.astral.sh/uv/), ffmpeg.

```bash
git clone https://github.com/stanimeros/reelwright && cd reelwright
npm install
bash tools/video/setup_env.sh        # Python venv for tools/video
npm start                            # Remotion Studio → open "example-reel-demo"
```

Then, in your agent: *"Make a reel from the takes in ~/Downloads/shoot — client `myclient`, script in
script.txt."* The agent follows `.agents/skills/video/SKILL.md` (Claude Code loads it as the
`video` skill through the link in `.claude/skills/`; other agents read it via `AGENTS.md`).

Render when you're happy:

```bash
tools/video/render.py --comp myclient-reel-20261019 --both   # <name>.mp4 + <name>_tiktok.mp4
```

## What's inside

| Path | What |
|---|---|
| `tools/video/` | the CLI toolbox — full table in [`tools/video/README.md`](tools/video/README.md) |
| `src/kit/` | Remotion building blocks — list in [`src/kit/index.jsx`](src/kit/index.jsx) |
| `.agents/skills/video/` | the agent's playbook: tool per need, recipes per format, rules |
| `src/example/` | an example client (look + a demo reel that runs without footage) |
| `public/library/` | shared CC0 sounds, OFL fonts, CC0 music index |

A few highlights from the toolbox:

| Tool | Does |
|---|---|
| `transcribe.py` | faster-whisper, fast identify pass + word-timed deep pass, hallucination flags |
| `select_takes.py` | match takes to script lines, keep the last complete take, flag clipped starts |
| `make_takes.py` / `check_cuts.py` | audio-measured in/out points, pause jump-cuts, frame-accurate verification |
| `grade_footage.py` | per-take face exposure / white balance so all takes match |
| `index_footage.py` / `contact_sheet.py` / `cut_sheet.py` | let the agent *see* footage as labeled image sheets |
| `music_beats.py` | tempo, beat grid, drops — cut and animate on the beat |
| `capture_app.py` | logged-in, phone-sized screenshots of a web app (Playwright) |
| `voiceover.py` | ElevenLabs voice-over with a script linter and word-timed subtitles |
| `render.py` / `check_export.py` | render, normalize to −14 LUFS, platform safe-zone QA |
| `ig_publish.py` / `tiktok_publish.py` / `publish_ui.py` | publish via the official APIs or a local UI |

## Your clients

Each client gets `src/<client>/widgets/` (look) and `src/<client>/compositions/`, plus
`public/<client>/` for footage and briefs. Copy `src/example/` to start. Client folders are
gitignored here; keep them in a private repo of your own.

## Credits & license

MIT — see [LICENSE](LICENSE). Built on the shoulders of
[artemisln/edit-reel](https://github.com/artemisln/edit-reel) (sound generator, editing rules),
[Vincentwei1021/video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) (motion grammar),
[remotion-dev/skills](https://github.com/remotion-dev/skills), faster-whisper, Kenney and Google
Fonts — the full list with licenses is in [CREDITS.md](CREDITS.md). Remotion has its own
[license](https://www.remotion.dev/docs/license) (company license above a small team size).
