/** Build the UI once so the backend can serve web/dist (skip with E2E_SKIP_BUILD=1). */
import { execSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";

export default function globalSetup() {
  const web = path.resolve(import.meta.dirname, "..");
  if (process.env.E2E_SKIP_BUILD === "1" && existsSync(path.join(web, "dist", "index.html"))) return;
  execSync("npm run build", { cwd: web, stdio: "inherit" });
}
