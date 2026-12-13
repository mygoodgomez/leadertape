import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The built page is served by `leadertape serve` from the Python package.
// In development (`npm run dev`), API calls go to a running `leadertape serve`.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: "../src/leadertape/server/static", emptyOutDir: true },
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
});
