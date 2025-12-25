import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/excel": "http://127.0.0.1:8000",
      "/locations": "http://127.0.0.1:8000",
      "/monitor": "http://127.0.0.1:8000",
      "/congestion": "http://127.0.0.1:8000",
      "/get-routes": "http://127.0.0.1:8000",
      "/mitigation": "http://127.0.0.1:8000"
    }
  }
});
