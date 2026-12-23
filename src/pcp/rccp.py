"""Rough-cut capacity planning (RCCP) from planned orders.

Load of work center ``w`` in period ``t``::

    load[w, t] = sum over orders released in t of (setup_h + run_h * qty)

for every routing step of the ordered item that uses ``w``. The load is
placed in the release period (a simplification typical of rough-cut checks:
it ignores the exact position of each operation inside the lead time).
Past-due (expedite) quantities are loaded in period 1.
"""

from __future__ import annotations

import pandas as pd

from .models import Scenario
from .mrp import ItemPlan


def capacity_load(plans: dict[str, ItemPlan], sc: Scenario) -> pd.DataFrame:
    """Long table: work_center, period, load_h, capacity_h, utilization, overload_h."""
    T = sc.periods
    load = {(wc, t): 0.0 for wc in sc.work_centers for t in range(1, T + 1)}
    for step in sc.routings:
        if step.work_center not in sc.work_centers:
            raise ValueError(f"routing uses unknown work center {step.work_center}")
        plan = plans.get(step.item)
        if plan is None:
            continue
        for t, q in enumerate(plan.releases_with_past_due(), start=1):
            if q > 0:
                load[(step.work_center, t)] += step.setup_hours + step.run_hours_per_unit * q
    rows = []
    for (wc, t), h in load.items():
        cap = sc.work_centers[wc].capacity(t)
        rows.append(
            {
                "work_center": wc,
                "period": t,
                "load_h": round(h, 4),
                "capacity_h": cap,
                "utilization": round(h / cap, 4) if cap > 0 else float("inf") if h > 0 else 0.0,
                "overload_h": round(max(h - cap, 0.0), 4),
            }
        )
    return pd.DataFrame(rows).sort_values(["work_center", "period"]).reset_index(drop=True)


def utilization_matrix(load: pd.DataFrame) -> pd.DataFrame:
    """Pivot: work centers x periods, values = utilization (1.0 = 100%)."""
    return load.pivot(index="work_center", columns="period", values="utilization")


def overloads(load: pd.DataFrame) -> pd.DataFrame:
    return load[load["overload_h"] > 0].reset_index(drop=True)
