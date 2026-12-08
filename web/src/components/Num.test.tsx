import { render, screen } from "@testing-library/react";
import { Num } from "./Num";

describe("<Num>", () => {
  it("refuses undefined: renders a missing marker, never a number", () => {
    const { container } = render(<Num value={undefined} unit="usd" source="recover.result.best_plan.cost_usd" />);
    const el = container.querySelector("[data-missing]");
    expect(el).not.toBeNull();
    expect(el).toHaveAttribute("data-source", "recover.result.best_plan.cost_usd");
    expect(container.textContent).not.toMatch(/\d/);
  });

  it("refuses null and NaN", () => {
    const { container } = render(
      <>
        <Num value={null} unit="prob" source="a" />
        <Num value={Number.NaN} unit="days" source="b" />
      </>,
    );
    expect(container.querySelectorAll("[data-missing]")).toHaveLength(2);
  });

  it("renders a value with its unit and source", () => {
    render(<Num value={0.5} unit="prob" source="risk.result.best_plan.p_on_time" />);
    const el = screen.getByText("50.0%");
    expect(el).toHaveAttribute("data-source", "risk.result.best_plan.p_on_time");
    expect(el).toHaveAttribute("data-unit", "prob");
  });

  it("formats money and days", () => {
    render(
      <>
        <Num value={1234} unit="usd" source="x" />
        <Num value={1} unit="days" source="y" />
        <Num value={3} unit="day" source="z" />
      </>,
    );
    expect(screen.getByText("$1,234")).toBeInTheDocument();
    expect(screen.getByText("1 day")).toBeInTheDocument();
    expect(screen.getByText("day 3")).toBeInTheDocument();
  });
});
