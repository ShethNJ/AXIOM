import type { ProjectState } from "@/api/types";
import { buildBody, stateFromBody } from "./body";
import type { Baseline } from "./Controls";

// Test inputs only (not demo figures).
const base: Baseline = { milestone: "M", requiredDay: 10, targetPct: 80, delayPerDay: 100 };
const project = { levers: [{ id: "L1", cost_usd: 5 }, { id: "L2", cost_usd: 7 }] } as unknown as ProjectState;
const unchanged = { deadline: 10, targetPct: 80, leversOff: [], prices: {}, delayPerDay: 100, docs: [] };

describe("judge request body", () => {
  it("is empty when nothing changed", () => {
    expect(buildBody(unchanged, base, project)).toEqual({});
  });

  it("sends only the fields that differ", () => {
    expect(buildBody({ ...unchanged, targetPct: 91 }, base, project)).toEqual({ target: 0.91 });
    expect(buildBody({ ...unchanged, deadline: 12, leversOff: ["L2", "L1"] }, base, project)).toEqual({ deadline_day: 12, levers_off: ["L1", "L2"] });
    expect(buildBody({ ...unchanged, prices: { L1: 5, L2: 9 } }, base, project)).toEqual({ lever_prices: { L2: 9 } });
    expect(buildBody({ ...unchanged, delayPerDay: 50 }, base, project)).toEqual({ delay_cost: { usd_per_day: 50 } });
  });

  it("drops price edits of a lever that is switched off", () => {
    expect(buildBody({ ...unchanged, leversOff: ["L2"], prices: { L2: 9 } }, base, project)).toEqual({ levers_off: ["L2"] });
  });

  it("round-trips a recorded body back into the controls", () => {
    const body = { target: 0.95, levers_off: ["L1"] };
    expect(buildBody(stateFromBody(body, base), base, project)).toEqual(body);
  });
});
