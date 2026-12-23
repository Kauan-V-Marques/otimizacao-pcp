"""Job-shop scheduling with Google OR-Tools CP-SAT.

Model
-----
* Each job is an ordered list of operations; operation ``k + 1`` starts after
  operation ``k`` ends (precedence).
* Each machine processes one operation at a time (``AddNoOverlap``).
* Machine calendars: unavailable windows (maintenance, no shift) are fixed
  intervals added to the machine's no-overlap set, so operations are
  non-preemptive and cannot straddle a downtime.
* Optional release time per job.

Objectives
----------
* ``makespan``  - minimise ``Cmax = max end``.
* ``tardiness`` - minimise ``sum w_j * max(0, C_j - d_j)``.
* ``lex``       - minimise weighted tardiness, then makespan among the
  tardiness-optimal schedules (two solves).

Time is an integer number of units (e.g. hours or minutes).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd
from ortools.sat.python import cp_model

WEIGHT_SCALE = 100  # CP-SAT needs integer coefficients


@dataclass
class Operation:
    machine: str
    duration: int


@dataclass
class Job:
    id: str
    operations: list[Operation]
    due: int | None = None
    weight: float = 1.0
    release: int = 0


@dataclass
class Downtime:
    machine: str
    start: int
    end: int
    reason: str = "unavailable"


@dataclass
class ScheduleResult:
    status: str
    objective: str
    makespan: int
    weighted_tardiness: float
    tasks: pd.DataFrame
    downtimes: list[Downtime] = field(default_factory=list)

    @property
    def is_optimal(self) -> bool:
        return self.status == "OPTIMAL"

    def job_summary(self, jobs: list[Job]) -> pd.DataFrame:
        rows = []
        for j in jobs:
            end = int(self.tasks.loc[self.tasks.job == j.id, "end"].max())
            tard = max(0, end - j.due) if j.due is not None else 0
            rows.append({"job": j.id, "completion": end, "due": j.due, "tardiness": tard, "weight": j.weight})
        return pd.DataFrame(rows)


def _validate(jobs: list[Job], downtimes: list[Downtime]) -> None:
    ids = [j.id for j in jobs]
    if len(set(ids)) != len(ids):
        raise ValueError("job ids must be unique")
    for j in jobs:
        if not j.operations:
            raise ValueError(f"job {j.id} has no operations")
        for op in j.operations:
            if op.duration < 0 or int(op.duration) != op.duration:
                raise ValueError(f"job {j.id}: durations must be non-negative integers")
    for d in downtimes:
        if d.end <= d.start:
            raise ValueError(f"invalid downtime on {d.machine}: [{d.start}, {d.end})")


def _build(jobs, downtimes, horizon):
    m = cp_model.CpModel()
    by_machine: dict[str, list] = {}
    task_vars = {}
    for j in jobs:
        prev_end = None
        for k, op in enumerate(j.operations):
            s = m.NewIntVar(0, horizon, f"s_{j.id}_{k}")
            e = m.NewIntVar(0, horizon, f"e_{j.id}_{k}")
            iv = m.NewIntervalVar(s, op.duration, e, f"i_{j.id}_{k}")
            task_vars[(j.id, k)] = (s, e)
            by_machine.setdefault(op.machine, []).append(iv)
            if prev_end is None:
                m.Add(s >= j.release)
            else:
                m.Add(s >= prev_end)
            prev_end = e
    for d in downtimes:
        by_machine.setdefault(d.machine, []).append(
            m.NewIntervalVar(d.start, d.end - d.start, d.end, f"down_{d.machine}_{d.start}")
        )
    for ivs in by_machine.values():
        m.AddNoOverlap(ivs)

    cmax = m.NewIntVar(0, horizon, "cmax")
    m.AddMaxEquality(cmax, [task_vars[(j.id, len(j.operations) - 1)][1] for j in jobs])
    tard_terms = []
    for j in jobs:
        if j.due is None:
            continue
        t = m.NewIntVar(0, horizon, f"t_{j.id}")
        m.Add(t >= task_vars[(j.id, len(j.operations) - 1)][1] - j.due)
        tard_terms.append((round(j.weight * WEIGHT_SCALE), t))
    wt = sum(w * t for w, t in tard_terms) if tard_terms else 0
    return m, task_vars, cmax, wt


def solve(
    jobs: list[Job],
    downtimes: list[Downtime] | None = None,
    objective: str = "makespan",
    time_limit: float = 10.0,
    workers: int = 8,
    seed: int = 0,
) -> ScheduleResult:
    """Solve the job shop and return the schedule as a DataFrame."""
    downtimes = downtimes or []
    _validate(jobs, downtimes)
    horizon = (
        sum(op.duration for j in jobs for op in j.operations)
        + max((j.release for j in jobs), default=0)
        + max((d.end for d in downtimes), default=0)
    )
    m, tv, cmax, wt = _build(jobs, downtimes, horizon)

    def run(model):
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = time_limit
        solver.parameters.num_workers = workers
        solver.parameters.random_seed = seed
        status = solver.Solve(model)
        return solver, status

    if objective == "makespan":
        m.Minimize(cmax)
    elif objective in ("tardiness", "lex"):
        m.Minimize(wt)
    else:
        raise ValueError("objective must be 'makespan', 'tardiness' or 'lex'")

    solver, status = run(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"no schedule found (status {solver.StatusName(status)})")

    if objective == "lex":
        best_wt = round(solver.ObjectiveValue())
        first_optimal = status == cp_model.OPTIMAL
        m.ClearObjective()
        if not isinstance(wt, int):
            m.Add(wt <= best_wt)
        m.Minimize(cmax)
        solver, status = run(m)
        if not first_optimal and status == cp_model.OPTIMAL:
            status = cp_model.FEASIBLE  # second stage optimal only w.r.t. a non-proven bound

    rows = []
    for j in jobs:
        for k, op in enumerate(j.operations):
            s, e = tv[(j.id, k)]
            rows.append(
                {
                    "job": j.id,
                    "op": k + 1,
                    "machine": op.machine,
                    "start": solver.Value(s),
                    "end": solver.Value(e),
                    "duration": op.duration,
                }
            )
    tasks = pd.DataFrame(rows).sort_values(["machine", "start"]).reset_index(drop=True)
    wt_value = (solver.Value(wt) / WEIGHT_SCALE) if not isinstance(wt, int) else 0.0
    return ScheduleResult(solver.StatusName(status), objective, solver.Value(cmax), wt_value, tasks, downtimes)
