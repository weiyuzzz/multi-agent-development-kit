import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { build } from "vite";
import { notices } from "./notices.mjs";

// The login site can be deployed separately. Let Vite identify each bundle's modules.
for (const [root, outDir] of [
    [".", "dist"],
    ["login", "../dist/login"],
]) {
    await build({
        root,
        build: {
            outDir,
            emptyOutDir: true,
            license: { fileName: "licenses.json" },
        },
    });
    const dir = resolve(root, outDir);
    const entries = JSON.parse(readFileSync(dir + "/licenses.json", "utf8"));
    writeFileSync(dir + "/LICENSES.madk.txt", notices(entries), { flag: "wx" });
}
