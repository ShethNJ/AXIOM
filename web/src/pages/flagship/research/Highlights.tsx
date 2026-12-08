import { Link } from "react-router-dom";
import { getPoints, topics, useC7Report } from "./data";
import "./research.css";

const comparison = getPoints(topics.find((topic) => topic.id === "c5")!, "heldout", "regret", "JSPLib");
const greedyRegret = comparison.find((point) => point.id === "baseline-greedy-one-step")?.value;
const regretReduction = comparison[0] && greedyRegret && (1 - comparison[0].value / greedyRegret);
const scheduling = getPoints(topics.find((topic) => topic.id === "scheduling")!, "heldout", "joint", "JSPLib");

export default function ResearchHighlights() {
  const outcome = useC7Report().data?.agents["axiom-v6-deterministic"]?.objective_complete;
  const results = [
    { topic: "c5", value: regretReduction ? `${Math.round(regretReduction * 100)}%` : "—", label: "Lower mean modeled regret", detail: "CIB C5 held-out against the greedy one-step policy. The paired confidence interval includes zero." },
    { topic: "scheduling", value: scheduling[0]?.count ?? "—", label: "Feasible, near-reference schedules", detail: `Unexposed JSPLib cases. Legacy scheduler ${scheduling[1]?.count ?? "unavailable"}.` },
    { topic: "c7", value: outcome ? `${outcome.k}/${outcome.n}` : "—", label: "Simulated workflows completed", detail: "Frozen CIB C7 held-out. Deterministic Axiom v6 with the evaluation bridge." },
  ];
  return (
    <div className="rx-highlights" aria-label="Selected benchmark results">
      {results.map((result) => <Link className="rx-highlight" key={result.topic} to={`/research/explore?topic=${result.topic}#benchmark-explorer`}>
        <strong>{result.value}</strong><span>{result.label}</span><small>{result.detail}</small>
      </Link>)}
    </div>
  );
}
