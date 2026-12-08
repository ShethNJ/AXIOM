import { Link } from "react-router-dom";
import { DecisionExperience } from "./DecisionExperience";
import { ObjectivePrompt } from "./Home";
import { Twin } from "./Twin";
import { Walkthrough } from "./Walkthrough";

export default function Try() {
  return <>
    <section className="fx-page-intro"><div className="fx-wrap"><p className="fx-eyebrow">Synthetic Project Alpha</p><h1>Put the deadline<br />to the test.</h1><p>Watch a recorded construction mission, change its assumptions, then give Axiom an objective of your own.</p><div className="fx-page-links"><a href="#walkthrough">Mission walkthrough</a><a href="#digital-twin">Project twin</a><a href="#decision-landscape">Decision landscape</a><Link to="/missions">Live mission workspace</Link></div></div></section>
    <Walkthrough heading={false} />
    <Twin />
    <div className="fx-research-strip"><DecisionExperience /></div>
    <ObjectivePrompt />
  </>;
}
