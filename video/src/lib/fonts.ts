import { loadFont } from "@remotion/fonts";
import { staticFile } from "remotion";

// Local copies of the dashboard's fonts (scripts/assets.sh copies them from @fontsource).
const fonts: [string, string, string][] = [
  ["B612", "b612-latin-400-normal.woff2", "400"],
  ["B612", "b612-latin-700-normal.woff2", "700"],
  ["B612 Mono", "b612-mono-latin-400-normal.woff2", "400"],
  ["B612 Mono", "b612-mono-latin-700-normal.woff2", "700"],
  ["Barlow Condensed", "barlow-condensed-latin-500-normal.woff2", "500"],
  ["Barlow Condensed", "barlow-condensed-latin-600-normal.woff2", "600"],
  ["Barlow Condensed", "barlow-condensed-latin-700-normal.woff2", "700"],
  ["Barlow", "barlow-latin-400-normal.woff2", "400"],
  ["Barlow", "barlow-latin-500-normal.woff2", "500"],
  ["Barlow", "barlow-latin-600-normal.woff2", "600"],
];

for (const [family, file, weight] of fonts) {
  loadFont({ family, url: staticFile(`fonts/${file}`), weight });
}
