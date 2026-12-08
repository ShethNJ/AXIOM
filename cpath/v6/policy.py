"""Production decision policies shared by product missions, the specialist registry and the C7 adapter.

These are the decision rules the C7 bridge used, extracted into typed, environment-independent functions so the
same logic serves product missions (as registry specialists `policy.reserve_rule` / `policy.route_choice`) and the
benchmark adapter (`cpath.v6.c7bridge`, unchanged behaviour: identical arithmetic, filters and tie-breaking).

* **Reserve-before-signal rule** (bounded lookahead, conservative): hold an expiring eligible option when its hold
  fee is at most ``P(delay) x delay cost per day`` (the hold pays for itself if there is a P(delay) chance it saves
  at least one day) and the fee plus the cheapest eligible purchase fits the remaining spend authority.
* **Minimum-loss route** (exact over the finite option set): minimise ``price + delay cost x days late`` (plus the
  stated closeout loss when late) over every route whose price fits the remaining authority and that has a feasible
  schedule; ties go to the lower price, then the route id (determinism).
"""
from __future__ import annotations

from typing import Callable, Optional

from pydantic import BaseModel, ConfigDict, Field


class ReserveRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hold_fee_usd: float = Field(ge=0, allow_inf_nan=False)
    p_delay: float = Field(ge=0, le=1)
    delay_cost_usd_per_day: float = Field(ge=0, allow_inf_nan=False)
    headroom_usd: float = Field(allow_inf_nan=False)  # remaining spend authority
    cheapest_eligible_usd: float = Field(ge=0, allow_inf_nan=False)


class ReserveRuleOut(BaseModel):
    reserve: bool
    threshold_usd: float
    why: str


def reserve_rule(hold_fee_usd: float, p_delay: float, delay_cost_usd_per_day: float, headroom_usd: float,
                 cheapest_eligible_usd: float) -> dict:
    threshold = p_delay * delay_cost_usd_per_day
    ok = hold_fee_usd <= threshold and hold_fee_usd + cheapest_eligible_usd <= headroom_usd + 1e-9
    return {"reserve": ok, "threshold_usd": threshold,
            "why": f"hold fee {hold_fee_usd:,.0f} <= P(delay) {p_delay:.2f} x {delay_cost_usd_per_day:,.0f}/day"
            if ok else (f"hold fee {hold_fee_usd:,.0f} > P(delay) x delay cost {threshold:,.0f}"
                        if hold_fee_usd > threshold else "fee plus the cheapest eligible purchase exceeds authority")}


class RouteOption(BaseModel):
    model_config = ConfigDict(extra="allow")
    route: str
    price: float = Field(ge=0, allow_inf_nan=False)
    days_late: Optional[int] = None  # None = no feasible schedule for this route


class RouteChoiceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    options: list[RouteOption] = Field(min_length=1, max_length=200)
    delay_cost_usd_per_day: float = Field(ge=0, allow_inf_nan=False)
    headroom_usd: float = Field(allow_inf_nan=False)
    closeout_loss_usd: float = Field(0.0, ge=0, allow_inf_nan=False)


class RouteChoiceOut(BaseModel):
    model_config = ConfigDict(extra="allow")
    route: Optional[str]
    loss_usd: Optional[float]
    ranked: list[dict]
    result_class: str = "proven_optimal"


def route_loss(price: float, days_late: int, delay_cost_usd_per_day: float, closeout_loss_usd: float) -> float:
    return price + delay_cost_usd_per_day * days_late + (float(closeout_loss_usd) if days_late > 0 else 0.0)


def choose_min_loss(options: list[dict], schedule: Callable[[dict], Optional[dict]], delay_cost_usd_per_day: float,
                    headroom_usd: float, closeout_loss_usd: float = 0.0,
                    eligible: Callable[[dict], bool] = lambda o: True) -> Optional[dict]:
    """The C7 route rule over arbitrary option dicts ({"route", "price", ...}); `schedule(option)` returns the best
    feasible schedule ({"late": days, ...}) or None. Returns the winning option with "schedule" and "loss"."""
    best = None
    for o in options:
        if o["price"] > headroom_usd + 1e-9:
            continue
        if not eligible(o):
            continue
        sch = schedule(o)
        if sch is None:
            continue
        loss = route_loss(o["price"], sch["late"], delay_cost_usd_per_day, closeout_loss_usd)
        cand = {**o, "schedule": sch, "loss": loss}
        if best is None or (loss, o["price"], o["route"]) < (best["loss"], best["price"], best["route"]):
            best = cand
    return best


def route_choice(options: list[dict], delay_cost_usd_per_day: float, headroom_usd: float,
                 closeout_loss_usd: float = 0.0) -> dict:
    """Registry form: options carry their days late (computed by a scheduler upstream)."""
    opts = [RouteOption.model_validate(o).model_dump() for o in options]
    best = choose_min_loss(opts, lambda o: None if o["days_late"] is None else {"late": int(o["days_late"])},
                           delay_cost_usd_per_day, headroom_usd, closeout_loss_usd)
    ranked = sorted(({"route": o["route"], "price": o["price"], "days_late": o["days_late"],
                      "loss_usd": None if o["days_late"] is None else route_loss(
                          o["price"], int(o["days_late"]), delay_cost_usd_per_day, closeout_loss_usd),
                      "within_authority": o["price"] <= headroom_usd + 1e-9} for o in opts),
                    key=lambda r: (r["loss_usd"] is None, r["loss_usd"] or 0.0, r["price"], r["route"]))
    return {"route": best["route"] if best else None, "loss_usd": best["loss"] if best else None, "ranked": ranked,
            "result_class": "proven_optimal"}
