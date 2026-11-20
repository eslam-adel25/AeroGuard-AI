import { defineConfig, loadEnv } from "vite";
import type { ViteDevServer } from "vite";
import type { IncomingMessage, ServerResponse } from "node:http";
import type { Socket } from "node:net";
import react from "@vitejs/plugin-react";

function isAllowedGo2rtcMediaRequest(url: string | undefined) {
  const parsed = new URL(url || "/", "http://127.0.0.1");
  const source = parsed.searchParams.get("src");
  return (
    (parsed.pathname === "/go2rtc/api/stream.m3u8" ||
      parsed.pathname === "/go2rtc/api/ws") &&
    Boolean(source && /^[0-9a-f-]{36}$/i.test(source))
  );
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const isDesktop = mode === "desktop";
  const apiPort = isDesktop
    ? process.env.AEROGUARD_API_PORT || "8001"
    : process.env.AEROGUARD_API_PORT ||
      process.env.PORT ||
      env.AEROGUARD_API_PORT ||
      env.PORT ||
      "8002";
  if (isDesktop && Number(apiPort) === 8000) {
    throw new Error("Desktop API proxy must not target the Central port 8000.");
  }
  const target = isDesktop
    ? `http://127.0.0.1:${apiPort}`
    : env.VITE_API_PROXY_TARGET || `http://127.0.0.1:${apiPort}`;
  const applicationMode = isDesktop ? "desktop" : "website";

  return {
    define: {
      "import.meta.env.VITE_AEROGUARD_APP_MODE":
        JSON.stringify(applicationMode),
    },
    build: {
      outDir:
        process.env.AEROGUARD_RENDERER_OUTPUT_DIR ||
        (isDesktop ? "dist-desktop" : "dist"),
    },
    plugins: [
      react(),
      {
        name: "aeroguard-go2rtc-development-boundary",
        configureServer(server: ViteDevServer) {
          server.middlewares.use(
            (
              request: IncomingMessage,
              response: ServerResponse,
              next: () => void,
            ) => {
              if (
                request.url?.startsWith("/go2rtc") &&
                !isAllowedGo2rtcMediaRequest(request.url)
              ) {
                response.statusCode = 404;
                response.end();
                return;
              }
              next();
            },
          );
          server.httpServer?.on(
            "upgrade",
            (request: IncomingMessage, socket: Socket) => {
              if (
                request.url?.startsWith("/go2rtc") &&
                !isAllowedGo2rtcMediaRequest(request.url)
              ) {
                socket.end(
                  "HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n",
                );
              }
            },
          );
        },
      },
    ],
    server: {
      host: env.AEROGUARD_DEV_HOST || "127.0.0.1",
      port: isDesktop ? 5175 : 5174,
      strictPort: true,
      proxy: {
        "/api": {
          target,
          changeOrigin: true,
          secure: false,
        },
        "/ws": {
          target,
          changeOrigin: true,
          secure: false,
          ws: true,
        },
        "/uploads": {
          target,
          changeOrigin: true,
          secure: false,
        },
        "/go2rtc": {
          target: "http://127.0.0.1:1984",
          changeOrigin: true,
          ws: true,
          rewrite: (path) => path.replace(/^\/go2rtc/, ""),
          rewriteWsOrigin: true,
        },
      },
    },
  };
});
