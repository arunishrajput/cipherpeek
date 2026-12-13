import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `make web-dev`: the Vite dev server proxies the console's API, UI WebSocket and results
// files to `cipherpeek console serve` on :8080. `make web` builds into dist/, which the
// console serves itself. Everything (fonts included) is bundled; nothing loads from a CDN.
const CONSOLE = "http://127.0.0.1:8080";

export default defineConfig({
  plugins: [react()],
  build: { outDir: "dist", emptyOutDir: true, assetsInlineLimit: 0 },
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": CONSOLE,
      "/results": CONSOLE,
      "/ws": { target: CONSOLE.replace("http", "ws"), ws: true },
    },
  },
});
