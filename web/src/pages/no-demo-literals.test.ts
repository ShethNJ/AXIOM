/**
 * UI_BRIEF rule 1 for the files this worker owns: no demo figure is typed into page or component source.
 * The list is the brief's examples plus their formatted forms. wUI-test owns the repo-wide version.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOTS = ["src/pages/control-tower", "src/pages/decision", "src/pages/judge", "src/components", "src/lib"];
const FORBIDDEN = [/\b13000\b/, /\b13,000\b/, /\b59500\b/, /\b59,500\b/, /\b48620\b/, /\b48,620\b/, /\b0\.325\b/, /\b0\.944\b/, /\b0\.3202\b/];

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? files(p) : /\.(ts|tsx)$/.test(f) && !/\.test\.tsx?$/.test(f) ? [p] : [];
  });
}

describe("no demo numbers in source", () => {
  it.each(ROOTS)("%s has none", (root) => {
    for (const f of files(root)) {
      const text = readFileSync(f, "utf-8");
      for (const re of FORBIDDEN) expect({ file: f, hit: re.test(text) }).toEqual({ file: f, hit: false });
    }
  });
});
