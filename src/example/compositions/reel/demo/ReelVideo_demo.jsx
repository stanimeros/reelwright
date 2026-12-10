// Demo reel: pure JSX, no footage — runs on a fresh clone. Shows the kit's letter
// animation, background motion, sounds picked by meaning and a feathered blur patch.
// A real talking reel starts from your footage instead: see the `video` skill, recipe B.
import { AbsoluteFill, Sequence } from "remotion";
import { BlurPatch, Burst, DotGrid, GlowOrbs, Grain, PopIn, Sfx, SplitText } from "../../../../kit";
import { BRAND } from "../../../widgets/Brand";

export const ReelVideo_demo_DURATION = 150;

const title = { fontFamily: BRAND.sans, fontWeight: 800, fontSize: 104, color: BRAND.paper, letterSpacing: -2 };
const accent = { fontFamily: BRAND.serif, fontStyle: "italic", fontWeight: 500, color: BRAND.accent };

export function ReelVideo_demo() {
  return (
    <AbsoluteFill style={{ background: BRAND.ink }}>
      <GlowOrbs colors={[BRAND.accent, "#4b6b5c"]} opacity={0.25} />
      <DotGrid color="rgba(241,238,230,0.08)" drift={[0, -0.5]} />
      <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", padding: 90 }}>
        <SplitText at={4} out={66} mode="rise" text={"Raw footage in,\n*reel* out."} style={title} accentStyle={accent} />
      </AbsoluteFill>
      <Sequence from={72}>
        <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", padding: 90 }}>
          <SplitText at={0} mode="pop" text={"Your agent does\nthe *editing*."} style={title} accentStyle={accent} />
          <PopIn at={30} style={{ marginTop: 60, fontFamily: BRAND.sans, fontSize: 40, color: BRAND.paper, opacity: 0.7 }}>
            tools/video + src/kit + the video skill
          </PopIn>
        </AbsoluteFill>
      </Sequence>
      <Burst at={72} x={540} y={960} color={BRAND.accent} />
      {/* a "notification" hidden by a feathered blur */}
      <div style={{ position: "absolute", left: 270, top: 1530, width: 540, height: 100, borderRadius: 28, background: "rgba(241,238,230,0.92)", display: "flex", alignItems: "center", padding: "0 32px", fontFamily: BRAND.sans, fontSize: 28, color: BRAND.ink, whiteSpace: "nowrap" }}>
        New message: “are we still on for 6?”
      </div>
      <BlurPatch x={220} y={1490} w={640} h={180} blur={18} />
      <Grain opacity={0.05} />
      <Sfx src="swish" at={2} />
      <Sfx src="thud" at={72} />
      <Sfx src="ding" at={102} />
    </AbsoluteFill>
  );
}
