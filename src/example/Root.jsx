// example's compositions — collected by src/index.jsx (every src/<client>/Root.jsx).
// tools/video/register_composition.py --client example … adds new ones at the top.
import { Composition, Folder } from "remotion";
import { ReelVideo_demo, ReelVideo_demo_DURATION } from "./compositions/reel/demo/ReelVideo_demo";

export const Root = () => (
  <Folder name="example">
    <Composition id="example-reel-demo" component={ReelVideo_demo} durationInFrames={ReelVideo_demo_DURATION} fps={30} width={1080} height={1920} />
  </Folder>
);
