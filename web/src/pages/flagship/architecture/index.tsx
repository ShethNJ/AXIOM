import { useRef, useState, type PointerEvent, type ReactNode } from "react";
import { Braces, ClipboardCheck, GitBranch, Minus, Plus, RotateCcw } from "lucide-react";
import { Link } from "react-router-dom";
import { edges, levels, nodes, system, type Level, type NodeId } from "./system";
import traceRaw from "./project-alpha-trace.json?raw";
import "./architecture.css";

type Event = { seq: number; day: number; phase: string; actor: string; summary: string };
type Recording = {
  objective: string;
  mode: string;
  status: string;
  spend: number;
  execution: string;
  verdicts: { check: string; passed: boolean }[];
  trace: Event[];
};
const recorded = JSON.parse(traceRaw) as Recording;
const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const groups = ["Evidence & inputs", "Orchestration", "Math engines", "Decision gates", "Operations"];
const view = { width: 840, height: 420, nodeWidth: 144, nodeHeight: 46 };

function graphPath(from: NodeId, to: NodeId) {
  const start = system[from];
  const finish = system[to];
  const half = view.nodeHeight / 2;
  const sx = start.x + view.nodeWidth;
  const sy = start.y + half;
  const ty = finish.y + half;
  if (from === "runtime" && to === "world") {
    const cx = finish.x + view.nodeWidth / 2;
    return `M ${start.x + view.nodeWidth / 2} ${start.y + view.nodeHeight} V 398 H ${cx} V ${finish.y + view.nodeHeight}`;
  }
  if (start.x === finish.x && start.y < finish.y && from !== "cp") {
    return `M ${start.x + view.nodeWidth / 2} ${start.y + view.nodeHeight} V ${finish.y}`;
  }
  if (start.x === finish.x) {
    const route = sx + 10;
    return `M ${sx} ${sy} H ${route} V ${ty} H ${sx}`;
  }
  const tx = finish.x;
  const cx = (sx + tx) / 2;
  return `M ${sx} ${sy} C ${cx} ${sy}, ${cx} ${ty}, ${tx} ${ty}`;
}

export function SystemGraph({ selected, select }: { selected: NodeId; select: (node: NodeId) => void }) {
  const [zoom, setZoom] = useState(100);
  const [dragging, setDragging] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; left: number; top: number }>(null);
  const updateZoom = (change: number) => setZoom((current) => Math.min(175, Math.max(80, current + change)));
  const linked = new Set(edges.flatMap((edge) => edge.from === selected ? [edge.to] : edge.to === selected ? [edge.from] : []));

  function startPan(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType !== "mouse" || event.button !== 0 || (event.target as HTMLElement).closest("button")) return;
    const element = event.currentTarget;
    drag.current = { x: event.clientX, y: event.clientY, left: element.scrollLeft, top: element.scrollTop };
    element.setPointerCapture(event.pointerId);
    setDragging(true);
  }
  function pan(event: PointerEvent<HTMLDivElement>) {
    if (drag.current) {
      event.currentTarget.scrollLeft = drag.current.left - event.clientX + drag.current.x;
      event.currentTarget.scrollTop = drag.current.top - event.clientY + drag.current.y;
    }
  }
  function stopPan() {
    drag.current = null;
    setDragging(false);
  }
  const scale = zoom / 100;
  return (
    <div className="ax-graph-panel">
      <header className="ax-graph-head">
        <label className="ax-module-picker"><span className="sr-only">Architecture component</span>
          <select value={selected} onChange={(event) => {
            const id = event.target.value as NodeId;
            select(id);
            viewport.current?.scrollTo({ left: Math.max(0, system[id].x * scale - 30), top: Math.max(0, system[id].y * scale - 30) });
          }}>{nodes.map(([id, node]) => <option key={id} value={id}>{node.title}</option>)}</select>
        </label>
        <div className="ax-zoom" role="group" aria-label="Diagram zoom">
          <button type="button" aria-label="Zoom out" onClick={() => updateZoom(-15)} disabled={zoom === 80}><Minus size={15} /></button>
          <output aria-label="Zoom level">{zoom}%</output>
          <button type="button" aria-label="Zoom in" onClick={() => updateZoom(15)} disabled={zoom === 175}><Plus size={15} /></button>
          <button type="button" aria-label="Reset diagram view" onClick={() => { setZoom(100); viewport.current?.scrollTo(0, 0); }}><RotateCcw size={14} /></button>
        </div>
      </header>
      <div className="ax-viewport" data-dragging={dragging || undefined} ref={viewport} tabIndex={0}
        role="region" aria-label="Pannable system diagram" onPointerDown={startPan} onPointerMove={pan}
        onPointerCancel={stopPan} onPointerUp={stopPan} onLostPointerCapture={stopPan}>
        <div className="ax-graph-sizer" style={{ width: view.width * scale, height: view.height * scale }}>
          <div className="ax-graph" style={{ width: view.width, height: view.height, transform: `scale(${scale})` }}>
            <svg viewBox={`0 0 ${view.width} ${view.height}`} aria-hidden="true" className="ax-edges">
              <defs>
                <marker id="ax-arrow" viewBox="0 0 7 7" refX="6" refY="3.5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0 7 3.5 0 7Z" /></marker>
                <marker id="ax-arrow-in" viewBox="0 0 7 7" refX="6" refY="3.5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0 7 3.5 0 7Z" /></marker>
                <marker id="ax-arrow-out" viewBox="0 0 7 7" refX="6" refY="3.5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0 7 3.5 0 7Z" /></marker>
              </defs>
              {edges.map(({ from, to }) => {
                const direction = to === selected ? "in" : from === selected ? "out" : undefined;
                return <path key={`${from}-${to}`} d={graphPath(from, to)} data-direction={direction} markerEnd={`url(#ax-arrow${direction ? `-${direction}` : ""})`} />;
              })}
            </svg>
            {groups.map((group, index) => <span className="ax-lane" key={group} style={{ left: 20 + index * 164 }}>{group}</span>)}
            {nodes.map(([id, node]) => <button key={id} type="button" className="ax-node" style={{ left: node.x, top: node.y, width: view.nodeWidth, height: view.nodeHeight }}
              aria-pressed={id === selected} aria-label={node.title} data-group={node.group} data-linked={linked.has(id) || undefined} onClick={() => select(id)}>
              <i aria-hidden="true" />{node.label ?? node.title}
            </button>)}
          </div>
        </div>
      </div>
      <footer className="ax-graph-key"><span><i className="ax-key-in" /> Upstream</span><span><i className="ax-key-out" /> Downstream</span><span>Drag to pan</span></footer>
    </div>
  );
}

export function ModuleInspector({ selected, select }: { selected: NodeId; select: (id: NodeId) => void }) {
  const [level, setLevel] = useState<Level>("Conceptual");
  const module = nodes.find(([id]) => id === selected)![1];
  const detail = { Conceptual: module.concept, Engineering: module.engineering, Mathematics: module.mathematics }[level];
  const incoming = edges.filter((edge) => edge.to === selected);
  const outgoing = edges.filter((edge) => edge.from === selected);
  const evidence = module.trace && recorded.trace.find((item) => item.phase === module.trace?.[0] && item.summary.includes(module.trace?.[1] ?? ""));

  return (
    <aside className="ax-inspector" aria-label="Selected component details">
      <p className="fx-eyebrow">{module.group}</p>
      <h3>{module.title}</h3>
      <div className="ax-levels" role="group" aria-label="Explanation level">{levels.map((item) => (
        <button key={item} type="button" aria-pressed={level === item} onClick={() => setLevel(item)}>{item}</button>
      ))}</div>
      <p className="ax-inspector-copy">{detail}</p>
      <dl className="ax-io"><div><dt>Receives</dt><dd>{module.input}</dd></div><div><dt>Returns</dt><dd>{module.output}</dd></div></dl>
      <details className="ax-inspector-disclosure"><summary>Repository modules and limits</summary>
        <ul>{module.modules.map((path) => <li key={path}><code>{path}</code></li>)}</ul>
        <p>{module.limit}</p>
      </details>
      {(incoming.length > 0 || outgoing.length > 0) && <details className="ax-inspector-disclosure"><summary>Connected components</summary>
        {incoming.length > 0 && <ul aria-label="Incoming connections">{incoming.map((edge) => <li key={edge.from}><button type="button" onClick={() => select(edge.from)}>{system[edge.from].title}</button><small>{edge.label}</small></li>)}</ul>}
        {outgoing.length > 0 && <ul aria-label="Outgoing connections">{outgoing.map((edge) => <li key={edge.to}><button type="button" onClick={() => select(edge.to)}>{system[edge.to].title}</button><small>{edge.label}</small></li>)}</ul>}
      </details>}
      {evidence && <details className="ax-inspector-disclosure"><summary>Recorded Project Alpha event</summary><p>{evidence.summary}</p></details>}
      {module.link && (module.link[1].startsWith("#") ? <a className="ax-text-link" href={module.link[1]}>{module.link[0]}</a> : <Link className="ax-text-link" to={module.link[1]}>{module.link[0]}</Link>)}
    </aside>
  );
}

const stages = [
  { name: "Interpret", node: "contract", phase: "interpret", match: "contract validated", text: "The requested milestone, deadline, delay cost and budget are structured and checked." },
  { name: "Plan", node: "conductor", phase: "plan", match: "capability composition", text: "The conductor records the capabilities it resolves for the recovery objective." },
  { name: "Compare", node: "voi", phase: "select", match: "exact_expectimax", text: "The observed result favors reserving an option and asking for the transformer update before making a purchase." },
  { name: "Verify", node: "verify", phase: "verify", match: "checks passed", text: "The proposed decision is checked before requesting authorization." },
  { name: "Authorize", node: "approval", phase: "request_approval", match: "via the web channel", text: "The test operator signs the current approval through the authenticated web channel." },
  { name: "Update", node: "world", phase: "observe", match: "Bayesian update", text: "A simulated supplier answer updates the belief state. The next planning pass recommends acting now." },
  { name: "Execute", node: "runtime", phase: "monitor", match: "mission complete", text: "The second approved step dispatches to the simulated outbox. The mission records completion." },
] as const;

function RecordedTrace({ select }: { select: (id: NodeId) => void }) {
  const [index, setIndex] = useState(0);
  const step = stages[index];
  const event = recorded.trace.find((entry) => entry.phase === step.phase && entry.summary.includes(step.match));
  return (
    <section className="ax-section fx-wrap" aria-labelledby="ax-recorded-title">
      <div className="ax-section-heading">
        <div><p className="fx-eyebrow">Recorded Project Alpha mission</p><h2 id="ax-recorded-title">Follow one decision.</h2></div>
        <p>A local API run on a synthetic project, with deterministic interpretation and simulated actions.</p>
      </div>
      <div className="ax-trace">
        <blockquote>{recorded.objective}</blockquote>
        <div className="ax-trace-steps" role="group" aria-label="Recorded mission stages">
          {stages.map((stage, position) => <button type="button" key={stage.name} aria-pressed={position === index} onClick={() => { setIndex(position); select(stage.node); }}>{stage.name}</button>)}
        </div>
        <div className="ax-trace-result" aria-live="polite">
          <div><p className="fx-eyebrow">{step.name}</p><p>{step.text}</p><a className="ax-text-link" href="#architecture-map" onClick={() => select(step.node)}>Inspect {system[step.node].title.toLowerCase()}</a></div>
          <div className="ax-trace-event">
            <p className="fx-eyebrow">{event ? `${event.actor} · day ${event.day} · event ${event.seq}` : "Event unavailable"}</p>
            {event && <p>{event.summary}</p>}
          </div>
        </div>
        <div className="ax-recording-meta"><span>{currency.format(recorded.spend)} modeled spend</span><span>{recorded.verdicts.filter((item) => item.passed).length}/{recorded.verdicts.length} certificate rechecks passed</span><span>{recorded.execution} execution</span></div>
      </div>
    </section>
  );
}

function Integrations() {
  const [mode, setMode] = useState<"MCP" | "HTTP">("MCP");
  return (
    <section className="ax-section ax-integrations fx-wrap" aria-labelledby="ax-interfaces-title">
      <div className="ax-section-heading"><div><p className="fx-eyebrow">Integration</p><h2 id="ax-interfaces-title">Use the same engines from your tools.</h2></div></div>
      <div className="ax-integration-grid">
        <article>
          <Braces size={20} aria-hidden="true" />
          <h3>Run an analysis or advance a mission</h3>
          <div className="ax-levels" role="group" aria-label="Integration protocol">
            {(["MCP", "HTTP"] as const).map((item) => <button type="button" key={item} aria-pressed={mode === item} onClick={() => setMode(item)}>{item}</button>)}
          </div>
          {mode === "MCP" ? <>
            <p>Launch the stdio server from the repository. A client can discover typed analyzer tools, create a mission and read pending approval requests.</p>
            <pre>{"python -m cpath.mcp_server\n\nmission_create({ objective: \"Diagnose Hall 2 energization\" })\nmission_status({ mission_id: \"<id>\" })\nmission_step({ mission_id: \"<id>\" })"}</pre>
          </> : <>
            <p>Use the local API for full request schemas, specialist specifications, mission state and hypothetical decision sweeps.</p>
            <pre>{"GET /api/openapi.json\nGET /api/v6/specialists\nPOST /api/v6/missions\n  {\"objective\": \"Diagnose Hall 2 energization\"}\nGET /api/v6/missions/<id>/decision"}</pre>
          </>}
        </article>
        <article>
          <ClipboardCheck size={20} aria-hidden="true" />
          <h3>Check what a result actually establishes</h3>
          <p>A schedule certificate verifies a formal property of a supplied network. An evidence check ties a claim to a source span or verified reading. A real-world claim still depends on its source, interpretation and underlying facts.</p>
          <p>Consequential actions require current human approval. The local mission API supports confirmation through the authenticated web or CLI channel.</p>
          <Link className="ax-text-link" to="/trust-center">Inspect evidence and certificates</Link>
          <details className="ax-reproduce"><summary>Reproduce the recorded mission</summary>
            <p>Run these commands from the repository root after installing the Python dependencies. The capture uses a temporary local mission store and writes a public trace.</p>
            <pre>{"python -m web.src.pages.flagship.architecture.capture_trace\npython -m pytest tests/test_v6_conductor.py tests/test_v6_api.py"}</pre>
          </details>
        </article>
      </div>
    </section>
  );
}

const tools = [
  ["Schedule control", "/control-tower"], ["Digital twin", "/digital-twin"], ["Decision boundaries", "/decision-intelligence"],
  ["Risk & optimization", "/risk-lab"], ["Evidence & trust", "/trust-center"], ["Event replanning", "/judge-mode"],
  ["Evidence records", "/evidence"], ["Activity & approvals", "/activity"], ["Decision analysis", "/decision"], ["Hypothesis workbench", "/judge"], ["Objective jobs", "/workspace"], ["Project briefing", "/briefing"],
];

export default function ArchitecturePage({ landscape }: { landscape?: ReactNode }) {
  const [selected, setSelected] = useState<NodeId>("conductor");
  return (
    <div className="ax-page">
      <section className="ax-hero fx-wrap" aria-labelledby="ax-title">
        <div><p className="fx-eyebrow">Under the hood</p><h1 id="ax-title">How a decision<br />is made.</h1></div>
        <p>Follow an objective through evidence, mathematical engines and human approval. Select a component to inspect its inputs, outputs and guarantees.</p>
      </section>
      <section className="ax-section ax-map-section fx-wrap" id="architecture-map" aria-labelledby="ax-map-title">
        <div className="ax-section-heading ax-section-compact"><div><p className="fx-eyebrow"><GitBranch size={16} aria-hidden="true" /> System map</p><h2 id="ax-map-title">From objective to action.</h2></div></div>
        <div className="ax-system-grid"><SystemGraph selected={selected} select={setSelected} /><ModuleInspector selected={selected} select={setSelected} /></div>
      </section>
      <RecordedTrace select={setSelected} />
      <div className="ax-landscape">{landscape ?? <div id="decision-landscape" className="ax-section fx-wrap"><Link className="fx-button" to="/decision-intelligence">Explore decision boundaries</Link></div>}</div>
      <Integrations />
      <section className="ax-section ax-tools fx-wrap" aria-labelledby="ax-tools-heading">
        <div className="ax-section-heading"><div><p className="fx-eyebrow">Operational workbenches</p><h2 id="ax-tools-heading">Inspect the underlying tools.</h2></div></div>
        <div className="ax-tool-links">{tools.map(([label, path]) => <Link key={path} to={path}>{label}</Link>)}</div>
      </section>
    </div>
  );
}
