// Remotion entry. Every client registers its own compositions in src/<client>/Root.jsx
// (export const Root = one <Folder name="<client>">); this file just collects them, so
// client folders can stay out of git (see .gitignore) while the entry point is shared.
// Add compositions with tools/video/register_composition.py --client <client> …
import { registerRoot } from "remotion";

const roots = require.context("./", true, /^\.\/[^/]+\/Root\.jsx$/);
const ROOTS = roots.keys().sort().map((k) => roots(k).Root);

export const RemotionRoot = () => (
  <>
    {ROOTS.map((ClientRoot, i) => (
      <ClientRoot key={i} />
    ))}
  </>
);

registerRoot(RemotionRoot);
