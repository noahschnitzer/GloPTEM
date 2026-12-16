import { defineConfig } from "@playwright/test";

// Browser tests play a fixture session into the built interface. They use the installed Chrome.
export default defineConfig({
  testDir: "e2e",
  use: { baseURL: "http://127.0.0.1:8123", channel: "chrome" },
  webServer: [
    {
      command: "npm run build && ../.venv/bin/gloptem demo ../examples/u2/records.jsonl --delay 0 --port 8123",
      url: "http://127.0.0.1:8123",
      reuseExistingServer: false,
    },
    {
      command: "../.venv/bin/gloptem demo ../examples/focus/records.jsonl --delay 0 --port 8124",
      url: "http://127.0.0.1:8124/api/setup",
      reuseExistingServer: false,
    },
    {
      // Its tests change the session, so they have one of their own.
      command: "../.venv/bin/gloptem demo ../examples/u2/records.jsonl --delay 0 --port 8125",
      url: "http://127.0.0.1:8125/api/setup",
      reuseExistingServer: false,
    },
    {
      command: "../.venv/bin/gloptem demo ../examples/u2/records.jsonl --delay 0 --port 8126",
      url: "http://127.0.0.1:8126/api/setup",
      reuseExistingServer: false,
    },
    {
      // A grid is planned in it for real (e2e/grid.spec.ts), so it has its own.
      command: "../.venv/bin/gloptem demo ../examples/u2/records.jsonl --delay 0 --port 8128",
      url: "http://127.0.0.1:8128/api/setup",
      reuseExistingServer: false,
    },
    {
      // The launcher with no session open, and an export file to open in it (e2e/tabs.spec.ts).
      command: "../.venv/bin/python e2e/fixtures/make_bundle.py && ../.venv/bin/gloptem setup --no-windows --sessions /tmp/gloptem-e2e/sessions --port 8127",
      url: "http://127.0.0.1:8127/api/setup",
      reuseExistingServer: false,
    },
  ],
});
