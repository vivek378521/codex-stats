import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  define: {
    "process.env.NODE_ENV": JSON.stringify("production"),
  },
  plugins: [react()],
  build: {
    outDir: "../../src/codex_stats",
    emptyOutDir: false,
    cssCodeSplit: false,
    lib: {
      entry: "src/main.tsx",
      name: "AgentCanvasBundle",
      formats: ["iife"],
      fileName: () => "canvas.js",
      cssFileName: "canvas",
    },
    rollupOptions: {
      output: {
        assetFileNames: "canvas.[ext]",
      },
    },
  },
});
