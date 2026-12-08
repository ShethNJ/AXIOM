import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { I1Frontier, I2DecisionMap, I3Timeline, parseInteractive } from "./index";
import type { DecisionData, FrontierData, TimelineData } from "./types";

// The committed replay files written by python -m bench.research_lab.interactive (real engine outputs).
const load = (name: "frontier" | "decision" | "timeline") =>
  parseInteractive(name, JSON.parse(readFileSync(join(process.cwd(), "public/research/interactive", `${name}.json`), "utf-8")));

describe("interactive research views (replay JSON)", () => {
  it("I1 shows the engine's accepted set at the target and reacts to the slider and lever toggles", () => {
    const d = load("frontier") as FrontierData;
    render(<I1Frontier data={d} />);
    const t = d.targets.find((r) => r.target === d.target_fact?.minimum)!;
    const acc = t.claims.find((c) => c.verdict === "accepted")!;
    const panel = screen.getByRole("region", { name: "Engine answer at the target" });
    expect(panel.textContent).toContain(acc.lever_ids.join(" + "));
    expect(screen.getByTestId("selected-ring")).toBeInTheDocument();
    // move the slider to the last target: the panel must follow the exported row for that target
    const last = d.targets[d.targets.length - 1];
    fireEvent.change(screen.getByLabelText(/Reliability target/), { target: { value: String(d.targets.length - 1) } });
    expect(panel.textContent).toContain(last.status === "unreachable" ? "Unreachable" : "Accepted");
    // clear the levers: the readout shows the empty set's exported numbers
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    const none = d.subsets.find((s) => s.key === "(none)")!;
    expect(screen.getByRole("region", { name: "Selected lever set" }).textContent).toContain(`${(none.report.p_on_time * 100).toFixed(1)}%`);
    fireEvent.click(screen.getByRole("button", { name: "Show table" }));
    expect(within(screen.getByRole("table", { name: /Every lever set/ })).getAllByRole("row")).toHaveLength(d.subsets.length + 1);
  });

  it("I2 colours every cell by the engine's class and moves focus with the arrow keys", () => {
    const d = load("decision") as DecisionData;
    const { container } = render(<I2DecisionMap data={d} />);
    const sw = d.sweeps[0];
    const f = sw.facet.values.indexOf(sw.facet.base_value!);
    const cells = container.querySelectorAll("[data-cell]");
    expect(cells).toHaveLength(sw.x.values.length * sw.y.values.length);
    const bx = sw.x.values.indexOf(sw.x.base_value!);
    const by = sw.y.values.indexOf(sw.y.base_value!);
    const base = container.querySelector(`[data-cell="${f}:${bx}:${by}"]`)!;
    expect(base.getAttribute("data-class")).toBe(d.baseline.class);
    expect(base.getAttribute("tabindex")).toBe("0");
    fireEvent.focus(base);
    fireEvent.keyDown(base, { key: "ArrowRight" });
    const right = sw.cells.find((c) => c.f === f && c.xi === Math.min(bx + 1, sw.x.values.length - 1) && c.yi === by)!;
    expect(within(screen.getByTestId("cell-details")).getByText(/Engine chooses/).textContent).toContain(right.class === "reserve+ask" ? "reserve + ask" : right.class.split(" ")[0]);
  });

  it("I3 links each marker to its evidence quote", () => {
    const d = load("timeline") as TimelineData;
    const opened: string[] = [];
    const { container } = render(<I3Timeline data={d} onOpenEvidence={(e) => opened.push(e.doc_id)} />);
    const zero = d.markers.find((m) => m.kind === "zero_impact" && m.evidence.length > 0)!;
    const el = container.querySelector(`[data-marker="${zero.id}"]`)!;
    fireEvent.click(el);
    const panel = screen.getByTestId("marker-evidence");
    expect(panel.textContent).toContain(zero.label);
    expect(panel.textContent).toContain(zero.evidence[0].quote);
    fireEvent.click(within(panel).getAllByRole("button")[0]);
    expect(opened[0]).toBe(zero.evidence[0].doc_id);
    expect(container.querySelectorAll('[data-kind="binding"]').length).toBe(d.markers.filter((m) => m.kind === "binding").length);
  });

  it("rejects a file without the expected schema", () => {
    expect(() => parseInteractive("frontier", { schema: "x" })).toThrow(/schema/);
  });
});
