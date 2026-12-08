import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ChartNoAxesCombined, Download, Files, FlaskConical } from "lucide-react";
import { Distribution } from "./Distribution";
import { Figure, downloadFigure, downloadRecords } from "./Figure";
import ResearchHighlights from "./Highlights";
import { formatMetric, getPoints, journey, metrics, sources, splitLabel, topics, useC7Report, type Metric, type Split } from "./data";
import "./research.css";

const heroTopic = topics.find((topic) => topic.id === "c5")!;
const heroPoints = getPoints(heroTopic, "heldout", "regret", "JSPLib").slice(0, 3);

function ResearchJourney() {
  const [stage, setStage] = useState(0);
  const selected = journey[stage];
  return (
    <section className="rx-section fx-wrap" aria-labelledby="rx-journey-heading">
      <div className="rx-section-heading">
        <p className="fx-eyebrow">Research journey</p>
        <h2 id="rx-journey-heading">Each engine answers a different question.</h2>
      </div>
      <div className="rx-journey">
        <div className="rx-journey-nav" role="group" aria-label="Research milestones">
          {journey.map((item, index) => (
            <button type="button" key={item.topic} className="rx-journey-step" aria-pressed={stage === index} onClick={() => setStage(index)}>
              <span className="rx-journey-marker" aria-hidden="true" /><span>{item.label}</span>
            </button>
          ))}
        </div>
        <article className="rx-journey-detail" aria-live="polite">
          <p className="fx-eyebrow">{selected.label}</p>
          <h3>{selected.title}</h3>
          <p>{selected.text}</p>
          <Link to={`/research?topic=${selected.topic}#benchmark-explorer`} className="rx-inline-link">Inspect the experiment</Link>
        </article>
      </div>
    </section>
  );
}

function BenchmarkExplorer() {
  const [params, setParams] = useSearchParams();
  const topic = topics.find((item) => item.id === params.get("topic")) ?? heroTopic;
  const [choices, setChoices] = useState<Partial<Record<string, { metric?: Metric; split?: Split }>>>({});
  const [dataset, setDataset] = useState<"JSPLib" | "RCPSP-SM">("JSPLib");
  const [active, setActive] = useState<string>();
  const { data: c7, isPending: c7Pending, isError: c7Error } = useC7Report();
  const split = choices[topic.id]?.split ?? topic.splits[0];
  const metric = choices[topic.id]?.metric ?? topic.metrics[0];
  const points = getPoints(topic, split, metric, dataset, c7);
  const selected = points.find((point) => point.id === active) ?? points[0];
  const source = topic.id === "c7" ? sources.c7 : topic.id === "scheduling" ? sources[split === "diagnostic" ? "diagnostic" : "heldout"] : sources.cib;
  const filename = `axiom-${topic.id}-${split}-${metric}`;

  return (
    <section id="benchmark-explorer" className="rx-section rx-explorer fx-wrap" aria-labelledby="benchmark-heading">
      <div className="rx-section-heading rx-heading-split">
        <div><p className="fx-eyebrow">Benchmark explorer</p><h2 id="benchmark-heading">Compare the results.</h2></div>
        <Link className="fx-button" to="/research/lab">Open full research lab</Link>
      </div>
      <div className="rx-topic-list" role="group" aria-label="Benchmark questions">
        {topics.map((item) => <button key={item.id} type="button" aria-pressed={topic.id === item.id} onClick={() => {
          setActive(undefined);
          const next = new URLSearchParams(params);
          next.set("topic", item.id);
          setParams(next, { replace: true, preventScrollReset: true });
        }}>{item.label}</button>)}
      </div>
      <div className="rx-explorer-grid">
        <article className="rx-canvas">
          <div className="rx-canvas-top">
            <div><p className="fx-eyebrow">{topic.id === "scheduling" ? "SCHEDBench v2" : `CIB ${topic.id.toUpperCase()}`}</p><h3>{topic.question}</h3></div>
            <ChartNoAxesCombined size={22} aria-hidden="true" />
          </div>
          <div className="rx-filters">
            <label>Metric<select value={metric} onChange={(event) => setChoices({ ...choices, [topic.id]: { ...choices[topic.id], metric: event.target.value as Metric } })}>
              {topic.metrics.map((item) => <option key={item} value={item}>{metrics[item].label}</option>)}
            </select></label>
            <label>Split<select value={split} onChange={(event) => setChoices({ ...choices, [topic.id]: { ...choices[topic.id], split: event.target.value as Split } })}>
              {topic.splits.map((item) => <option key={item} value={item}>{splitLabel[item]}</option>)}
            </select></label>
            {topic.id === "scheduling" && <label>Dataset<select value={dataset} onChange={(event) => setDataset(event.target.value as typeof dataset)}>
              <option value="JSPLib">JSPLib</option><option value="RCPSP-SM">RCPSP-SM</option>
            </select></label>}
          </div>
          {points.length > 0 ? <>
            <Figure points={points} metric={metric} active={selected?.id} onSelect={setActive} />
            <div className="rx-canvas-footer">
              <span>{metrics[metric].axis}{points.some((point) => point.interval) ? " · 95% intervals where reported" : ""}</span>
              <button type="button" className="rx-icon-action" onClick={() => downloadFigure(filename, `${topic.label} · ${splitLabel[split]}`, source, metric, points)}><Download size={15} /> Figure</button>
            </div>
          </> : <p role="status" className="rx-empty">{topic.id === "c7" && c7Pending ? "Loading the frozen report…" : topic.id === "c7" && c7Error ? "The frozen report could not be loaded." : "The selected record has no scored rows for this metric."}</p>}
        </article>
        <aside className="rx-method">
          <p className="fx-eyebrow"><FlaskConical size={15} aria-hidden="true" /> Methodology</p>
          <p>{topic.method}</p>
          <h4>What the result can support</h4>
          <p>{topic.limit}</p>
          {selected && <div className="rx-inspection" aria-live="polite">
            <div className="rx-record-title"><strong>{selected.label}</strong><span>{formatMetric(selected.value, metric)}</span></div>
            {selected.interval && <p>Recorded interval {formatMetric(selected.interval[0], metric)} to {formatMetric(selected.interval[1], metric)}.</p>}
            <details><summary>Inspect source record</summary><code>{source}</code><pre>{JSON.stringify(selected.raw, null, 2)}</pre></details>
            <button type="button" className="rx-icon-action" onClick={() => downloadRecords(filename, source, metric, points)}><Files size={15} /> Download records</button>
          </div>}
        </aside>
      </div>
      {((topic.id === "c5" && split === "heldout" && metric === "regret") || (topic.id === "scheduling" && dataset === "JSPLib")) && (
        <Distribution key={`${topic.id}-${split}`} kind={topic.id === "c5" ? "c5" : "scheduling"} split={split} />
      )}
    </section>
  );
}

export default function ResearchPage() {
  return (
    <div className="rx-page">
      <section className="rx-hero fx-wrap" aria-labelledby="rx-heading">
        <div className="rx-hero-copy">
          <p className="fx-eyebrow">Research</p>
          <h1 id="rx-heading">How we know<br />what works.</h1>
          <p>Good decisions are measurable. Explore the experiments behind Axiom’s scheduling, economic reasoning and ability to adapt when the evidence changes.</p>
          <a className="fx-button" href="#benchmark-explorer">Explore the evidence</a>
        </div>
        <div className="rx-hero-figure">
          <div className="rx-hero-figure-head"><span className="fx-eyebrow">CIB C5 · Held-out · Synthetic</span><ChartNoAxesCombined size={19} aria-hidden="true" /></div>
          <h2>What does it cost to decide too early?</h2>
          <Figure points={heroPoints} metric="regret" />
          <p>Mean modeled regret per case. Lower is better. Whiskers show recorded 95% intervals.</p>
        </div>
      </section>
      <div className="rx-result-band"><div className="fx-wrap"><ResearchHighlights /></div></div>
      <ResearchJourney />
      <BenchmarkExplorer />
      <section className="rx-section rx-next fx-wrap" aria-labelledby="rx-next-heading">
        <div><p className="fx-eyebrow">From experiment to implementation</p><h2 id="rx-next-heading">Follow a decision through the system.</h2></div>
        <Link className="fx-button" to="/under-the-hood">Explore the architecture</Link>
      </section>
    </div>
  );
}
