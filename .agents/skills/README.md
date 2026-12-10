# Agent skills

Symlinked into `.claude/skills/` (gitignored), so Claude Code loads them from here.

## Ours (tracked)

| Skill | What |
|---|---|
| `video` | how reels are made in this repo: toolbox, recipes, rules |
| `remotion-smooth-playback` | no black flashes / audio stutter at cuts in Studio (from remotion.dev/docs/player/playback-issues) |

## Third-party (gitignored — reinstall from upstream)

| Skill | Source | Reinstall |
|---|---|---|
| `remotion-best-practices` | [remotion-dev/skills](https://github.com/remotion-dev/skills) (official, pinned in `skills-lock.json`) | `npx skills experimental_install` |
| `video-shotcraft` | [Vincentwei1021/video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) (Apache-2.0) — shot recipe cards + demo TSX; only its motion grammar is used, the `video` skill's rules win | `npx skills add Vincentwei1021/video-shotcraft` |
| `social-content` | [coreyhaines31/marketingskills](https://github.com/coreyhaines31/marketingskills) — upstream renamed it `social` | `npx skills add coreyhaines31/marketingskills -s social` |

`video` and `remotion-smooth-playback` are linked in the tracked `.claude/skills/`. Third-party
skills are linked only when they don't compete with `video`: `remotion-best-practices` yes;
`video-shotcraft` and `social-content` no (both trigger on "make a reel / promo video" and bring
their own pipeline — `video` reads shotcraft's shot cards by path instead).

After a reinstall, link it: `ln -s ../../.agents/skills/<name> .claude/skills/<name>`.
