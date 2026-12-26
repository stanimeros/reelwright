// Media: one shot of footage (video or photo) and a track of shots.
//
// shot = { src, from, to, speed?, volume?, pos?, zoom?, filter?, photo?, dur? }
//   src     staticFile path ("stanimeros/clips/<CLIP>/media/<name>.mov"), or
//           a name resolved through <ShotTrack dir="...">
//   from/to source seconds (video); photos use `dur` (s) instead
//   pos     CSS object-position (default "50% 40%" keeps a face in frame)
//   zoom    static scale; kenBurns={from,to} on photos animates it
//   audioOnly  play only the sound (a voice-over under a cutaway): no video
//           decode, so cuts inside it seek instantly in preview, and the
//           picture can never show
import { createContext, useContext, useMemo } from "react";
import { AbsoluteFill, Img, OffthreadVideo, Sequence, getRemotionEnvironment, getStaticFiles, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Audio, Video } from "@remotion/media";
import { lerp } from "./motion";

const PHOTO_EXT = /\.(jpe?g|png|webp|heic)$/i;

// previewSrc("c/clips/X/media/a.mov") → the light copy media/_preview/a.mp4 (tools/video/make_proxies.py) while
// PREVIEWING in Studio, when it exists and is newer than the original; renders and stills always get the original.
// Same length and frame rate, so every time stays valid. Decoding 1080×1920 at 60 fps several times over (the
// playing shot + the premounted next ones) is what made Studio stutter.
let FILES;
export function previewSrc(path) {
  const env = getRemotionEnvironment();
  if (!env.isStudio || env.isRendering) return staticFile(path);
  FILES ??= new Map(getStaticFiles().map((f) => [f.name, f.lastModified]));
  const light = path.replace(/([^/]+)\.\w+$/, "_preview/$1.mp4");
  return staticFile(FILES.has(light) && FILES.get(light) >= (FILES.get(path) ?? 0) ? light : path);
}

// Set by kit TalkCamera: (composition frame) → @remotion/effects list for the
// footage. Inside it, video shots render with @remotion/media <Video> (the tag
// that takes WebGL `effects`); everywhere else they stay OffthreadVideo.
export const FootageFxContext = createContext(null);

// @remotion/media <Video> with a STABLE effects array: Studio (≥ 4.0.54x) reconciles a video's effects
// in a layout effect keyed on the array's identity and re-renders the frame — a fresh array on every
// render (fxAt builds one) loops forever ("Maximum update depth exceeded"). Same effect types + params
// → same array; it changes only when the look really changes (once per frame while an fx animates).
const NO_FX = [];
function FxVideo({ effects, style, ...props }) {
  const sig = effects?.length ? effects.map((e) => `${e.definition?.type}:${JSON.stringify(e.params)}`).join("|") : "";
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const stable = useMemo(() => (sig ? effects : NO_FX), [sig]);
  const { objectFit, ...rest } = style ?? {}; // objectFit goes through the prop (@remotion/media warns otherwise)
  return <Video muted effects={stable} style={rest} {...props} />;
}

// Audio volume of a shot: a pause-cut part (buildTimeline splitCuts → `part`, `parts`) fades over 2 frames at its
// INTERNAL edges, so a cut that lands inside a sound (a trimmed «εεε», a drawn-out vowel) doesn't click; take
// edges are left alone. Returns a number or a Remotion volume callback (frame → volume).
function shotVolume(shot, base) {
  if (shot.part == null || shot.durF == null || !(shot.parts > 1)) return base;
  const fadeIn = shot.part > 0, fadeOut = shot.part < shot.parts - 1, n = 2;
  return (f) => base * Math.min(1, fadeIn ? (f + 1) / (n + 1) : 1, fadeOut ? (shot.durF - f) / (n + 1) : 1);
}

export function Shot({ shot, dir, fit = "cover", defaultVolume = 1, children }) {
  const { fps } = useVideoConfig();
  const frame = useCurrentFrame();
  const vol = shotVolume(shot, shot.volume ?? defaultVolume);
  const path = dir ? `${dir}/${shot.src}` : shot.src;
  const isPhoto = shot.photo || PHOTO_EXT.test(path);
  const style = {
    width: "100%",
    height: "100%",
    objectFit: fit,
    objectPosition: shot.pos ?? "50% 40%",
    filter: shot.filter,
  };
  if (isPhoto) {
    const kb = shot.kenBurns ?? { from: 1.0, to: 1.08 };
    const z = lerp(frame, 0, shot.durF ?? Math.round((shot.dur ?? 2) * fps), kb.from, kb.to);
    return (
      <AbsoluteFill style={{ overflow: "hidden" }}>
        <Img src={staticFile(path)} pauseWhenLoading style={{ ...style, transform: `scale(${z * (shot.zoom ?? 1)})` }} />
        {children}
      </AbsoluteFill>
    );
  }
  const videoSrc = previewSrc(/\.\w+$/.test(path) ? path : `${path}.mov`);
  if (shot.audioOnly) {
    return (
      <>
        <Audio src={videoSrc} trimBefore={Math.round((shot.from ?? 0) * fps)} playbackRate={shot.speed ?? 1} preservePitch volume={vol} />
        {children}
      </>
    );
  }
  const fxAt = useContext(FootageFxContext);
  if (fxAt) {
    return (
      <AbsoluteFill style={{ overflow: "hidden" }}>
        {/* picture only (muted); the sound is its own @remotion/media <Audio preservePitch> so the
            voice keeps its pitch at talkSpeed 1.06–1.08 (the old remotion <Audio> tag did that too, but
            at pause cuts two HTML audio tags of the same file overlapped in Studio = an echo) */}
        <Audio src={videoSrc} trimBefore={Math.round((shot.from ?? 0) * fps)} playbackRate={shot.speed ?? 1} preservePitch volume={vol} />
        <FxVideo
          src={videoSrc}
          trimBefore={Math.round((shot.from ?? 0) * fps)}
          playbackRate={shot.speed ?? 1}
          objectFit={fit}
          effects={fxAt((shot.startF ?? 0) + frame)}
          style={{ ...style, transform: shot.zoom ? `scale(${shot.zoom})` : undefined }}
        />
        {children}
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill style={{ overflow: "hidden" }}>
      <OffthreadVideo
        src={videoSrc}
        startFrom={Math.round((shot.from ?? 0) * fps)}
        playbackRate={shot.speed ?? 1}
        volume={vol}
        pauseWhenBuffering
        style={{ ...style, transform: shot.zoom ? `scale(${shot.zoom})` : undefined }}
      />
      {children}
    </AbsoluteFill>
  );
}

// FitShot — someone else's clip (a landscape video, a screen recording) shown WHOLE inside a box
// instead of cover-cropped: scaled to fit (contain) and centered, on a plain background. `crop`
// (fractions of the source frame) keeps only one region of it — e.g. one panel of a split UI.
// Reaction reels: the viral clip in the top half without cutting its sides off.
//   <FitShot src="c/clips/X/media/refs/demo.mov" size={[1080, 608]} from={2.5} box={{ w: 1080, h: 960 }} />
//   <FitShot … crop={{ x: 0.6, y: 0.15, w: 0.38, h: 0.55 }} pad={40} />
// size = the source's pixel size (ffprobe), from = source seconds, volume 0 = muted, offsetY shifts it
// inside the box (e.g. below a platform's top UI).
export function FitShot({ src, size, from = 0, speed = 1, volume = 0, box = { w: 1080, h: 960 }, crop, pad = 0, offsetY = 0, bg = "#111", radius = 0, filter }) {
  const { fps } = useVideoConfig();
  const c = crop ?? { x: 0, y: 0, w: 1, h: 1 };
  const [sw, sh] = size;
  const s = Math.min((box.w - 2 * pad) / (c.w * sw), (box.h - 2 * pad) / (c.h * sh));
  const vw = c.w * sw * s, vh = c.h * sh * s;
  const left = (box.w - vw) / 2, top = (box.h - vh) / 2 + offsetY;
  return (
    <AbsoluteFill style={{ background: bg, overflow: "hidden" }}>
      <div style={{ position: "absolute", left, top, width: vw, height: vh, overflow: "hidden", borderRadius: radius }}>
        {/* @remotion/media <Video> (WebCodecs): precise, fast seeks and buffer-aware by default — a split
            screen plays two videos at once and OffthreadVideo's <video> tags stall the Studio preview */}
        <Video
          src={previewSrc(src)}
          trimBefore={Math.round(from * fps)}
          playbackRate={speed}
          volume={volume}
          muted={!volume}
          style={{ position: "absolute", width: sw * s, height: sh * s, left: -c.x * sw * s, top: -c.y * sh * s, maxWidth: "none", filter }}
        />
      </div>
    </AbsoluteFill>
  );
}

// Every shot of a buildTimeline() result in its own premounted Sequence.
// renderOver(shot) draws on top of each shot (subtitles, labels...).
export function ShotTrack({ shots, dir, fit, defaultVolume, renderOver }) {
  const { fps } = useVideoConfig();
  return (
    <>
      {shots.map((s, i) => (
        <Sequence key={i} from={s.startF} durationInFrames={s.durF} premountFor={fps}>
          <Shot shot={s} dir={dir} fit={fit} defaultVolume={defaultVolume}>
            {renderOver?.(s, i)}
          </Shot>
        </Sequence>
      ))}
    </>
  );
}
