import { existsSync } from "node:fs";
import { defineConfig } from "@playwright/test";
export default defineConfig({
    webServer: {
        command: "npm run dev -- --port 5173 --strictPort",
        url: "http://localhost:5173",
        reuseExistingServer: true,
    },
    use: {
        baseURL: "http://localhost:5173",
        launchOptions: {
            executablePath:
                process.env.CHROMIUM_PATH ||
                (existsSync("/usr/bin/chromium")
                    ? "/usr/bin/chromium"
                    : undefined),
        },
    },
});
