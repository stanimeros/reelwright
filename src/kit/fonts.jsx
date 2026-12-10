// Fonts from the shared library (public/library/fonts/*.ttf|otf|woff2), for any
// client. Registers @font-face rules once per `id` and holds the render
// (delayRender) until every face can draw `sample` — pass Greek text so a font
// without Greek glyphs is caught instead of silently falling back.
//
//   loadLibraryFonts("sg-fonts", [["Playpen Sans", "PlaypenSans-Bold.ttf", "700"], ...]);
//
// Call it at module level in the client's widgets/Brand.jsx.
import { continueRender, delayRender, staticFile } from "remotion";

const FORMAT = { ttf: "truetype", otf: "opentype", woff2: "woff2", woff: "woff" };

export function loadLibraryFonts(id, faces, sample = "Αβγ Abc") {
  if (typeof document === "undefined" || document.getElementById(id)) return;
  const handle = delayRender(`Loading fonts (${id})`);
  const style = document.createElement("style");
  style.id = id;
  style.textContent = faces
    .map(([family, file, weight = "400"]) => {
      const fmt = FORMAT[file.split(".").pop().toLowerCase()] ?? "truetype";
      return `@font-face { font-family: '${family}'; font-weight: ${weight}; font-display: block; src: url('${staticFile(`library/fonts/${file}`)}') format('${fmt}'); }`;
    })
    .join("\n");
  document.head.appendChild(style);
  Promise.all(faces.map(([family, , weight = "400"]) => document.fonts.load(`${String(weight).split(" ")[0]} 40px '${family}'`, sample)))
    .catch((err) => console.error(`fonts ${id} failed to load`, err))
    .then(() => continueRender(handle));
}
