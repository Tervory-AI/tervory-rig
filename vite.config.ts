import { defineConfig } from "vite";

// ES module build: the sample catalogue (api-base="mock") stays a separate,
// lazy-loaded chunk that only the demo ever downloads.
// The script-tag (UMD) bundle is built by vite.umd.config.ts without it.
export default defineConfig({
  build: {
    lib: {
      entry: new URL("./widget/src/index.ts", import.meta.url).pathname,
      name: "TervoryRig",
      formats: ["es"],
      fileName: () => "tervory-rig.js",
    },
    emptyOutDir: true,
    cssCodeSplit: false,
    rollupOptions: {
      output: {
        chunkFileNames: "tervory-rig-[name].js",
      },
    },
  },
});
