import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (file) => readFileSync(file, "utf8").trim();
const locked = JSON.parse(read("package-lock.json")).packages;

export function notices(entries) {
    const project = read("../LICENSE");
    assert.ok(project, "Missing project license");
    const parts = ["MADK\n" + project];
    const seen = new Set();
    for (const entry of entries) {
        const { name, version, identifier, text } = entry;
        const key = "node_modules/" + name;
        const pkg = locked[key];
        assert.ok(
            pkg &&
                pkg.version === version &&
                identifier &&
                pkg.license === identifier,
            "Check locked dependency " + name,
        );
        assert.ok(!seen.has(name), "Duplicate dependency " + name);
        seen.add(name);
        // Current Web packages all ship LICENSE, including Lucide's multi-part notice.
        const original = read(key + "/LICENSE");
        assert.ok(
            original && text === original,
            "Incomplete license for " + name,
        );
        parts.push(`${name}@${version} (${identifier})\n${original}`);
    }
    return parts.join("\n\n" + "-".repeat(72) + "\n\n") + "\n";
}
