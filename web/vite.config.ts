import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
// The API (`uv run poagent serve`) answers under /api; dev and preview forward to it.
const proxy = { "/api": { target: process.env.PLUMBLINE_API ?? "http://127.0.0.1:8000", changeOrigin: true } };
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, host: "127.0.0.1", proxy },
  preview: { port: 4173, host: "127.0.0.1", proxy },
});
