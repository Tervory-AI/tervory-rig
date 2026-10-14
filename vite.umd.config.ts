import { defineConfig } from "vite";

// Script-tag (UMD) bundle for retailer embeds. A UMD file cannot lazy-load a
// chunk, so the sample catalogue would be inlined. It is swapped for a stand-in
// that refuses api-base="mock". Runs after vite.config.ts; keeps its output.
export default defineConfig({
  resolve: {
    alias: [
      {
        find: /^\.\.\/mock\/index$/,
        replacement: new URL("./widget/src/mock/unavailable.ts", import.meta.url).pathname,
      },
    ],
  },
  build: {
    lib: {
      entry: new URL("./widget/src/index.ts", import.meta.url).pathname,
      name: "TervoryRig",
      formats: ["umd"],
      fileName: () => "tervory-rig.umd.js",
    },
    emptyOutDir: false,
    cssCodeSplit: false,
  },
});
