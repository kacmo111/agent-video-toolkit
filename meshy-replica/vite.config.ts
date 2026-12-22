import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
  },
  build: {
    // Three.js core is a single upstream module: 689 KB minified, about 176 KB gzip.
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("/node_modules/three/")) return "three-core";
          if (id.includes("/node_modules/three-stdlib/")) return "three-stdlib";
          if (id.includes("/node_modules/@react-three/")) return "react-three";
          if (id.includes("/node_modules/")) return "vendor";
        },
      },
    },
  },
});
