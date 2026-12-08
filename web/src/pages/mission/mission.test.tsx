import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { connected } from "./graph";
import { Quote } from "./shared";
import { ExecutionTrace } from "./trace";

describe("mission workspace evidence and execution", () => {
  it("uses Python code-point offsets when highlighting a source span", () => {
    render(<Quote source={{ doc_id: "scripted", start: 2, end: 6, quote: "ship" }}
      document={{ doc_id: "scripted", kind: "email", sender: "scripted", sent_day: 0, text: "🧪 ship package" }} />);
    fireEvent.click(screen.getByText("Show exact span in document"));
    expect(screen.getByText("ship", { selector: "mark" })).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("refuses to highlight a mismatched quote", () => {
    render(<Quote source={{ doc_id: "scripted", start: 0, end: 4, quote: "ship" }}
      document={{ doc_id: "scripted", kind: "email", sender: "scripted", sent_day: 0, text: "hold package" }} />);
    expect(screen.getByRole("alert")).toHaveTextContent("The quote differs");
    expect(screen.queryByText("Show exact span in document")).not.toBeInTheDocument();
  });

  it("traverses graph relationships in either direction and terminates on cycles", () => {
    const edges = [{ from: "document", to: "claim" }, { from: "claim", to: "belief" }, { from: "belief", to: "claim" }];
    expect([...connected(edges, "claim", "downstream")]).toEqual(["belief"]);
    expect([...connected(edges, "belief", "upstream")]).toEqual(["claim", "document"]);
  });

  it("only shows actors for observed steps in a scripted trace", () => {
    render(<ExecutionTrace trace={[{
      seq: 1, phase: "observe", actor: "environment", summary: "Scripted event",
      day: 0, detail: {}, decision_id: "", usage: [], latency_ms: 0,
    }]} />);
    expect(screen.getByText("Scripted event")).toBeVisible();
    expect(screen.getByRole("button", { name: "observe Environment" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "interpret Unobserved" }));
    expect(screen.getByText("No execution recorded for this phase")).toBeVisible();
    expect(screen.queryByText("Scripted event")).not.toBeInTheDocument();
  });
});
