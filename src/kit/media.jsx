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
import { createContext, useContext } from "react";
import { AbsoluteFill, Audio, Img, OffthreadVideo, Sequence, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Video } from "@remotion/media";
import { lerp } from "./motion";

const PHOTO_EXT = /\.(jpe?g|png|webp|heic)$/i;

// Set by kit TalkCamera: (composition frame) → @remotion/effects list for the
// footage. Inside it, video shots render with @remotion/media <Video> (the tag
// that takes WebGL `effects`); everywhere else they stay OffthreadVideo.
export const FootageFxContext = createContext(null);

export function Shot({ shot, dir, fit = "cover", defaultVolume = 1, children }) {
  const { fps } = useVideoConfig();
  const frame = useCurrentFrame();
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
        <Audio src={videoSrc} startFrom={Math.round((shot.from ?? 0) * fps)} playbackRate={shot.speed ?? 1} volume={shot.volume ?? defaultVolume} pauseWhenBuffering />
        {children}
      </>
    );
  }
  const fxAt = useContext(FootageFxContext);
  if (fxAt) {
    return (
      <AbsoluteFill style={{ overflow: "hidden" }}>
        {/* picture only: @remotion/media changes the pitch with playbackRate (measured +5.5 %
            at 1.06×) — the sound plays through remotion <Audio>, which keeps the voice's pitch */}
        <Audio src={videoSrc} startFrom={Math.round((shot.from ?? 0) * fps)} playbackRate={shot.speed ?? 1} volume={shot.volume ?? defaultVolume} pauseWhenBuffering />
        <Video
          src={videoSrc}
          muted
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
        volume={shot.volume ?? defaultVolume}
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
