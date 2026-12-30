import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { localWorker } from "./src/localWorker";
import path from "node:path";
import { fileURLToPath } from "node:url";

function alphaTabWorkerAssets(): Plugin {
  return {
    name: "alphatab-worker-assets",
    generateBundle() {
      // alphaTab resolves these modules beside the built app bundle.
      const directory = path.dirname(
        fileURLToPath(import.meta.resolve("@coderline/alphatab")),
      );
      for (const file of [
        "alphaTab.worker.mjs",
        "alphaTab.worklet.mjs",
        "alphaTab.core.mjs",
      ]) {
        this.emitFile({
          type: "asset",
          fileName: `assets/${file}`,
          source: readFileSync(path.join(directory, file)),
        });
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), alphaTabWorkerAssets(), localWorker()],
  // The app's version comes from the bundle config, the one macOS shows.
  define: {
    __APP_VERSION__: JSON.stringify(
      JSON.parse(readFileSync("src-tauri/tauri.conf.json", "utf8")).version,
    ),
  },
  optimizeDeps: { exclude: ["@coderline/alphatab"] },
  server: {
    port: 1420,
    strictPort: true,
    watch: {
      ignored: [
        "**/.runtime/**",
        "**/src-tauri/target/**",
        "**/.venv/**",
        "**/test-results/**",
      ],
    },
  },
  clearScreen: false,
});
