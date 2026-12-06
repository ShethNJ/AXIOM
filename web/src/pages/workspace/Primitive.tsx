import { Num } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import type { Unit } from "@/lib/format";
import { RawValue } from "./common/RawValue";
import type { Primitive } from "./jobsApi";

/** Unit of each numeric primitive field (cpath/schemas.py job language). Unknown fields render raw. */
const FIELD_UNITS: Record<string, Record<string, Unit>> = {
  deadline: { day: "day" },
  budget: { max_usd: "usd" },
  contact_policy: { overdue_days: "days" },
  probability: { minimum: "prob" },
  delay_cost: { usd_per_day: "usd" },
  buffer: { days: "days" },
  resource_capacity: { capacity: "count" },
  window: { earliest: "day", latest: "day" },
};

const TRIGGER_UNITS: Record<string, Unit> = {
  p_on_time: "prob",
  float_days: "days",
  expected_days_late: "days",
  cost_to_target: "usd",
};

const PRIMITIVE_LABEL: Record<string, string> = {
  deadline: "Deadline",
  budget: "Budget",
  contact_policy: "Contact policy",
  approval_required: "Approval required",
  scope: "Scope",
  probability: "Reliability target",
  delay_cost: "Delay cost",
  buffer: "Buffer",
  resource_capacity: "Resource capacity",
  trigger: "Trigger",
  spec_compliance: "Spec compliance",
  window: "Window",
};

function unitFor(p: Primitive, field: string): Unit | null {
  if (p.type === "trigger" && field === "threshold")
    return TRIGGER_UNITS[String(p.metric)] ?? "none";
  return FIELD_UNITS[p.type]?.[field] ?? null;
}

/** One typed constraint of a JobProgram, every field shown; numbers via <Num> with the field's unit. */
export function PrimitiveFields({
  p,
  source,
}: {
  p: Primitive;
  source: string;
}) {
  const fields = Object.entries(p).filter(([k]) => k !== "type");
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge variant="outline" className="normal-case">
          {PRIMITIVE_LABEL[p.type] ?? p.type}
        </Badge>
        <code className="font-mono text-2xs text-fg-subtle">{p.type}</code>
      </div>
      {fields.length > 0 && (
        <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 text-xs">
          {fields.map(([k, v]) => {
            const unit = unitFor(p, k);
            return (
              <div key={k} className="contents">
                <dt className="font-mono text-2xs text-fg-muted">{k}</dt>
                <dd className="min-w-0">
                  {unit && (typeof v === "number" || v === null) ? (
                    <Num
                      value={v as number | null}
                      unit={unit}
                      source={`${source}.${k}`}
                    />
                  ) : (
                    <RawValue value={v} source={`${source}.${k}`} depth={1} />
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
      )}
    </div>
  );
}
