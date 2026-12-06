import { GLOSSARY } from "./glossary";

const REQUIRED = [
  "delta_star",
  "total_float",
  "binding_chain",
  "certificate",
  "lcb",
  "wilson",
  "bonferroni",
  "evpi",
  "evsi",
  "regret",
  "plan_hash",
] as const;

describe("glossary", () => {
  it.each(REQUIRED)("has a complete entry for %s", (id) => {
    const g = GLOSSARY[id];
    expect(g).toBeDefined();
    expect(g.term.length).toBeGreaterThan(1);
    expect(g.short.length).toBeGreaterThan(10);
    expect(g.body.length).toBeGreaterThan(60);
  });

  it("covers Δ*, EVPI/EVSI, Wilson and Bonferroni by name", () => {
    const terms = Object.values(GLOSSARY).map((g) => g.term).join(" | ");
    for (const t of ["Δ*", "EVPI", "EVSI", "Wilson", "Bonferroni", "LCB", "Plan hash", "Regret", "Total float", "Binding chain", "Certificate"])
      expect(terms).toContain(t);
  });
});
