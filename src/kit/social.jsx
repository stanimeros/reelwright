// Social UI look-alikes drawn over footage.
//
// <CommentCard text="Πόσο κοστίζει μια εφαρμογή;" label="Ερώτηση που ακούω συχνά"
//              at={0} outAt={90} font={BODY} accent="#FFD000" />
// An Instagram-style "reply to comment" sticker: white card, round avatar,
// small grey label, the comment in bold. Springs in at `at`, shrinks away
// toward the top at `outAt` (omit to keep it). Position with `top` / `width`
// (centered). Default x 140–940: the right rail's 140 px mirrored on the left,
// so the card sits on the frame's center (540) and clear of the IG/TikTok buttons.
import { useCurrentFrame, useVideoConfig } from "remotion";
import { SPRINGS, lerp, sp } from "./motion";

export function CommentCard({ text, label, at = 0, outAt, top = 290, left = 140, width = 800, font = "Arial, sans-serif", accent = "#FFD000", avatar = "?", size = 50 }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const p = at <= 0 ? 1 : f < at ? 0 : sp(f, fps, at, SPRINGS.pop);
  const q = outAt == null || f < outAt ? 0 : sp(f, fps, outAt, SPRINGS.soft);
  const scale = lerp(p, 0, 1, 0.7, 1) * lerp(q, 0, 1, 1, 0.6);
  return (
    <div style={{ position: "absolute", top, left, width, display: "flex", justifyContent: "center", opacity: p * (1 - q), transform: `translateY(${(1 - p) * 40 - q * 120}px) scale(${scale})`, transformOrigin: "50% 0%" }}>
      <div style={{ display: "flex", gap: 24, alignItems: "flex-start", background: "#fff", borderRadius: 34, padding: "28px 34px 32px", boxShadow: "0 18px 50px rgba(0,0,0,0.35)", maxWidth: width }}>
        <div style={{ flex: "none", width: 76, height: 76, borderRadius: 76, background: accent, display: "flex", alignItems: "center", justifyContent: "center", fontFamily: font, fontWeight: 700, fontSize: 44, color: "#111" }}>{avatar}</div>
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {label && <span style={{ fontFamily: font, fontWeight: 700, fontSize: 30, color: "#8a8a8a" }}>{label}</span>}
          <span style={{ fontFamily: font, fontWeight: 700, fontSize: size, lineHeight: 1.18, color: "#111" }}>{text}</span>
        </div>
      </div>
    </div>
  );
}
