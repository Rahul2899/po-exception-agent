import { cloudflare } from "@cloudflare/vite-plugin";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// When PLUMBLINE_API is set (local Python FastAPI dev), proxy /api to FastAPI;
// otherwise integrate the Cloudflare Worker + Static Assets plugin for `cf dev` / `cf build` / `cf deploy`.
const useLocalPython = Boolean(process.env.PLUMBLINE_API);
const proxy = { "/api": { target: process.env.PLUMBLINE_API ?? "http://127.0.0.1:8000", changeOrigin: true } };

export default defineConfig({
  plugins: [react(), tailwindcss(), ...(useLocalPython ? [] : [cloudflare()])],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, host: "127.0.0.1", ...(useLocalPython ? { proxy } : {}) },
  preview: { port: 4173, host: "127.0.0.1", proxy },
});
