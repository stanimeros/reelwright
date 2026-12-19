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

// StoreBadge: an App Store / Google Play button for an app reel's CTA (black pill, store logo,
// small line + store name). Text is a prop, so any language works; sizes scale with `height`.
//   <StoreBadge store="apple" sub="Download on the" height={120} />
//   <StoreBadge store="google" sub="Διαθέσιμο στο" height={120} />
const STORE = {
  apple: { name: "App Store", sub: "Download on the" },
  google: { name: "Google Play", sub: "GET IT ON" },
};
function AppleLogo({ size }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="#fff" aria-hidden>
      <path d="M16.37 12.6c-.02-2.26 1.85-3.35 1.93-3.4-1.05-1.54-2.69-1.75-3.27-1.77-1.39-.14-2.72.82-3.42.82-.71 0-1.8-.8-2.96-.78-1.52.02-2.92.89-3.7 2.25-1.58 2.74-.4 6.79 1.13 9.01.75 1.09 1.64 2.31 2.81 2.27 1.13-.05 1.55-.73 2.92-.73 1.36 0 1.75.73 2.94.71 1.22-.02 1.99-1.1 2.73-2.2.86-1.26 1.21-2.49 1.23-2.55-.03-.01-2.36-.9-2.38-3.58zM14.13 5.95c.62-.76 1.04-1.8.93-2.85-.9.04-1.99.6-2.63 1.35-.58.66-1.08 1.73-.95 2.75 1 .08 2.03-.51 2.65-1.25z" />
    </svg>
  );
}
function PlayLogo({ size }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden>
      <path d="M3.6 1.8 13.5 12 3.6 22.2c-.36-.2-.6-.6-.6-1.07V2.87c0-.47.24-.87.6-1.07z" fill="#00d7fe" />
      <path d="M16.8 8.7 13.5 12 3.6 1.8c.3-.17.68-.19 1.03 0l12.17 6.9z" fill="#32ff6a" />
      <path d="M16.8 15.3 4.63 22.2c-.35.2-.73.17-1.03 0L13.5 12l3.3 3.3z" fill="#ff3a44" />
      <path d="m20.4 12.98-3.6 2.32L13.5 12l3.3-3.3 3.6 2.32c.8.52.8 1.44 0 1.96z" fill="#ffd400" />
    </svg>
  );
}
export function StoreBadge({ store = "apple", sub, name, height = 110, style }) {
  const s = STORE[store] ?? STORE.apple;
  const h = height;
  return (
    <div style={{ height: h, display: "inline-flex", alignItems: "center", gap: h * 0.16, padding: `0 ${h * 0.34}px 0 ${h * 0.24}px`,
      background: "#000", borderRadius: h * 0.2, boxShadow: "0 0 0 2px rgba(255,255,255,0.35), 0 18px 50px rgba(0,0,0,0.35)",
      boxSizing: "border-box", whiteSpace: "nowrap", fontFamily: "'Google Sans', Arial, sans-serif", ...style }}>
      {store === "google" ? <PlayLogo size={h * 0.5} /> : <AppleLogo size={h * 0.56} />}
      <div style={{ display: "flex", flexDirection: "column", color: "#fff", lineHeight: 1.05 }}>
        <span style={{ fontSize: h * 0.2, fontWeight: 500, opacity: 0.9 }}>{sub ?? s.sub}</span>
        <span style={{ fontSize: h * 0.36, fontWeight: 700, letterSpacing: "-0.01em" }}>{name ?? s.name}</span>
      </div>
    </div>
  );
}
