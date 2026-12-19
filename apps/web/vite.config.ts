import path from "node:path";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// .env lives at the repo root, not in apps/web. The empty third arg
// to loadEnv loads ALL keys (the default `VITE_` prefix filter would
// hide our shared API_URL / WEB_URL). See docs/PORTS.md for the
// single-source-of-truth rationale.
const REPO_ROOT = path.resolve(import.meta.dirname, "../..");

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, REPO_ROOT, "");
  const apiUrl = env.API_URL || "http://localhost:18000";
  const webUrl = env.WEB_URL || "http://localhost:15173";
  const docsUrl = env.DOCS_URL || process.env.DOCS_URL || "http://localhost:15174";
  const webPort = Number(new URL(webUrl).port) || 15173;

  return {
    plugins: [react()],
    define: {
      __TRIDE_DOCS_URL__: JSON.stringify(docsUrl),
    },
    resolve: {
      alias: {
        "@": path.resolve(import.meta.dirname, "./src"),
      },
    },
    server: {
      port: webPort,
      proxy: {
        "/v1": apiUrl,
        "/_internal": apiUrl,
        "/healthz": apiUrl,
      },
    },
    build: {
      outDir: "dist",
      emptyOutDir: true,
    },
  };
});
