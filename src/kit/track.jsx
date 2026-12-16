// TrackShot — a shot from a locked-off camera that zooms in and FOLLOWS one small object (a drone, a
// ball), so it fills the frame instead of being a dot. The path comes from tools/video/track_object.py.
//
//   import PATH from "./tracks/takeoff.json";
//   <TrackShot src="IMG_1553" dir={MEDIA} from={0.7} speed={1.04} path={PATH} zoom={[[0, 1.2], [20, 1.9]]} />
//
// zoom: a number, or keyframes [[frame at 30 fps, scale], …] (eased). aim: where the object should sit in the
// frame ([0.5, 0.45] = centre, a bit high). The picture always covers the frame: near an edge the object
// drifts off-centre rather than showing black. Sound of the clip: `volume` (default 0 — the reel's own track).
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { EASE_SMOOTH } from "./camera";
import { Shot } from "./media";
import { CLAMP, srcTime } from "./motion";

// position [x, y] (0..1) of the tracked object at source time t
export function trackAt(path, t) {
  const p = path.points;
  if (t <= p[0][0]) return [p[0][1], p[0][2]];
  const i = p.findIndex((q) => q[0] >= t);
  if (i < 0) return [p.at(-1)[1], p.at(-1)[2]];
  const [a, b] = [p[i - 1], p[i]];
  const k = (t - a[0]) / (b[0] - a[0] || 1);
  return [a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
}

export function TrackShot({ src, dir, from, speed = 1, path, zoom = 1.6, aim = [0.5, 0.45], filter, volume = 0, children }) {
  const f = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const K = fps / 30;
  const z = typeof zoom === "number" ? zoom : zoom.length < 2 ? zoom[0][1]
    : interpolate(f, zoom.map((k) => k[0] * K), zoom.map((k) => k[1]), { ...CLAMP, easing: EASE_SMOOTH });
  const [x, y] = trackAt(path, srcTime(f, fps, from, speed));
  const clamp = (v, size) => Math.min(0, Math.max(size - size * z, v));
  const tx = clamp(aim[0] * width - x * width * z, width);
  const ty = clamp(aim[1] * height - y * height * z, height);
  return (
    <AbsoluteFill style={{ overflow: "hidden" }}>
      <AbsoluteFill style={{ transformOrigin: "0 0", transform: `translate(${tx}px, ${ty}px) scale(${z})` }}>
        <Shot shot={{ src, from, speed, filter, volume, pos: "50% 50%" }} dir={dir} />
      </AbsoluteFill>
      {children}
    </AbsoluteFill>
  );
}
