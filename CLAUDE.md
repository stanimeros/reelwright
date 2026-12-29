# reelwright — agent notes

Short-form vertical reels (1080×1920, Instagram / TikTok / Meta ads) made by an agent from raw
footage, with Remotion. No pipelines: the agent composes small general tools.

- `tools/video/` — Python CLI tools grouped by capability: see / listen / map / cut / prepare /
  assemble / finish. Table in `tools/video/README.md`; every tool has `--help`.
- `src/kit/` — client-agnostic Remotion building blocks (timeline, shots, subtitles, text
  animation, sounds by meaning, camera/fx, layout, beat sync). List in `src/kit/index.jsx`.
- `.agents/skills/video/SKILL.md` — the **video skill**: which tool for which need, recipes per
  format (talking clip, scripted multi-take, vlog, pure JSX, music montage) and the rules.
  Read it before making a reel.

## Layout

```
src/kit/                         shared building blocks
src/<client>/widgets/            a client's look (fonts, logo, colors) — see src/example/
src/<client>/compositions/reel/<CLIP>/ReelVideo_<CLIP>.jsx (+ takes.js, subs/, visuals)
public/library/                  shared assets: sounds/, fonts/, logos/
public/<client>/clips/<CLIP>/    raw/ (+ _rejected/), media/ (prepped), transcripts.json, keep.tsv
public/<client>/briefs/          profile.md, content-style.md (read by caption_reel.py)
out/<client>/reel/<CLIP>/        <name>.mp4, caption.txt
```

Client folders under `src/` and `public/` are gitignored by default (see `.gitignore`); `<CLIP>`
is the recording date (`20261019`). Composition id: `<client>-reel-<CLIP>`, registered in the client's own
`src/<client>/Root.jsx` with `tools/video/register_composition.py` (`src/index.jsx` collects
every `Root.jsx` — never put client names in it).

## Workflow

1. Point the agent at raw footage ("make a reel from ~/Downloads/IMG_*.MOV").
2. It builds the composition with the tools + kit and tells you which id to open in Studio:
   `npm start` (Remotion Studio). `src/` is kept read-only (`tools/video/lock_sources.py`) so
   Studio can't save timeline drags into the code; agents `unlock` → edit → `lock`.
3. Render only when you ask: `tools/video/render.py --comp <id>` (normalized, checked
   for UI safe zones / loudness / black frames).
4. Optional: `caption_reel.py` for the post text. Posting (and any in-app music) is done by hand in the apps.
   Exception: trial reels, when you ask (`make_variants.py`, `ig_publish.py`).

Missing capability → a new general tool or kit component (the skill's "Grow the toolbox"
section), never one-off session code.
