import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";


//

// - base is the relative './': built js / css / favicon references resolve
//   against the page directory, so one build loads both under podium's
//   /web/ and under conductor's /p/{service_id}/web/ proxy prefix
//   (work item 288, design doc §8; conductor redirects the slash-less
//   /p/{id}/web to /p/{id}/web/ to keep the resolution directory stable);







export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    outDir: "../src/conductor/musical",
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:4099",
        changeOrigin: true,
      },
      "/ws": {
        target: "ws://127.0.0.1:4099",
        ws: true,
      },
    },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test-setup.ts"],
  },
});
