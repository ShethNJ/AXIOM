/**
 * <Num> (UI_BRIEF rule 4, never fabricate): a missing backend value renders an explicit "missing" marker,
 * never a number, a zero or a placeholder. A real zero is still a number.
 */
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Num } from "@/components/Num";
import type { Unit } from "@/lib/format";

const UNITS: Unit[] = ["usd", "days", "day", "prob", "count", "ratio", "none"];

describe("<Num> refuses missing values", () => {
  it.each(UNITS)("undefined with unit %s renders no digit and names its source", (unit) => {
    const { container } = render(<Num value={undefined} unit={unit} source="api.card.recover.cost" />);
    const el = container.querySelector("[data-missing='true']");
    expect(el).not.toBeNull();
    expect(el).toHaveAttribute("data-source", "api.card.recover.cost");
    expect(el!.getAttribute("aria-label") ?? "").toMatch(/missing/i);
    expect(container.textContent ?? "").not.toMatch(/\d/);
    expect(container.textContent ?? "").not.toMatch(/\$|%/);
  });

  it.each([
    ["null", null],
    ["NaN", Number.NaN],
    ["Infinity", Number.POSITIVE_INFINITY],
    ["a numeric string", "5"],
    ["an object", {}],
  ])("%s is refused", (_label, value) => {
    const { container } = render(<Num value={value as unknown as number} unit="usd" source="x" />);
    expect(container.querySelector("[data-missing='true']")).not.toBeNull();
    expect(container.textContent ?? "").not.toMatch(/\d/);
  });

  it("a real zero is a value, not missing", () => {
    const { container } = render(<Num value={0} unit="usd" source="x" />);
    expect(container.querySelector("[data-missing]")).toBeNull();
    expect(container.textContent).toBe("$0");
  });

  it("a value keeps its source and unit for hover / audit", () => {
    const { container } = render(<Num value={0.25} unit="prob" source="risk.result.p" />);
    const el = container.querySelector("[data-source='risk.result.p']");
    expect(el).toHaveAttribute("data-unit", "prob");
    expect(el).toHaveTextContent("25.0%");
    expect(el!.getAttribute("title") ?? "").toContain("risk.result.p");
  });
});
