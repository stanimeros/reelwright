# Credits

reelwright is written by [stanimeros](https://github.com/stanimeros). It borrows a few pieces from
other open projects and skills, listed below with their licenses. Thank you to their authors.

## Code and ideas

| What | Source | License |
|---|---|---|
| `tools/video/make_sfx.py` (sound synthesis); sound picking by meaning, no repeated SFX, blur patches, shot-list rules in the `video` skill | [artemisln/edit-reel](https://github.com/artemisln/edit-reel) | MIT |
| Motion grammar: kit `BlurWords` blur-slide (`src/kit/text.jsx`), scroll-brake stops (`src/kit/device.jsx`); shot-card ideas the `video` skill points to | [Vincentwei1021/video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) | Apache-2.0 |
| `remotion-smooth-playback` skill | condensed from the Remotion docs, [Playback issues in the Player](https://www.remotion.dev/docs/player/playback-issues) | — |

## Agent skills used alongside (not shipped — install from upstream, see `.agents/skills/README.md`)

| Skill | Source | License |
|---|---|---|
| `remotion-best-practices` | [remotion-dev/skills](https://github.com/remotion-dev/skills) (pinned in `skills-lock.json`) | see upstream |
| `video-shotcraft` | [Vincentwei1021/video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) | Apache-2.0 |
| `social-content` (optional) | [coreyhaines31/marketingskills](https://github.com/coreyhaines31/marketingskills) | see upstream |

## Assets

| What | Source | License |
|---|---|---|
| `public/library/sounds/gen-*.mp3` | synthesized by `tools/video/make_sfx.py` (see above) | CC0 |
| `public/library/sounds/kenney-ui-*.mp3` | [Kenney UI Audio](https://kenney.nl/assets/ui-audio) | CC0 (`kenney-ui-LICENSE.txt`) |
| `public/library/fonts/*` | Comfortaa, Manrope, Playfair Display, Playpen Sans, Geologica via [Google Fonts](https://github.com/google/fonts) | SIL OFL 1.1 (`OFL-*.txt` next to them) |
| `public/library/music/` | index of CC0 / public-domain tracks from [Wikimedia Commons](https://commons.wikimedia.org); audio fetched by `tools/video/cc0_music.py library` | per track, listed in `index.md` |

## Libraries and services

- [Remotion](https://www.remotion.dev) and its packages (`@remotion/effects`, `@remotion/media`,
  transitions, …) — note Remotion's own [license](https://www.remotion.dev/docs/license): free for
  individuals and small teams, a company license is required above that.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (MIT) running OpenAI
  [Whisper](https://github.com/openai/whisper) large-v3 weights (MIT) — `transcribe.py`.
- [FFmpeg](https://ffmpeg.org) (LGPL/GPL, used as an external binary), [OpenCV](https://opencv.org)
  (Apache-2.0), [NumPy](https://numpy.org), [Pillow](https://python-pillow.org),
  [Playwright](https://playwright.dev) (Apache-2.0), [PyObjC](https://github.com/ronaldoussoren/pyobjc)
  for Apple Vision OCR, [React](https://react.dev), [Mediabunny](https://mediabunny.dev),
  [Lucide](https://lucide.dev) icons (ISC).
- APIs: [ElevenLabs](https://elevenlabs.io) (voice-over), Instagram Graph API, TikTok Content Posting API.
