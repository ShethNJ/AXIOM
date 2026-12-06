import type { Constraint } from "@/api/types";
import { chainActivities, dayToDate, isNotAccepted, nodeActivity } from "./derive";

const c = (frm: string, to: string): Constraint => ({ kind: "precedence", frm, to, weight: 0, description: "", sources: [] });

describe("derive", () => {
  it("reads activity ids from distance-graph nodes", () => {
    expect(nodeActivity("A.s")).toBe("A");
    expect(nodeActivity("B-1.f")).toBe("B-1");
    expect(nodeActivity("Z")).toBeNull();
  });

  it("lists chain activities in the API's order", () => {
    expect(chainActivities([c("A.s", "Z"), c("A.f", "A.s"), c("B.s", "A.f"), c("Z", "B.f")])).toEqual(["A", "B"]);
  });

  it("recognises not-accepted verdicts, and nothing else", () => {
    expect(isNotAccepted("not accepted")).toBe(true);
    expect(isNotAccepted("Not accepted: LCB below target")).toBe(true);
    expect(isNotAccepted("accepted")).toBe(false);
    expect(isNotAccepted("validated alternative (costlier)")).toBe(false);
  });

  it("formats project days as calendar dates", () => {
    expect(dayToDate(0, "2026-12-07")).toBe("7 Dec 2026");
    expect(dayToDate(31, "2026-12-01")).toBe("1 Jan 2027");
    expect(dayToDate(3, undefined)).toBeNull();
  });
});
