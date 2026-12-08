import { useQuery } from "@tanstack/react-query";
import { BatteryCharging, Clock3, RotateCcw, Zap } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { money, useAlpha } from "./data";

const delayDays = 6;
const deliveries = [
  { id: "UPS-SHIP", name: "Backup power delivery", detail: "Battery backup equipment", icon: BatteryCharging },
  { id: "SWGR-FAB", name: "Switchgear fabrication", detail: "Equipment that distributes power", icon: Zap },
] as const;
type Delivery = (typeof deliveries)[number];

export function LandingDecision() {
  const [delivery, setDelivery] = useState<Delivery>();
  const alpha = useAlpha();
  const baseline = alpha.data?.card.diagnose.result.milestones[0];
  const live = Boolean(alpha.data && !alpha.data.recorded);
  const scenario = useQuery({
    queryKey: ["landing", "delivery-delay", delivery?.id],
    enabled: Boolean(delivery && live),
    retry: false,
    staleTime: 60_000,
    queryFn: ({ signal }) => {
      if (!delivery) throw new Error("Select a delivery to calculate its impact.");
      return api.recompute({ activity_delays: { [delivery.id]: delayDays }, analyzers: ["diagnose", "recover"] }, signal);
    },
  });
  const forecast = delivery ? scenario.data?.diagnose?.result.milestones[0] : baseline;
  const plan = delivery ? scenario.data?.recover?.result.best_plan : alpha.data?.card.recover.result.best_plan;
  const delta = baseline && forecast ? forecast.earliest_day - baseline.earliest_day : undefined;
  const loading = alpha.isPending || Boolean(delivery && live && scenario.isPending);
  const headline = loading ? "Checking the project schedule…" :
    delivery && scenario.isError ? "Couldn’t check that delay" :
    delivery && delta === 0 ? "The project date stays put." :
    delivery && delta != null && delta > 0 ? `The project finishes ${delta} days later.` :
    forecast && forecast.slip_days > 0 ? `Already ${forecast.slip_days} days behind.` :
    forecast ? "The project is on schedule." : "Schedule unavailable";
  const detail = delivery && delta === 0
    ? "Other work already sets the finish date. Paying to rush this delivery would leave that date unchanged."
    : delivery && delta != null && delta > 0
      ? "Work that controls the finish date depends on this equipment. The finish moves later than the starting forecast."
      : "This data center is trying to turn on power by its target date. Test a delivery to see whether its delay reaches that date.";

  return <section className="fx-wrap fx-section fx-landing-decision" id="delay-demo">
    <div className="fx-delay-intro">
      <p className="fx-eyebrow">Try a delay · Synthetic Project Alpha</p>
      <h2>Same delay.<br />Different impact.</h2>
      <p className="fx-delay-explain">Add {delayDays} days to either delivery. See which one pushes back the finish and what it would cost to get back on track.</p>
      <div className="fx-delay-choices" aria-label="Choose a delivery to delay">
        {deliveries.map((option) => <button
          key={option.id} type="button" aria-pressed={delivery?.id === option.id}
          disabled={!live} onClick={() => setDelivery(option)}
        ><option.icon size={20} aria-hidden="true" /><span><strong>{option.name}</strong><small>{option.detail}</small></span><span className="fx-delay-tag">+{delayDays} days</span></button>)}
      </div>
      <div className="fx-delay-links">
        {delivery && <button type="button" className="fx-text-link" onClick={() => setDelivery(undefined)}><RotateCcw size={15} /> Reset to baseline</button>}
        <Link className="fx-text-link" to="/try#digital-twin">Explore the full project</Link>
      </div>
      {alpha.data?.recorded && <p className="fx-note">Showing the recorded baseline. Open the local backend to test a delay.</p>}
    </div>
    <div className="fx-delay-result" aria-live="polite" aria-busy={loading}>
      <div className="fx-delay-status"><Clock3 size={16} /><span>{alpha.data?.recorded ? "Recorded baseline" : delivery ? "Simulated delay" : "Baseline forecast"}</span></div>
      <h3>{headline}</h3>
      {scenario.isError && delivery ? <button type="button" className="fx-text-link" onClick={() => void scenario.refetch()}>Try the calculation again</button> : <p>{detail}</p>}
      <dl className="fx-delay-dates" data-scenario={Boolean(delivery)}>
        <div><dt>Target finish</dt><dd>{baseline ? `Day ${baseline.required_day}` : "—"}</dd></div>
        {delivery && <div><dt>Before this delay</dt><dd>{baseline ? `Day ${baseline.earliest_day}` : "—"}</dd></div>}
        <div><dt>{delivery ? "With this delay" : "Forecast finish"}</dt><dd>{forecast ? `Day ${forecast.earliest_day}` : "—"}</dd></div>
      </dl>
      <div className="fx-delay-recovery">
        <span>Lowest-cost plan that meets the target</span>
        <strong>{plan ? money(plan.cost_usd) : "—"}</strong>
        <p>{plan && baseline ? `Finishes by day ${plan.new_earliest_day}. ${plan.lever_ids.map((id) => alpha.data?.project.levers.find((lever) => lever.id === id)?.name).filter(Boolean).join(" · ")}` :
          forecast ? "No on-time plan found with the options in this example." : "The engine checks the available recovery options."}</p>
      </div>
      <small>Costs are estimates for this synthetic project.</small>
    </div>
  </section>;
}
