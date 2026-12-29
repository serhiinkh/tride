import { defineConfig } from "vite";

export default defineConfig({
  // GitHub Pages serves the page below /tride/.
  base: "./",
  // three.js is one large library, loaded after the text.
  build: { chunkSizeWarningLimit: 700 },
});
