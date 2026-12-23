"""CP-SAT job-shop tests against instances with known optimal values."""

import itertools

import pytest

from pcp.scheduling import Downtime, Job, Operation, solve


def ops(*pairs):
    return [Operation(m, d) for m, d in pairs]


def test_classic_3x3_instance_optimal_makespan_11():
    # Small instance used in the OR-Tools job-shop documentation; optimum = 11.
    jobs = [
        Job("J0", ops(("M0", 3), ("M1", 2), ("M2", 2))),
        Job("J1", ops(("M0", 2), ("M2", 1), ("M1", 4))),
        Job("J2", ops(("M1", 4), ("M2", 3))),
    ]
    res = solve(jobs, objective="makespan", workers=1)
    assert res.is_optimal
    assert res.makespan == 11


def check_feasible(res, jobs, downtimes=()):
    t = res.tasks
    for m, g in t.groupby("machine"):  # no overlap per machine
        g = g.sort_values("start")
        assert (g.start.to_numpy()[1:] >= g.end.to_numpy()[:-1]).all()
        for d in downtimes:
            if d.machine == m:
                assert ((g.end <= d.start) | (g.start >= d.end)).all()
    for j in jobs:  # precedence and release
        g = t[t.job == j.id].sort_values("op")
        assert g.start.iloc[0] >= j.release
        assert (g.start.to_numpy()[1:] >= g.end.to_numpy()[:-1]).all()


def test_makespan_lower_bounds_and_feasibility():
    jobs = [
        Job("A", ops(("X", 4), ("Y", 3))),
        Job("B", ops(("Y", 2), ("X", 5))),
        Job("C", ops(("X", 1), ("Y", 6))),
    ]
    res = solve(jobs)
    check_feasible(res, jobs)
    # Machine-load lower bound: X = 4 + 5 + 1 = 10, Y = 3 + 2 + 6 = 11 -> Cmax >= 11.
    # The bound is reachable, e.g. X: C(0-1) A(1-5) B(5-10); Y: B(0-2) C(2-8) A(8-11),
    # so the optimum is exactly 11.
    assert res.makespan >= 11
    assert res.is_optimal and res.makespan == 11


def test_single_machine_weighted_tardiness_matches_brute_force():
    data = [("a", 3, 4, 1), ("b", 2, 3, 2), ("c", 4, 9, 1), ("d", 1, 2, 3), ("e", 3, 7, 1)]  # id, p, due, w
    jobs = [Job(i, ops(("M", p)), due=d, weight=w) for i, p, d, w in data]
    best = min(
        sum(w * max(0, sum(x[1] for x in perm[: k + 1]) - d) for k, (_, _, d, w) in enumerate(perm))
        for perm in itertools.permutations(data)
    )
    res = solve(jobs, objective="tardiness", workers=1)
    assert res.is_optimal
    assert res.weighted_tardiness == pytest.approx(best)


def test_downtime_blocks_machine():
    jobs = [Job("A", ops(("M", 3)))]
    downs = [Downtime("M", 0, 5, "maintenance")]
    res = solve(jobs, downs)
    assert res.tasks.start.iloc[0] == 5 and res.makespan == 8


def test_operation_cannot_straddle_downtime():
    # 4 h job, machine free in [0,3) then down [3,6): must start at 6
    res = solve([Job("A", ops(("M", 4)))], [Downtime("M", 3, 6)])
    assert res.tasks.start.iloc[0] == 6


def test_release_time_respected():
    jobs = [Job("A", ops(("M", 2)), release=4), Job("B", ops(("M", 2)))]
    res = solve(jobs)
    check_feasible(res, jobs)
    assert res.makespan == 6


def test_lex_keeps_tardiness_and_improves_makespan():
    jobs = [
        Job("A", ops(("X", 3), ("Y", 2)), due=5, weight=2),
        Job("B", ops(("Y", 4), ("X", 2)), due=20),
        Job("C", ops(("X", 2), ("Y", 3)), due=20),
    ]
    tard = solve(jobs, objective="tardiness", workers=1)
    lex = solve(jobs, objective="lex", workers=1)
    mk = solve(jobs, objective="makespan", workers=1)
    assert lex.weighted_tardiness == pytest.approx(tard.weighted_tardiness)
    assert lex.makespan <= tard.makespan
    assert lex.makespan >= mk.makespan
    summary = lex.job_summary(jobs)
    assert summary.loc[summary.job == "A", "tardiness"].item() == 0


def test_validation_errors():
    with pytest.raises(ValueError):
        solve([Job("A", ops(("M", 1))), Job("A", ops(("M", 1)))])
    with pytest.raises(ValueError):
        solve([Job("A", [])])
    with pytest.raises(ValueError):
        solve([Job("A", ops(("M", -1)))])
    with pytest.raises(ValueError):
        solve([Job("A", ops(("M", 1)))], [Downtime("M", 5, 5)])
    with pytest.raises(ValueError):
        solve([Job("A", ops(("M", 1)))], objective="cost")
