"""Load planning scenarios and scheduling problems from YAML or CSV."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from .models import BomLine, Item, LotRule, RoutingStep, Scenario, WorkCenter
from .scheduling import Downtime, Job, Operation


def _int_keys(d: dict | None) -> dict[int, float]:
    return {int(k): float(v) for k, v in (d or {}).items()}


# ---------------------------------------------------------------- scenario --
def scenario_from_dict(data: dict) -> Scenario:
    items = {}
    for raw in data["items"]:
        lot = LotRule(**(raw.get("lot") or {}))
        items[raw["code"]] = Item(
            code=raw["code"],
            description=raw.get("description", ""),
            lead_time=int(raw.get("lead_time", 0)),
            on_hand=float(raw.get("on_hand", 0)),
            safety_stock=float(raw.get("safety_stock", 0)),
            lot=lot,
            scheduled_receipts=_int_keys(raw.get("scheduled_receipts")),
        )
    bom = [BomLine(**b) for b in data.get("bom", [])]
    demand = {code: _int_keys(d) for code, d in (data.get("demand") or {}).items()}
    wcs = {
        w["code"]: WorkCenter(w["code"], float(w["hours_per_period"]), _int_keys(w.get("overrides")))
        for w in data.get("work_centers", [])
    }
    routings = [RoutingStep(**r) for r in data.get("routings", [])]
    return Scenario(
        periods=int(data["periods"]),
        items=items,
        bom=bom,
        demand=demand,
        routings=routings,
        work_centers=wcs,
        period_label=data.get("period_label", "week"),
    )


def _scenario_from_csv_dir(folder: Path) -> Scenario:
    """Folder with items.csv, bom.csv, demand.csv [, work_centers.csv, routings.csv, config.yaml]."""
    cfg = yaml.safe_load((folder / "config.yaml").read_text()) if (folder / "config.yaml").exists() else {}
    items_df = pd.read_csv(folder / "items.csv").fillna({"description": "", "lot_rule": "L4L"}).fillna(0)
    items = []
    for r in items_df.to_dict("records"):
        items.append(
            {
                "code": r["code"],
                "description": r.get("description", ""),
                "lead_time": int(r.get("lead_time", 0)),
                "on_hand": r.get("on_hand", 0),
                "safety_stock": r.get("safety_stock", 0),
                "lot": {
                    "rule": r.get("lot_rule", "L4L"),
                    "quantity": r.get("lot_quantity", 0),
                    "min_lot": r.get("min_lot", 0),
                    "multiple": r.get("multiple", 0),
                    "setup_cost": r.get("setup_cost", 0),
                    "holding_cost": r.get("holding_cost", 0),
                },
            }
        )
    bom = pd.read_csv(folder / "bom.csv").fillna({"scrap": 0}).to_dict("records")
    dem = pd.read_csv(folder / "demand.csv")
    demand: dict = {}
    for r in dem.to_dict("records"):
        demand.setdefault(r["item"], {})[int(r["period"])] = float(r["quantity"])
    data = {"periods": cfg.get("periods", int(dem["period"].max())), "items": items, "bom": bom, "demand": demand}
    if (folder / "work_centers.csv").exists():
        data["work_centers"] = pd.read_csv(folder / "work_centers.csv").to_dict("records")
    if (folder / "routings.csv").exists():
        data["routings"] = pd.read_csv(folder / "routings.csv").to_dict("records")
    data["period_label"] = cfg.get("period_label", "week")
    return scenario_from_dict(data)


def load_scenario(path: str | Path) -> Scenario:
    """Load a scenario from a YAML file or a folder of CSV files."""
    path = Path(path)
    if path.is_dir():
        return _scenario_from_csv_dir(path)
    return scenario_from_dict(yaml.safe_load(path.read_text(encoding="utf-8")))


# -------------------------------------------------------------- scheduling --
def shift_downtimes(machine: str, day_length: int, work_start: int, work_end: int, days: int) -> list[Downtime]:
    """Off-shift windows for a machine working ``[work_start, work_end)`` every day.

    Example: ``day_length=24, work=(6, 22), days=2`` gives downtimes
    ``[0,6) [22,30) [46,48)``.
    """
    windows: list[tuple[int, int]] = []
    for d in range(days):
        base = d * day_length
        if work_start > 0:
            windows.append((base, base + work_start))
        if work_end < day_length:
            windows.append((base + work_end, base + day_length))
    merged: list[list[int]] = []
    for s, e in sorted(windows):
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [Downtime(machine, s, e, "off shift") for s, e in merged]


def problem_from_dict(data: dict) -> tuple[list[Job], list[Downtime], str]:
    jobs = [
        Job(
            id=str(j["id"]),
            operations=[Operation(o["machine"], int(o["duration"])) for o in j["operations"]],
            due=j.get("due"),
            weight=float(j.get("weight", 1)),
            release=int(j.get("release", 0)),
        )
        for j in data["jobs"]
    ]
    downs = [Downtime(d["machine"], int(d["start"]), int(d["end"]), d.get("reason", "unavailable"))
             for d in data.get("downtimes", [])]  # fmt: skip
    for cal in data.get("calendars", []):
        ws, we = cal["work"]
        downs += shift_downtimes(cal["machine"], int(cal.get("day_length", 24)), int(ws), int(we), int(cal["days"]))
    return jobs, downs, data.get("time_unit", "h")


def _problem_from_csv(path: Path) -> tuple[list[Job], list[Downtime], str]:
    """CSV with columns job, seq, machine, duration [, due, weight, release].

    An optional ``<name>_downtimes.csv`` next to it holds machine, start, end, reason.
    """
    df = pd.read_csv(path).sort_values(["job", "seq"])
    jobs = []
    for job_id, g in df.groupby("job", sort=False):
        first = g.iloc[0]
        due = first.get("due")
        jobs.append(
            Job(
                id=str(job_id),
                operations=[Operation(r.machine, int(r.duration)) for r in g.itertuples()],
                due=None if pd.isna(due) else int(due),
                weight=float(first.get("weight", 1) if not pd.isna(first.get("weight", 1)) else 1),
                release=int(first.get("release", 0) if not pd.isna(first.get("release", 0)) else 0),
            )
        )
    downs = []
    dpath = path.with_name(path.stem + "_downtimes.csv")
    if dpath.exists():
        for r in pd.read_csv(dpath).fillna({"reason": "unavailable"}).itertuples():
            downs.append(Downtime(r.machine, int(r.start), int(r.end), r.reason))
    return jobs, downs, "h"


def load_problem(path: str | Path) -> tuple[list[Job], list[Downtime], str]:
    """Load jobs and downtimes from YAML or CSV. Returns ``(jobs, downtimes, time_unit)``."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return _problem_from_csv(path)
    return problem_from_dict(yaml.safe_load(path.read_text(encoding="utf-8")))
