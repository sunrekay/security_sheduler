import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

// Локально фронт ходит в API напрямую через прокси Vite; в проде — один origin через edge-nginx.
export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      // Service worker отвечает index.html только на маршруты приложения. Навигации на Keycloak (/auth/...),
      // API и вебхуки идут в сеть: иначе редирект на форму входа перехватывается и приложение зацикливается на «Переходим ко входу».
      workbox: { navigateFallbackDenylist: [/^\/auth\//, /^\/api\//, /^\/webhooks\//, /^\/health$/] },
      manifest: {
        name: "Смены",
        short_name: "Смены",
        start_url: "/",
        display: "standalone",
        background_color: "#ffffff",
        theme_color: "#1f3a5f",
        icons: [{ src: "/icon.svg", sizes: "any", type: "image/svg+xml" }],
      },
    }),
  ],
  server: {
    port: 5174,
    proxy: { "/api": { target: process.env.VITE_API_TARGET ?? "http://localhost:8000", changeOrigin: true } },
  },
  build: { outDir: "dist", sourcemap: false },
});
