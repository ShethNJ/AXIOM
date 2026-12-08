import { useState } from "react";
import { formatMetric, metrics, type Metric, type Point } from "./data";

function extent(points: Point[], metric: Metric) {
  const smallest = Math.min(0, ...points.map((point) => point.interval?.[0] ?? point.value));
  const largest = Math.max(0, ...points.map((point) => point.interval?.[1] ?? point.value));
  if (metrics[metric].percent) return { lower: 0, upper: 1 };
  const order = 10 ** Math.floor(Math.log10(Math.max(largest, Math.abs(smallest)) || 1));
  const step = order / 2;
  return { lower: Math.floor(smallest / step) * step, upper: Math.max(step, Math.ceil(largest / step) * step) };
}

export function Figure({ points, metric, active, onSelect }: {
  points: Point[];
  metric: Metric;
  active?: string;
  onSelect?: (id: string) => void;
}) {
  const [hovered, setHovered] = useState<string>();
  const { lower, upper } = extent(points, metric);
  const position = (value: number) => ((value - lower) / (upper - lower)) * 100;
  const zero = position(0);
  const ticks = Array.from({ length: 5 }, (_, index) => lower + ((upper - lower) * index) / 4);

  return (
    <div className="rx-figure">
      <div className="rx-axis" aria-hidden="true">
        {ticks.map((tick) => <span key={tick}>{formatMetric(tick, metric)}</span>)}
      </div>
      <div className="rx-chart-list">
        {points.map((point) => {
          const positionValue = position(point.value);
          const intervalText = point.interval && `${formatMetric(point.interval[0], metric)} to ${formatMetric(point.interval[1], metric)} (95% interval)`;
          const selected = hovered ? hovered === point.id : active === point.id;
          return (
            <button type="button" key={point.id}
              className="rx-plot-row" data-primary={point.primary || undefined} data-selected={selected || undefined}
              disabled={!onSelect} onClick={() => onSelect?.(point.id)}
              aria-pressed={onSelect ? active === point.id : undefined}
              onPointerEnter={() => setHovered(point.id)} onPointerLeave={() => setHovered(undefined)}
              aria-label={`${point.label}, ${formatMetric(point.value, metric)}${point.count ? `, ${point.count} cases` : ""}${intervalText ? `, ${intervalText}` : ""}`}>
              <span className="rx-plot-label"><span>{point.label}</span><strong>{point.count ?? formatMetric(point.value, metric)}</strong></span>
              <span className="rx-plot-track" aria-hidden="true">
                <span className="rx-plot-zero" style={{ left: `${zero}%` }} />
                <span className="rx-plot-bar" style={{ left: `${Math.min(positionValue, zero)}%`, width: `${Math.abs(positionValue - zero)}%` }} />
                {point.interval && <span className="rx-plot-interval" style={{ left: `${position(point.interval[0])}%`, width: `${position(point.interval[1]) - position(point.interval[0])}%` }} />}
                <span className="rx-plot-dot" style={{ left: `${positionValue}%` }} />
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function encode(text: string) {
  return text.replace(/[&<>]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[char] ?? char);
}

function download(name: string, artifact: Blob) {
  const object = URL.createObjectURL(artifact);
  const anchor = document.createElement("a");
  anchor.href = object;
  anchor.download = name;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(object), 1000);
}

export function downloadRecords(name: string, source: string, metric: Metric, points: Point[]) {
  download(`${name}.json`, new Blob([JSON.stringify({ source, metric, points }, null, 2)], { type: "application/json" }));
}

export function downloadFigure(name: string, title: string, source: string, metric: Metric, points: Point[]) {
  const { lower, upper } = extent(points, metric);
  const plotX = 263;
  const plotWidth = 430;
  const x = (value: number) => plotX + ((value - lower) / (upper - lower)) * plotWidth;
  const yEnd = 111 + points.length * 35;
  const ticks = Array.from({ length: 5 }, (_, index) => lower + ((upper - lower) * index) / 4);
  const grid = ticks.map((tick) => `<line x1="${x(tick)}" x2="${x(tick)}" y1="99" y2="${yEnd}" stroke="#d3ddd7"/><text x="${x(tick)}" y="93" text-anchor="middle" font-size="11">${encode(formatMetric(tick, metric))}</text>`).join("");
  const rows = points.map((point, index) => {
    const y = 118 + index * 35;
    const color = point.primary ? "#2f7956" : "#759287";
    const interval = point.interval && `<path stroke="#182e25" fill="none" d="M${x(point.interval[0])} ${y - 5}v10m0 -5H${x(point.interval[1])}m0 -5v10"/>`;
    return `<text y="${y + 4}" x="24" font-size="13">${encode(point.label)}</text><rect x="${Math.min(x(0), x(point.value))}" y="${y - 4}" width="${Math.abs(x(point.value) - x(0))}" height="8" rx="4" fill="${color}"/>${interval || ""}<circle cx="${x(point.value)}" cy="${y}" r="3" fill="${color}"/><text y="${y + 4}" x="714" font-size="12">${encode(point.count ?? formatMetric(point.value, metric))}</text>`;
  }).join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 810 ${yEnd + 49}" role="img"><title>${encode(title)}</title><rect width="810" height="${yEnd + 49}" fill="#f8faf7"/><g fill="#182e25" font-family="system-ui, sans-serif"><text x="24" y="37" font-size="21" font-weight="600">${encode(title)}</text><text x="24" y="62" font-size="13">${encode(metrics[metric].axis)}</text>${grid}${rows}<text x="24" y="${yEnd + 22}" font-size="10">Source: ${encode(source)}${points.some((point) => point.interval) ? " • Whiskers show recorded 95% intervals" : ""}</text></g></svg>`;
  download(`${name}.svg`, new Blob([svg], { type: "image/svg+xml" }));
}
