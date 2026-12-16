import { defineConfig } from "@playwright/test";

const pythonBin =
  process.platform === "win32" ? "..\\.venv\\Scripts\\python.exe" : "../.venv/bin/python";
const apiPort = process.env.E2E_API_PORT || "8000";
const webPort = process.env.E2E_WEB_PORT || "5173";
const baseUrl = `http://127.0.0.1:${webPort}`;

export default defineConfig({
  testDir: "./e2e",
  reporter: [["list"]],
  timeout: 30000,
  use: {
    baseURL: baseUrl,
    headless: true,
  },
  webServer: [
    {
      command: `${pythonBin} ../scripts/e2e_server.py`,
      url: `http://127.0.0.1:${apiPort}/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 30000,
    },
    {
      command: `node ./node_modules/vite/bin/vite.js --host 127.0.0.1 --port ${webPort}`,
      url: baseUrl,
      reuseExistingServer: !process.env.CI,
      timeout: 30000,
      env: {
        ...process.env,
        VITE_API_PROXY_TARGET: `http://127.0.0.1:${apiPort}`,
        E2E_API_PORT: apiPort,
      },
    },
  ],
});
