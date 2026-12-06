import { canonicalJson, replayFileFor } from "./client";

describe("replay addressing", () => {
  it("maps GET paths to fixture files", () => {
    expect(replayFileFor("/api/meta")).toBe("meta.json");
    expect(replayFileFor("/api/envelopes/risk")).toBe("envelopes/risk.json");
    expect(replayFileFor("/api/jobs/abc?x=1")).toBe("jobs/abc.json");
  });

  it("compares POST bodies independent of key order", () => {
    expect(canonicalJson({ b: 1, a: { d: [1, 2], c: "x" } })).toBe(canonicalJson({ a: { c: "x", d: [1, 2] }, b: 1 }));
    expect(canonicalJson({ a: undefined, b: 1 })).toBe(canonicalJson({ b: 1 }));
  });
});
