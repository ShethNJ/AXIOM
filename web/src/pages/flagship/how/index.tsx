import { ArrowRight, CircleCheck, FlaskConical, Scale, ShieldCheck, Sigma, Sparkles, UserCheck } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { Link } from "react-router-dom";
import { ModuleInspector, SystemGraph } from "../architecture";
import type { NodeId } from "../architecture/system";
import { LIMITS, LIVE_TESTS, MODEL_ROWS, SYSTEMS, type Cell } from "./benchmarks";
import "../architecture/architecture.css";
import "./how.css";

const ResearchHighlights = lazy(() => import("../research/Highlights"));

const STEPS = [
  { icon: Sparkles, title: "Understand", text: "A language model (DeepSeek V4.1 Flash by default) turns your sentence into a typed contract: deadline, budget, confidence target. Every value is checked against your words; disagreements become questions." },
  { icon: Sigma, title: "Decide with maths", text: "Specialist engines do the reasoning: temporal constraints find what binds the date, CP-SAT optimises schedules, Monte Carlo risk prices reliability, value-of-information decides whether to ask first." },
  { icon: ShieldCheck, title: "Verify", text: "An independent checker re-derives the result from the raw data and issues a certificate. Nothing unverified is proposed." },
  { icon: UserCheck, title: "You approve", text: "Consequential steps wait for a person, bound to the exact plan. If new evidence arrives, the old approval is void and Axiom replans." },
];

const percent = (c: Cell) => Math.round((c.k / c.n) * 100);

function ModelTable() {
  return <div className="hw-table" role="table" aria-label="Benchmarks against frontier models">
    <div className="hw-row hw-row-head" role="row"><span role="columnheader">Benchmark (held-out)</span>{SYSTEMS.map((s, i) => <span role="columnheader" key={s} data-series={i}>{s}</span>)}</div>
    {MODEL_ROWS.map((row) => <div className="hw-row" role="row" key={row.suite}>
      <span role="rowheader"><b>{row.suite}</b><small>{row.what}</small></span>
      {row.cells.map((cell, i) => {
        const best = Math.max(...row.cells.filter((c) => c.n >= 20).map(percent));
        return <span role="cell" key={SYSTEMS[i]} data-series={i} data-best={cell.n >= 20 && percent(cell) === best || undefined} title={cell.note}>
          <strong>{cell.k}/{cell.n}</strong>
          <i style={{ width: `${percent(cell)}%` }} />
          {cell.note && <small>{cell.note}</small>}
        </span>;
      })}
      {row.footnote && <p className="hw-foot" role="note">{row.footnote}</p>}
    </div>)}
  </div>;
}

export default function HowItWorks() {
  const [selected, setSelected] = useState<NodeId>("conductor");
  return <div className="hw-page">
    <section className="hw-hero fx-wrap">
      <p className="fx-eyebrow">How it works · Research</p>
      <h1>A model reads. Maths decides. <em>You approve.</em></h1>
      <p>Axiom uses a language model only where language is the problem. Every decision comes from engines whose answers can be checked, and every consequential action waits for a person.</p>
    </section>

    <section className="fx-wrap hw-steps" aria-label="The four stages">
      {STEPS.map(({ icon: Icon, title, text }, i) => <article key={title} style={{ animationDelay: `${i * 0.08}s` }}>
        <span><Icon size={18} /></span><small>0{i + 1}</small><h3>{title}</h3><p>{text}</p>
      </article>)}
    </section>

    <section className="ax-section ax-map-section fx-wrap" id="architecture-map" aria-labelledby="hw-map-title">
      <div className="hw-heading"><p className="fx-eyebrow">System map</p><h2 id="hw-map-title">Click any part to see what it does.</h2></div>
      <div className="ax-system-grid"><SystemGraph selected={selected} select={setSelected} /><ModuleInspector selected={selected} select={setSelected} /></div>
    </section>

    <section className="fx-wrap hw-section" id="benchmarks" aria-labelledby="hw-bench-title">
      <div className="hw-heading"><p className="fx-eyebrow"><Scale size={14} /> Benchmarks against frontier models</p><h2 id="hw-bench-title">Same held-out items, scored the same way.</h2>
        <p>On these tasks the engine <b>ties</b> the best models rather than beating them. What it adds is $0 cost, millisecond answers, identical results every run, and a certificate you can check.</p></div>
      <ModelTable />
      <p className="hw-source">Sources: <code>results/cli_runs/summary.json</code>, <code>results/cli_runs/summary_schedbench.json</code>. Model rows ran through vendor agent CLIs (Codex, Antigravity, Claude Code); medium or extra-high effort as recorded.</p>
    </section>

    <section className="fx-wrap hw-section" aria-labelledby="hw-ablation-title">
      <div className="hw-heading"><p className="fx-eyebrow"><FlaskConical size={14} /> What the engines add</p><h2 id="hw-ablation-title">Against simpler strategies.</h2></div>
      <Suspense fallback={<p role="status">Loading the evaluation records…</p>}><ResearchHighlights /></Suspense>
    </section>

    <section className="fx-wrap hw-section" aria-labelledby="hw-live-title">
      <div className="hw-heading"><p className="fx-eyebrow"><Sparkles size={14} /> Runtime language models</p><h2 id="hw-live-title">Tested inside full missions.</h2>
        <p>Five end-to-end development missions per model through the Cline API (interpretation, specialist composition, optimisation, document reading, verification, replanning). These are integration tests, not a benchmark.</p></div>
      <div className="hw-live">{LIVE_TESTS.map((t) => <article key={t.model}>
        <header><h3>{t.model}</h3><small>{t.route}</small></header>
        {t.live != null ? <div className="hw-dots" aria-label={`${t.live} of ${t.n} missions succeeded live`}>{Array.from({ length: t.n }, (_, i) => <i key={i} data-ok={i < t.live || undefined} />)}<strong>{t.live}/{t.n} live</strong></div> : <div className="hw-dots"><strong>Not run yet</strong></div>}
        <dl><div><dt>Outcomes correct</dt><dd>{t.correct != null ? `${t.correct}/${t.n}` : "—"}</dd></div><div><dt>Cost</dt><dd>{t.cost}</dd></div><div><dt>Model time</dt><dd>{t.latency}</dd></div></dl>
        <p>{t.note}</p>
      </article>)}</div>
    </section>

    <section className="fx-wrap hw-section hw-limits" aria-labelledby="hw-limits-title">
      <div className="hw-heading"><p className="fx-eyebrow"><CircleCheck size={14} /> Read with care</p><h2 id="hw-limits-title">What these results do not show.</h2></div>
      <ul>{LIMITS.map((item) => <li key={item}>{item}</li>)}</ul>
      <div className="hw-links">
        <Link className="fx-button fx-button-mint" to="/try">Try a mission <ArrowRight size={15} /></Link>
        <Link className="fx-text-link" to="/research/lab">Full research lab</Link>
        <Link className="fx-text-link" to="/missions">Advanced mission workspace</Link>
      </div>
    </section>
  </div>;
}
