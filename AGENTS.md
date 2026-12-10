# Agent notes

Read `CLAUDE.md`, then the video skill (`.agents/skills/video/SKILL.md`). Use the tools in
`tools/video/` and the kit in `src/kit/` instead of improvising.

If Studio shows black frames between scenes or choppy audio, follow
`.agents/skills/remotion-smooth-playback/SKILL.md` (`@remotion/media` `<Video>`/`<Audio>`,
`premountFor` on every `<Sequence>`, `pauseWhenBuffering`) before assuming a timing bug.
Stills from `render_frames.py` only prove layout — watch the clip play in Studio too.
