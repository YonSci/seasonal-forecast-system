// MapLibre 6 looks for its worker next to its own module, which the bundler
// moves. Copy the worker into public/ so the site serves it at a fixed
// address; ForecastMap passes that address to setWorkerUrl.
import { copyFileSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
const source = require.resolve("maplibre-gl/dist/maplibre-gl-worker.mjs");
const target = path.resolve("public/maplibre/maplibre-gl-worker.mjs");
mkdirSync(path.dirname(target), { recursive: true });
copyFileSync(source, target);
console.log(`copied ${path.basename(source)} to ${path.relative(process.cwd(), target)}`);
