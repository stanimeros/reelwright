# reelwright

**Give an AI agent your raw footage. Get a finished Instagram / TikTok reel back.**

You film. The agent finds the best take of every line, cuts, and adds subtitles, zooms, graphics and sounds. You watch the preview, say what to change, and post it yourself.

## How it works

```
raw clips → agent + small tools → a reel written in React → preview → mp4
```

- **Tools, not a pipeline.** About 30 small Python tools: transcribe, pick takes, cut, match colours, check. The agent picks what each reel needs.
- **Cuts that never clip a word.** Cut points come from the sound of the voice itself, not from the transcript's times. Every cut is then checked, frame by frame.
- **The reel is code.** Every subtitle, zoom and graphic is a React component, so "make this slower" is a one-line change.
- **Checked before you post.** Text hidden under the app's buttons, loudness, black or frozen frames.

**You get:** a 1080×1920 video at your footage's own frame rate, with even loudness, ready to post. Used daily in Greek and English.

**Tech:** Remotion (React), Python, ffmpeg, Cohere Transcribe 2, Apple Vision, and any coding agent (Claude Code, Cursor…).

## Run it

macOS, Node 20+, Python 3.12 with [uv](https://docs.astral.sh/uv/), ffmpeg.

```bash
git clone https://github.com/stanimeros/reelwright && cd reelwright
npm install
bash tools/video/setup_env.sh
npm start      # preview: open "example-reel-demo"
```

Then tell your agent: *"Make a reel from the takes in ~/Downloads/shoot."*

More: [the tools](tools/video/README.md) · [the building blocks](src/kit/index.jsx) · [the agent's playbook](.agents/skills/video/SKILL.md)

[MIT](LICENSE), with [credits](CREDITS.md). Remotion has its own [license](https://www.remotion.dev/docs/license) for larger teams.
