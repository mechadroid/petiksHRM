import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The browser talks to one address; /api is passed on to Django.
// changeOrigin must stay false: Django picks the client from the Host name.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    allowedHosts: [".localhost"],
    proxy: { "/api": { target: process.env.API_TARGET ?? "http://localhost:8000", changeOrigin: false } },
  },
});
