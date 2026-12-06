/**
 * UI_BRIEF rule 1 for the wUI-pages folders: no demo figure is typed into page source (fixtures and tests
 * excluded). Same list as src/pages/no-demo-literals.test.ts (the brief's examples and their formatted forms).
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOTS = [
  "src/pages/workspace",
  "src/pages/activity",
  "src/pages/evidence",
  "src/pages/research",
];
const FORBIDDEN = [
  /\b13000\b/,
  /\b13,000\b/,
  /\b59500\b/,
  /\b59,500\b/,
  /\b48620\b/,
  /\b48,620\b/,
  /\b0\.325\b/,
  /\b0\.944\b/,
  /\b0\.3202\b/,
];

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) return f === "__fixtures__" ? [] : files(p);
    return /\.(ts|tsx)$/.test(f) &&
      !/\.test\.tsx?$/.test(f) &&
      f !== "test-utils.tsx"
      ? [p]
      : [];
  });
}

describe("no demo numbers in wUI-pages source", () => {
  it.each(ROOTS)("%s has none", (root) => {
    const list = files(root);
    expect(list.length).toBeGreaterThan(0);
    for (const f of list) {
      const text = readFileSync(f, "utf-8");
      for (const re of FORBIDDEN)
        expect({ file: f, hit: re.test(text) }).toEqual({
          file: f,
          hit: false,
        });
    }
  });
});
