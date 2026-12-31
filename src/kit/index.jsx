// Reel kit — client-agnostic building blocks every composition can use, so a
// new format is assembled from parts instead of rewritten:
//   timeline   buildTimeline / groupShots / shotFrames  — shots → frames
//   media      Shot / ShotTrack / FitShot               — video + photo (Ken Burns), premounted; FitShot = a clip shown whole (contain, crop)
//   subtitles  Subtitles / ShotSubtitles / activeChunk / wordCues / mergeChunks — word-highlighted (or plain) captions, word → frame cues, caption-sized chunks
//   text       AccentText / PopIn / CountUp / BlurWords (blur-slide word reveal, *accent* font) / SplitText (letter-by-letter: rise, scatter, flip, pop, decode, type) / rgbSplit / HeldCard / CardSequence + stepOn (readable cards held until the next one, steps lighting up on their words)
//   audio      Sfx / Music (montage song: fade, duck)
//   sounds     SOUNDS / soundSrc / warnRepeatedSfx       — sound effects by meaning: <Sfx src="ding" />
//   layout     REEL / SAFE / Split / FadeOut / FitInto / BlurPatch (feathered blur over a region or a graduated band)
//   fonts      loadLibraryFonts — @font-face from public/library/fonts, render waits for glyphs
//   motion     sp / lerp / SPRINGS / CLAMP / srcTime / beatPulse / nearestBeat
//   camera     cameraAt / Camera / focus / blendCams / EASE_SMOOTH — keyframed push-ins, 3D tilts, parallax (product shots)
//   cutaway    makeCutawayReel / CUTAWAY_LOOK          — full-screen talking reel: takes + cutaway visuals + overlays + growing board (half screen) + subtitles
//   talkcards  makeTalkCardsReel                     — LOCKED format "talking + cards": takes + a list of cards on their words; layout, timing, sounds fixed
//   feed       makeBubbleFeed / readSeconds             — word-timed text bubbles through a talking reel, readability-checked
//   social     CommentCard                             — IG-style "reply to comment" sticker over footage
//   grade      GradeFilters / gradeFilter / Vignette    — per-take color correction (grade_footage.py → grade.js)
//   backdrop   GlowOrbs / DotGrid / Dust / Burst / FlowLines / Grain / SweepWipe — background motion for locked-off scenes (light blobs, sliding grid, specks, hit particles, flow-field trails, film grain) + a band-sweep transition over a cut
//   track      TrackShot / trackAt                    — zoom that follows a small object (path from tools/video/track_object.py)
//   device     Phone / ScrollPage / scrollAt / phoneScreenW — phone mockup + full-page screenshot scrolled with brake stops (website reels); StoreBadge — App Store / Google Play button for app CTAs
//   imageboard makeImageBoard                        — a picture per line (photo / muted clip / JSX), cut in on its word, slow push-in; the board of a "pictures on top, face below" reel
//   clipcloud  ClipCloud / useCloudCamera / cloudStageScale — year recap: a small scene in the dark, a cloud of clips flying past the camera, the scene left alone full frame (clips: tools/video/make_tiles.py)
//   fx         TalkCamera / FxOverlays / FootageFxContext — face zooms on words, jump-cut punch, @remotion/effects WebGL looks (leak, zoom blur, chroma, shine, glow, glitch)
// Client look (fonts, logo, colors) stays in src/<client>/widgets/.
export * from "./timeline";
export * from "./media";
export * from "./subtitles";
export * from "./text";
export * from "./audio";
export * from "./sounds";
export * from "./layout";
export * from "./motion";
export * from "./camera";
export * from "./fonts";
export * from "./cutaway";
export * from "./talkcards";
export * from "./social";
export * from "./feed";
export * from "./grade";
export * from "./fx";
export * from "./device";
export * from "./backdrop";
export * from "./track";
export * from "./imageboard";
export * from "./clipcloud";
