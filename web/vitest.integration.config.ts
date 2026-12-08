/// <reference types="vitest/config" />
/**
 * Frontend integration tests (web/tests/**), owned by wUI-test. Reuses vite.config.ts (the @ alias, plugins,
 * jsdom, src/test-setup.ts) and only swaps the test file set, so `npm test` (src unit tests) is unaffected.
 *   npm run test:integration
 */
import { defineConfig } from "vite";
import base from "./vite.config.ts";

export default defineConfig((env) => {
  const config = base(env);
  return {
    ...config,
    test: {
      ...config.test,
      include: ["tests/**/*.test.{ts,tsx}"],
      restoreMocks: true,
      unstubGlobals: true,
    },
  };
});
