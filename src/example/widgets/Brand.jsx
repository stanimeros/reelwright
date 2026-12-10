// Example client look — copy this folder to src/<your-client>/ and change it.
import { loadLibraryFonts } from "../../kit";

loadLibraryFonts("example-fonts", [
  ["Manrope", "Manrope-Variable.ttf", "200 800"],
  ["Playfair Display", "PlayfairDisplay-Variable.ttf", "400 900"],
]);

export const BRAND = {
  ink: "#0f1412",
  paper: "#f1eee6",
  accent: "#c8f25c",
  sans: "Manrope, sans-serif",
  serif: "'Playfair Display', serif",
};
