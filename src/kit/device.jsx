// Device mockups for product / website reels.
//
//   <Phone width={700} frame="#1a1b19" ring="#3a3d37">
//     <ScrollPage src={tiles} tileH={4000} pageW={1179} width={phoneScreenW(700)}
//       stops={[{ f: 0, y: 0 }, { f: 40, y: 2592 }, { f: 90, y: 7041 }]} />
//   </Phone>
//
// Phone: iPhone-style frame whose screen is the capture_app.py viewport (393×852 CSS
// px), children fill the screen. Colors are props — the client's look passes them.
// ScrollPage: a full-page screenshot (capture_app.py shot --full --reveal) scrolled
// inside the screen. `stops` = keyframes { f, y } with y in screenshot px (top edge of
// the screen); between stops it "scroll-brakes": a fast start that decelerates
// exponentially onto the stop (shotcraft scroll-brake-moves), so every stop reads as
// the page landing on that section. Holds the first / last y outside the stops.
import { Easing, Img, interpolate, useCurrentFrame } from "remotion";

export const EASE_BRAKE = Easing.bezier(0.12, 0.8, 0.2, 1); // fast launch, long exponential-like settle

export function Phone({ width = 640, frame = "#14141a", ring = "#3a3a44", screen = "#fff", shadow = "0 60px 140px rgba(0,0,0,0.5)", children, style }) {
  const bezel = Math.round(width * 0.03);
  const screenW = width - bezel * 2;
  const screenH = Math.round(screenW * (852 / 393));
  return (
    <div style={{ width, height: screenH + bezel * 2, padding: bezel, borderRadius: width * 0.15, background: frame,
      boxShadow: `${shadow}, 0 0 0 3px ${ring}`, boxSizing: "border-box", ...style }}>
      <div style={{ position: "relative", width: screenW, height: screenH, borderRadius: width * 0.125, overflow: "hidden", background: screen }}>
        {children}
        <div style={{ position: "absolute", top: screenW * 0.025, left: "50%", width: screenW * 0.3, height: screenW * 0.085, marginLeft: -screenW * 0.15, borderRadius: 999, background: "#000" }} />
      </div>
    </div>
  );
}

/** Screenshot y (px) at `frame` for brake-scroll keyframes. */
export function scrollAt(frame, stops, ease = EASE_BRAKE) {
  if (frame <= stops[0].f) return stops[0].y;
  for (let i = 1; i < stops.length; i++) {
    const a = stops[i - 1], b = stops[i];
    if (frame <= b.f) return interpolate(frame, [a.f, b.f], [a.y, b.y], { easing: b.ease ?? ease });
  }
  return stops[stops.length - 1].y;
}

/** Inner screen width of a <Phone width={w}> (for ScrollPage's `width`). */
export const phoneScreenW = (width) => width - Math.round(width * 0.03) * 2;

/** `src` = one screenshot, or the strips of `capture_app.py shot --full --tile N` (then tileH = N). */
export function ScrollPage({ src, pageW, width, stops, ease, tileH }) {
  const frame = useCurrentFrame();
  const k = width / pageW; // screenshot px → screen px
  const y = scrollAt(frame, stops, ease) * k;
  const srcs = Array.isArray(src) ? src : [src];
  return (
    <div style={{ position: "absolute", left: 0, top: 0, width, transform: `translateY(${-y}px)` }}>
      {srcs.map((s, i) => (
        <Img key={s} src={s} style={{ position: "absolute", left: 0, top: (tileH ?? 0) * i * k, width, display: "block" }} />
      ))}
    </div>
  );
}
