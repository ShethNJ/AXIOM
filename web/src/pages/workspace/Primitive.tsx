import { Num } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import type { Unit } from "@/lib/format";
import { RawValue } from "./common/RawValue";
import { DayDate, Named } from "./common/Named";
import type { ReactNode } from "react";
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

const METRIC: Record<string, string> = {
  p_on_time: "the chance of finishing on time",
  float_days: "the float",
  expected_days_late: "the expected days late",
  cost_to_target: "the cost to reach the target",
};
const OP: Record<string, string> = {
  "<": "drops below",
  "<=": "falls to or below",
  ">": "rises above",
  ">=": "reaches or exceeds",
  "==": "equal to",
  in: "one of",
};
const ACTION: Record<string, string> = {
  send_email: "any email is sent",
  place_order: "any order is placed",
};

const list = (xs: unknown) =>
  Array.isArray(xs) && xs.length ? xs.map(String).join(", ") : null;

/** One typed constraint as a plain-English line: "Deadline: Hall 2 energization (ENERGIZE-H2) by day 95 (12 Mar 2027)". */
export function PrimitiveSentence({
  p,
  source,
}: {
  p: Primitive;
  source: string;
}) {
  const n = (k: string, unit: Unit) => (
    <Num
      value={(p[k] as number | null | undefined) ?? null}
      unit={unit}
      source={`${source}.${k}`}
    />
  );
  const m = <Named id={p.milestone as string | undefined} />;
  let label = PRIMITIVE_LABEL[p.type] ?? p.type.replace(/_/g, " ");
  let text: ReactNode;
  switch (p.type) {
    case "deadline":
      text = (
        <>
          {m} by <DayDate day={p.day as number} source={`${source}.day`} />
        </>
      );
      break;
    case "budget":
      text = <>spend at most {n("max_usd", "usd")}</>;
      break;
    case "contact_policy":
      text =
        p.rule === "voi_positive_only" ? (
          <>contact someone only when their answer could change the decision</>
        ) : p.rule === "all_overdue" ? (
          <>
            chase everything overdue
            {p.overdue_days != null && (
              <> by more than {n("overdue_days", "days")}</>
            )}
          </>
        ) : p.rule === "none" ? (
          <>contact nobody</>
        ) : (
          <>{String(p.rule)}</>
        );
      break;
    case "approval_required":
      text = (
        <>
          a person must approve before{" "}
          {ACTION[String(p.action_kind)] ?? (
            <code className="font-mono">{String(p.action_kind)}</code>
          )}
        </>
      );
      break;
    case "scope":
      text = (
        <>
          {[
            list(p.packages) && `packages ${list(p.packages)}`,
            list(p.halls) && `halls ${list(p.halls)}`,
          ]
            .filter(Boolean)
            .join("; ") || "the whole project"}
        </>
      );
      break;
    case "probability":
      text = (
        <>
          {m} on time with at least {n("minimum", "prob")} probability
        </>
      );
      break;
    case "delay_cost":
      text = (
        <>
          {n("usd_per_day", "usd")} for every day {m} is late
        </>
      );
      break;
    case "buffer":
      text = (
        <>
          finish {m} at least {n("days", "days")} early
        </>
      );
      break;
    case "resource_capacity":
      text = (
        <>
          at most {n("capacity", "count")} of{" "}
          <Named id={p.resource as string} /> at a time
        </>
      );
      break;
    case "trigger":
      label = "Alert";
      text = (
        <>
          when {METRIC[String(p.metric)] ?? String(p.metric)} for {m}{" "}
          {OP[String(p.op)] ?? String(p.op)}{" "}
          <Num
            value={p.threshold as number}
            unit={TRIGGER_UNITS[String(p.metric)] ?? "none"}
            source={`${source}.threshold`}
          />
        </>
      );
      break;
    case "spec_compliance": {
      const reqs = (Array.isArray(p.requirements) ? p.requirements : []) as {
        attribute: string;
        op: string;
        value: unknown;
        unit?: string;
        mandatory?: boolean;
      }[];
      text = (
        <>
          the chosen <Named id={p.package as string} /> must meet
          {reqs.length ? (
            <ul className="ml-4 list-disc">
              {reqs.map((r, i) => (
                <li key={i}>
                  {r.attribute.replace(/_/g, " ")} {r.op}{" "}
                  <RawValue
                    value={r.value}
                    source={`${source}.requirements[${i}].value`}
                    depth={0}
                  />{" "}
                  {r.unit}
                  {r.mandatory === false && (
                    <span className="text-fg-muted"> (preferred)</span>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <> its specification</>
          )}
        </>
      );
      break;
    }
    case "window":
      text = (
        <>
          <Named id={p.activity as string} /> must start
          {p.earliest != null && (
            <>
              {" "}
              no earlier than{" "}
              <DayDate
                day={p.earliest as number}
                source={`${source}.earliest`}
              />
            </>
          )}
          {p.earliest != null && p.latest != null && " and"}
          {p.latest != null && (
            <>
              {" "}
              no later than{" "}
              <DayDate day={p.latest as number} source={`${source}.latest`} />
            </>
          )}
        </>
      );
      break;
    default:
      label = p.type.replace(/_/g, " ");
      text = (
        <RawValue
          value={Object.fromEntries(
            Object.entries(p).filter(([k]) => k !== "type"),
          )}
          source={source}
          depth={1}
        />
      );
  }
  return (
    <span data-testid="primitive-sentence">
      <span className="font-semibold">{label}:</span> {text}
    </span>
  );
}
