"""MRP explosion: low-level codes, netting, lot sizing and lead-time offsetting.

Record logic per item and period ``t`` (1-based)::

    gross[t]     = independent demand + sum(parent releases[t] * qty * (1 + scrap))
    net[t]       = max(0, gross[t] + SS - (POH[t-1] + SR[t]))     (L4L netting)
    receipts     = lot_sizing(net)                                 (planned order receipts)
    POH[t]       = POH[t-1] + SR[t] + receipts[t] - gross[t]       (projected on hand)
    releases[t]  = receipts[t + LT]                                (lead-time offset)

A receipt needed before ``1 + LT`` cannot be released in time; its quantity is
reported as ``past_due``: it is exploded to the components in period 1 and
listed as an *expedite* order, but kept out of the regular release row.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from . import lot_sizing as ls
from .models import Item, Scenario


def low_level_codes(items: dict[str, Item], bom) -> dict[str, int]:
    """Deepest level at which each item appears (end items = 0).

    Raises ``ValueError`` if the BOM contains a cycle.
    """
    children: dict[str, list[str]] = {code: [] for code in items}
    for line in bom:
        if line.parent not in items or line.child not in items:
            raise ValueError(f"BOM line references unknown item: {line.parent} -> {line.child}")
        children[line.parent].append(line.child)

    llc = {code: 0 for code in items}

    def visit(code: str, level: int, path: tuple[str, ...]):
        if code in path:
            raise ValueError(f"cycle in BOM: {' -> '.join((*path, code))}")
        llc[code] = max(llc[code], level)
        for child in children[code]:
            visit(child, level + 1, (*path, code))

    parents = {line.child for line in bom}
    roots = [c for c in items if c not in parents]
    if not roots and items:
        raise ValueError("cycle in BOM: no end item")
    for r in roots:
        visit(r, 0, ())
    return llc


@dataclass
class ItemPlan:
    code: str
    level: int
    gross: list[float]
    scheduled_receipts: list[float]
    projected_on_hand: list[float]
    net: list[float]
    planned_receipts: list[float]
    planned_releases: list[float]
    past_due: float = 0.0
    messages: list[str] = field(default_factory=list)

    def releases_with_past_due(self) -> list[float]:
        """Releases with past-due quantity added to period 1 (released now)."""
        out = list(self.planned_releases)
        if out:
            out[0] += self.past_due
        return out

    def to_frame(self) -> pd.DataFrame:
        periods = range(1, len(self.gross) + 1)
        return pd.DataFrame(
            {
                "Gross requirements": self.gross,
                "Scheduled receipts": self.scheduled_receipts,
                "Projected on hand": self.projected_on_hand,
                "Net requirements": self.net,
                "Planned order receipts": self.planned_receipts,
                "Planned order releases": self.planned_releases,
            },
            index=pd.Index(periods, name="period"),
        ).T


def _apply_lot_rule(item: Item, net: list[float], avg_gross: float) -> list[float]:
    rule = item.lot.rule.upper()
    if rule == "L4L":
        return ls.lot_for_lot(net, item.lot.min_lot, item.lot.multiple)
    if rule == "FOQ":
        return ls.fixed_order_quantity(net, item.lot.quantity, item.lot.multiple)
    if rule == "EOQ":
        q = item.lot.quantity or ls.eoq(avg_gross, item.lot.setup_cost, item.lot.holding_cost)
        q = max(q, item.lot.min_lot)
        return ls.fixed_order_quantity(net, round(q), item.lot.multiple)
    if rule == "WW":
        return ls.wagner_whitin(net, item.lot.setup_cost, item.lot.holding_cost).receipts
    raise ValueError(f"unknown lot rule {item.lot.rule!r} for {item.code}")


def run_mrp(sc: Scenario) -> dict[str, ItemPlan]:
    """Explode the whole scenario; returns one :class:`ItemPlan` per item."""
    T = sc.periods
    llc = low_level_codes(sc.items, sc.bom)
    gross = {code: [0.0] * T for code in sc.items}
    for code, dem in sc.demand.items():
        if code not in sc.items:
            raise ValueError(f"demand for unknown item {code}")
        for p, q in dem.items():
            if 1 <= p <= T:
                gross[code][p - 1] += q

    plans: dict[str, ItemPlan] = {}
    for code in sorted(sc.items, key=lambda c: (llc[c], c)):
        item = sc.items[code]
        g = gross[code]
        sr = [float(item.scheduled_receipts.get(p, 0.0)) for p in range(1, T + 1)]

        # netting (lot-for-lot view of what is missing)
        net = [0.0] * T
        poh = item.on_hand
        for t in range(T):
            poh += sr[t] - g[t]
            if poh < item.safety_stock - 1e-9:
                net[t] = item.safety_stock - poh
                poh = item.safety_stock

        avg = sum(g) / T if T else 0.0
        receipts = _apply_lot_rule(item, net, avg)

        projected = []
        poh = item.on_hand
        for t in range(T):
            poh += sr[t] + receipts[t] - g[t]
            projected.append(round(poh, 6) + 0.0)  # + 0.0 turns -0.0 into 0.0

        releases = [0.0] * T
        past_due = 0.0
        for t, q in enumerate(receipts):
            if q <= 0:
                continue
            r = t - item.lead_time
            if r >= 0:
                releases[r] += q
            else:
                past_due += q

        plan = ItemPlan(code, llc[code], g, sr, projected, net, receipts, releases, past_due)
        if past_due:
            plan.messages.append(f"{past_due:g} units must be expedited (lead time {item.lead_time} > time available)")
        if item.on_hand < item.safety_stock:
            plan.messages.append("initial stock below safety stock")
        plans[code] = plan

        for line in sc.bom:
            if line.parent == code:
                child_g = gross[line.child]
                for t, q in enumerate(plan.releases_with_past_due()):
                    child_g[t] += q * line.gross_quantity
    return plans


def planned_orders(plans: dict[str, ItemPlan], sc: Scenario) -> pd.DataFrame:
    """Flat table of planned orders (one row per item and release period)."""
    rows = []
    for code, plan in plans.items():
        lt = sc.items[code].lead_time
        if plan.past_due > 0:
            rows.append(
                {
                    "item": code,
                    "level": plan.level,
                    "release_period": 1,
                    "receipt_period": 1 + lt,
                    "quantity": plan.past_due,
                    "expedite": True,
                }
            )
        for t, q in enumerate(plan.planned_releases):
            if q > 0:
                rows.append(
                    {
                        "item": code,
                        "level": plan.level,
                        "release_period": t + 1,
                        "receipt_period": t + 1 + lt,
                        "quantity": q,
                        "expedite": False,
                    }
                )
    return pd.DataFrame(rows, columns=["item", "level", "release_period", "receipt_period", "quantity", "expedite"])
