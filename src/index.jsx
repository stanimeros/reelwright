// Remotion entry: one <Folder> per client. Add compositions with
// tools/video/register_composition.py (inserts into the client's folder, no duplicates).
import { Composition, Folder, registerRoot } from "remotion";
import { ReelVideo_demo, ReelVideo_demo_DURATION } from "./example/compositions/reel/demo/ReelVideo_demo";

export const RemotionRoot = () => {
  return (
    <>
      <Folder name="example">
        <Composition id="example-reel-demo" component={ReelVideo_demo} durationInFrames={ReelVideo_demo_DURATION} fps={30} width={1080} height={1920} />
      </Folder>
    </>
  );
};

registerRoot(RemotionRoot);
