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
import { AbsoluteFill, Img, OffthreadVideo, Sequence, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Audio, Video } from "@remotion/media";
import { lerp } from "./motion";

const PHOTO_EXT = /\.(jpe?g|png|webp|heic)$/i;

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
  const videoSrc = staticFile(/\.\w+$/.test(path) ? path : `${path}.mov`);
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
