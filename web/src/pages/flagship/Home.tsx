import { Play, Sparkles } from "lucide-react";
import { lazy, Suspense, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { money, useAlpha } from "./data";
import { PROMPTS } from "./chat/prompts";
import { Walkthrough } from "./Walkthrough";
import { LandingDecision } from "./LandingDecision";

const IntelligenceCore = lazy(() => import("@/components/axiom-scenes/IntelligenceCore"));
const ResearchHighlights = lazy(() => import("./research/Highlights"));

export function ObjectivePrompt() {
  const [objective, setObjective] = useState("");
  const navigate = useNavigate();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (objective.trim()) void navigate(`/try?${new URLSearchParams({ objective: objective.trim() })}`);
  }
  return <section className="fx-ask-band" id="start-mission">
    <div className="fx-wrap fx-ask-inner"><div><p className="fx-eyebrow"><Sparkles size={14} /> Try it yourself</p><h2>What would you like Axiom to solve?</h2><p>Give Project Alpha an objective. You will watch the agents and the maths work, approve the action yourself, and see the result.</p></div>
      <form onSubmit={submit} className="fx-objective-form">
        <label className="sr-only" htmlFor="flagship-objective">Project objective</label>
        <textarea id="flagship-objective" placeholder="What needs to happen, and what constraints matter?" value={objective} onChange={(event) => setObjective(event.target.value)} maxLength={1600} rows={3} required />
        <div className="fx-objective-action"><span>Project Alpha · Synthetic</span><button className="fx-button fx-button-mint" type="submit" disabled={!objective.trim()}>Run the mission</button></div>
        <div className="fx-quick-examples">{PROMPTS.map((prompt) => <button type="button" key={prompt.slug} onClick={() => void navigate(`/try?prompt=${prompt.slug}`)}>{prompt.title}</button>)}</div>
      </form>
    </div>
  </section>;
}

export default function Home() {
  const alpha = useAlpha().data;
  const milestone = alpha?.card.diagnose.result.milestones[0];
  const plan = alpha?.card.recover.result.best_plan;
  return <>
    <section className="fx-hero fx-landing-hero">
      <div className="fx-wrap fx-hero-grid">
        <div className="fx-hero-copy">
          <p className="fx-eyebrow">For construction project teams</p>
          <h1>A supplier is late. <em>What now?</em></h1>
          <p className="fx-hero-description">Axiom shows whether a late delivery will push back the whole project, compares ways to get back on schedule, and shows what each fix costs.</p>
          <div className="fx-hero-actions"><Link className="fx-button fx-button-mint" to="/#delay-demo"><Play size={16} /> Try a supplier delay</Link><Link className="fx-button fx-button-ghost" to="/try">Run your own mission</Link></div>
          {milestone && plan && <div className="fx-hero-proof">
            <span className="fx-hero-proof-label">Project Alpha · Synthetic example</span>
            <dl><div><dt>Forecast with no fix</dt><dd>{milestone.slip_days > 0 ? `${milestone.slip_days} days late` : "On time"}</dd></div>
              <div><dt>Lowest-cost on-time plan</dt><dd>{money(plan.cost_usd)}</dd></div></dl>
          </div>}
        </div>
        <div className="fx-core-area">
          <Suspense fallback={<div className="fx-core-wait" role="status">Loading the bridge…</div>}><IntelligenceCore /></Suspense>
        </div>
      </div>
    </section>
    <LandingDecision />
    <div className="fx-home-demo"><Walkthrough /></div>
    <section className="fx-research-strip"><div className="fx-wrap fx-section">
      <div className="fx-section-head"><div><p className="fx-eyebrow">Experimental evidence</p><h2>How we measured it.</h2></div><Link className="fx-text-link" to="/how-it-works#benchmarks">See the benchmarks</Link></div>
      <Suspense fallback={<p role="status">Loading published evaluation records…</p>}><ResearchHighlights /></Suspense>
    </div></section>
    <ObjectivePrompt />
  </>;
}
