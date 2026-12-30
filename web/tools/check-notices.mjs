import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { notices } from "./notices.mjs";

const read = (file) => readFileSync(file, "utf8").trim();
const shared = ["lucide-react", "react", "react-dom", "scheduler"];
const validators = [
    "ajv",
    "ajv-formats",
    "fast-deep-equal",
    "fast-uri",
    "json-schema-traverse",
];

for (const [dir, names] of [
    ["dist", [...shared, ...validators]],
    ["dist/login", shared],
]) {
    test(`${dir} ships standalone notices for its own bundle`, () => {
        const text = read(dir + "/LICENSES.madk.txt");
        assert.ok(text.includes(read("../LICENSE")));
        const entries = JSON.parse(read(dir + "/licenses.json"));
        assert.equal(text, notices(entries).trim());
        assert.deepEqual(entries.map((e) => e.name).sort(), [...names].sort());
        for (const name of names) {
            const pkg = JSON.parse(read(`node_modules/${name}/package.json`));
            const original = read(`node_modules/${name}/LICENSE`);
            assert.ok(
                text.includes(
                    `${name}@${pkg.version} (${pkg.license})\n${original}`,
                ),
            );
        }
        if (dir.endsWith("/login")) assert.ok(!text.includes("ajv@"));
    });
}

test("Reject duplicate, changed and incomplete Vite entries", () => {
    const [item] = JSON.parse(read("dist/licenses.json"));
    for (const [entries, message] of [
        [[item, item], /Duplicate dependency/],
        [[{ ...item, version: "0.0.0" }], /locked dependency/],
        [[{ ...item, identifier: "unknown" }], /locked dependency/],
        [[{ ...item, text: item.text.slice(0, 30) }], /Incomplete license/],
    ]) {
        assert.throws(() => notices(entries), message);
    }
});
