import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The built page is served by `leadertape serve` from the Python package.
// In development (`npm run dev`), API calls go to a running `leadertape serve`.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../src/leadertape/server/static",
    emptyOutDir: true,
    rollupOptions: {
      // The page, and the pretend Mac app of `leadertape serve --fake-host` (src/fakehost.tsx): at a name of its own,
      // outside assets/, which the server serves only under that flag.
      input: { index: "index.html", fakehost: "src/fakehost.tsx" },
      output: { entryFileNames: (chunk) => (chunk.name === "fakehost" ? "fakehost.js" : "assets/[name]-[hash].js") },
    },
  },
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
});
