import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target:
          process.env.VITE_API_PROXY_TARGET ||
          (process.env.E2E_API_PORT
            ? `http://127.0.0.1:${process.env.E2E_API_PORT}`
            : "http://127.0.0.1:8000"),
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/testSetup.ts",
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
  },
});
