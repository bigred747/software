import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { handleApi } from "./server/market.mjs";

function marketApi(): Plugin {
  return {
    name: "terminal-market-api",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        if (!req.url?.startsWith("/api/")) {
          next();
          return;
        }
        const handled = await handleApi(req, res);
        if (!handled) next();
      });
    },
    configurePreviewServer(server) {
      server.middlewares.use(async (req, res, next) => {
        if (!req.url?.startsWith("/api/")) {
          next();
          return;
        }
        const handled = await handleApi(req, res);
        if (!handled) next();
      });
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss(), marketApi()],
  server: { host: "127.0.0.1", port: 8794, strictPort: true },
  preview: { host: "127.0.0.1", port: 8794, strictPort: true },
});
